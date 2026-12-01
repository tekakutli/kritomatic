"""Segment dispatch — draw() and canvas event listeners.

Pan/zoom/space is delegated to `installPanZoom` from pgruntime.  The
factory's mousedown check wins the pan race before `onBeforeMouseDown`
runs (§7.1 of the handoff), so the busy-check that used to live
outside the pan branch in the original is dead — strokes are
mousedown-initiated, and a second mousedown cannot arrive while a
stroke is in flight.

Non-pan mousedown handling (resize, alt-select, lasso, freehand,
brush stroke, point adding) is the factory's `onBeforeMouseDown`.

Everything else — mousemove, mouseup, wheel, contextmenu, keydown,
keyup, mouseleave — is local to segment.

CURSOR WRITES
=============
The mousemove handler fires at display refresh rate (60+ Hz typical,
120+ on hi-DPI panels).  Each `canvas.style.cursor = ...` assignment
marks the element's style as dirty and triggers a style recalculation
pass, even when the value written is identical to what's already set.
Two branches unconditionally wrote the cursor each mousemove:

  · the brush-over-image branch (sets `ew-resize` / `crosshair`)
  · the tail-end cursor decision (crosshair / not-allowed / pointer)

Both are now guarded by an equality check against the current inline
value, so a no-change mousemove performs zero style writes.  Cursor
appearance is identical — the write simply only happens when the
value actually changes.  The pan/space branches return before this
code and are unaffected; `installPanZoom` owns cursor changes for
those.
"""

DISPATCH_JS = r"""
import {
  canvas, board, screenToImage, fittedImageRect,
  view, clampPan, zoomAt, resetView,
  _scheduleDrawView,
} from "./pg_state.js";
import {
  selectedMask,
  addStagingPoint, hitTestStagingPoint, removeStagingPoint,
  addPointToSelectedMask, removePointFromSelectedMask,
  hitTestPointOnSelectedMask,
  toggleMaskSelection, addMaskToSelection, replaceMaskSelection,
  clearMaskSelection, selectAllMasks,
} from "./pg_masks.js";
import { hitTestMaskAtPoint } from "./pg_pixels.js";
import {
  paintRegionStroke, fillLassoPolygonInRegion,
} from "./pg_region.js";
import { installPanZoom } from "./pgruntime/js/pan_zoom.js";
import { drawView } from "./pg_view.js";
import { syncMaskList } from "./pg_panel_lists.js";
import { syncPanelFields } from "./pg_panel_fields.js";
import { pgkitNotifyAll } from "./pgkit/remote_client.js";

export function draw() {
  drawView();
  syncPanelFields();
  syncMaskList();
}

/* ============================================================
   Auto-run
   ============================================================ */

let _autoRunTimer = null;

function _maybeAutoRun() {
  if (!board.autoRun) return;
  if (!selectedMask()) return;
  if (_autoRunTimer) clearTimeout(_autoRunTimer);
  _autoRunTimer = setTimeout(() => {
    _autoRunTimer = null;
    import("./pg_panel_bindings.js")
      .then(m => m.runRefineAction())
      .catch(() => {});
  }, 400);
}

/* ============================================================
   Module-scope interaction state
   ============================================================ */

let _regionStroke = {
  active: false,
  isErase: false,
  lastX: 0,
  lastY: 0,
};

let _resizeActive    = false;
let _resizeStartX    = 0;
let _resizeStartSize = 0;

const _RESIZE_SCALE = 2.0;

let _lastLassoClickTime = 0;
const LASSO_DOUBLE_CLICK_MS = 320;
const LASSO_CLOSE_TOL_PX    = 12;

function _endResize() {
  if (!_resizeActive) return;
  _resizeActive = false;
  board.resizeAnchor = null;
  canvas.style.cursor = "crosshair";
  drawView();
}

/* ============================================================
   Lasso — close paths
   ============================================================ */

function _closeLasso(asErase) {
  if (board.lassoPoints.length < 3) return;
  const filtered = [];
  for (const p of board.lassoPoints) {
    if (filtered.length === 0) { filtered.push(p); continue; }
    const last = filtered[filtered.length - 1];
    if (Math.hypot(p.x - last.x, p.y - last.y) > 2) filtered.push(p);
  }
  if (filtered.length < 3) return;
  fillLassoPolygonInRegion(filtered, asErase);
  board.lassoPoints = [];
  board.regionMode = false;
  _lastLassoClickTime = 0;
  pgkitNotifyAll();
  draw();
}

function _cancelLasso() {
  if (board.lassoPoints.length === 0) return false;
  board.lassoPoints = [];
  _lastLassoClickTime = 0;
  pgkitNotifyAll();
  drawView();
  return true;
}

/* ============================================================
   Freehand — closes automatically on mouseup
   ============================================================ */

function _finishFreehand() {
  if (!board.freehandActive) return;
  const pts = board.freehandPoints || [];
  const isErase = board.freehandIsErase;
  board.freehandActive  = false;
  board.freehandIsErase = false;
  board.freehandPoints  = [];

  const filtered = [];
  for (const p of pts) {
    if (filtered.length === 0) { filtered.push(p); continue; }
    const last = filtered[filtered.length - 1];
    if (Math.hypot(p.x - last.x, p.y - last.y) >= 2) filtered.push(p);
  }

  if (filtered.length >= 3) {
    fillLassoPolygonInRegion(filtered, isErase);
    board.regionMode = false;
  }
  pgkitNotifyAll();
  draw();
}

/* ============================================================
   Non-pan mousedown — the factory's onBeforeMouseDown hook
   ============================================================
   The factory has already blurred any focused input and claimed the
   pan branch (middle button, or space+left).  Everything that isn't a
   pan lives here.
   ============================================================ */

function _onBeforeMouseDown(e) {
  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left, sy = e.clientY - rect.top;
  const r = fittedImageRect();
  if (!r) return true;

  const overImage = sx >= r.x0 && sx <= r.x0 + r.w
                    && sy >= r.y0 && sy <= r.y0 + r.h;
  const [ix, iy] = screenToImage(sx, sy);

  /* Resize: shift + left in brush region mode, anchored at (ix, iy) */
  if (e.shiftKey && e.button === 0 && overImage
      && board.regionMode && board.regionTool === 'brush'
      && selectedMask()) {
    e.preventDefault();
    _resizeActive    = true;
    _resizeStartX    = sx;
    _resizeStartSize = board.regionSize;
    board.resizeAnchor = { x: ix, y: iy };
    canvas.style.cursor = "ew-resize";
    drawView();
    return true;
  }

  /* Alt+click: select a mask */
  if (e.altKey && e.button === 0) {
    if (overImage) {
      const idx = hitTestMaskAtPoint(ix, iy);
      if (idx >= 0) {
        if (e.shiftKey)                   addMaskToSelection(idx);
        else if (e.ctrlKey || e.metaKey)  toggleMaskSelection(idx);
        else                              replaceMaskSelection(idx);
        pgkitNotifyAll();
        draw();
      }
    }
    return true;
  }

  /* Lasso click-to-place */
  if (board.regionMode && board.regionTool === 'lasso' && selectedMask()) {
    if (e.button === 2) { e.preventDefault(); return true; }
    if (e.button === 0) {
      e.preventDefault();
      if (board.lassoPoints.length === 0 && !overImage) return true;

      const now = performance.now();
      const lastPt = board.lassoPoints[board.lassoPoints.length - 1];
      const tolImg = LASSO_CLOSE_TOL_PX / r.s;

      const isDouble = !!lastPt
        && (now - _lastLassoClickTime) < LASSO_DOUBLE_CLICK_MS
        && Math.hypot(ix - lastPt.x, iy - lastPt.y) <= tolImg;
      _lastLassoClickTime = now;

      if (isDouble && board.lassoPoints.length >= 3) {
        _closeLasso(board.regionSubtract);
        return true;
      }
      if (board.lassoPoints.length >= 3) {
        const first = board.lassoPoints[0];
        if (Math.hypot(ix - first.x, iy - first.y) <= tolImg) {
          _closeLasso(board.regionSubtract);
          return true;
        }
      }
      board.lassoPoints.push({ x: ix, y: iy });
      drawView();
      return true;
    }
  }

  if (!overImage) return true;

  /* Freehand drag starts */
  if (board.regionMode && board.regionTool === 'freehand' && selectedMask()) {
    if (e.button === 0 || e.button === 2) {
      e.preventDefault();
      board.freehandActive  = true;
      board.freehandIsErase = (e.button === 2) || board.regionSubtract;
      board.freehandPoints  = [{ x: ix, y: iy }];
      drawView();
      return true;
    }
  }

  /* Brush stroke starts */
  if (board.regionMode && board.regionTool === 'brush' && selectedMask()) {
    if (e.button === 0 || e.button === 2) {
      e.preventDefault();
      _regionStroke.active  = true;
      _regionStroke.isErase = (e.button === 2) || board.regionSubtract;
      _regionStroke.lastX   = ix;
      _regionStroke.lastY   = iy;
      paintRegionStroke(ix, iy, _regionStroke.isErase, ix, iy);
      drawView();
      return true;
    }
  }

  /* Point adding */
  if (e.button !== 0) return true;
  const sm = selectedMask();
  const isPositive = !e.shiftKey;
  if (sm) {
    const added = addPointToSelectedMask(ix, iy, isPositive);
    if (!added) return true;
    pgkitNotifyAll();
    draw();
    _maybeAutoRun();
  } else {
    const added = addStagingPoint(ix, iy, isPositive);
    if (!added) return true;
    pgkitNotifyAll();
    draw();
  }
  return true;
}

/* ============================================================
   Pan/zoom — from the factory
   ============================================================ */

const _panZoom = installPanZoom(canvas, {
  view, clampPan, zoomAt, resetView,
  _scheduleDrawView,
  onBeforeMouseDown: _onBeforeMouseDown,
});

/* ============================================================
   Contextmenu
   ============================================================ */

canvas.addEventListener("contextmenu", (e) => {
  e.preventDefault();
  if (board.regionMode) return;

  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left, sy = e.clientY - rect.top;
  const r = fittedImageRect();
  if (!r) return;
  if (sx < r.x0 || sx > r.x0 + r.w || sy < r.y0 || sy > r.y0 + r.h) return;
  const [ix, iy] = screenToImage(sx, sy);

  const tolImg = 10 / r.s;
  const sm = selectedMask();
  if (sm) {
    const existingIdx = hitTestPointOnSelectedMask(ix, iy, tolImg);
    const changed = (existingIdx >= 0)
      ? removePointFromSelectedMask(existingIdx)
      : addPointToSelectedMask(ix, iy, false);
    if (!changed) return;
    pgkitNotifyAll();
    draw();
    _maybeAutoRun();
  } else {
    const existingIdx = hitTestStagingPoint(ix, iy, tolImg);
    const changed = (existingIdx >= 0)
      ? removeStagingPoint(existingIdx)
      : addStagingPoint(ix, iy, false);
    if (!changed) return;
    pgkitNotifyAll();
    draw();
  }
});

/* ============================================================
   Mousemove — pan/space branches return early; the factory owns them
   ============================================================ */

canvas.addEventListener("mousemove", (e) => {
  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left, sy = e.clientY - rect.top;
  const r = fittedImageRect();
  const overImage = r && sx >= r.x0 && sx <= r.x0 + r.w
                       && sy >= r.y0 && sy <= r.y0 + r.h;

  if (r) {
    const [ix, iy] = screenToImage(sx, sy);
    board.mouse.x = ix;
    board.mouse.y = iy;
    board.mouse.inside = !!overImage;
  }

  if (_panZoom.isPanActive()) return;
  if (_panZoom.isSpaceDown()) { drawView(); return; }

  if (_resizeActive) {
    if (!e.shiftKey || !(e.buttons & 1)) { _endResize(); return; }
    const dx = sx - _resizeStartX;
    const newSize = Math.max(2, Math.min(500,
      Math.round(_resizeStartSize + dx * _RESIZE_SCALE)));
    if (newSize !== board.regionSize) {
      board.regionSize = newSize;
      const sizeEl = document.getElementById("regionSize");
      if (sizeEl && document.activeElement !== sizeEl) {
        sizeEl.value = String(board.regionSize);
      }
      syncPanelFields();
    }
    drawView();
    return;
  }

  if (board.freehandActive && r) {
    const [ix, iy] = screenToImage(sx, sy);
    const pts = board.freehandPoints;
    if (pts.length === 0) {
      board.freehandPoints = [{ x: ix, y: iy }];
    } else {
      const last = pts[pts.length - 1];
      if (Math.hypot(ix - last.x, iy - last.y) >= 1) {
        pts.push({ x: ix, y: iy });
      }
    }
    drawView();
    return;
  }

  if (_regionStroke.active && overImage) {
    const [ix, iy] = screenToImage(sx, sy);
    paintRegionStroke(ix, iy, _regionStroke.isErase,
                      _regionStroke.lastX, _regionStroke.lastY);
    _regionStroke.lastX = ix;
    _regionStroke.lastY = iy;
    drawView();
    return;
  }

  if (board.regionMode && board.regionTool === 'brush'
      && overImage && selectedMask()) {
    const c = e.shiftKey ? "ew-resize" : "crosshair";
    if (canvas.style.cursor !== c) canvas.style.cursor = c;
    drawView();
    return;
  }

  if (board.lassoPoints.length > 0) { drawView(); return; }

  let hoveredMask = -1;
  let overPoint   = false;
  if (overImage) {
    const [ix, iy] = screenToImage(sx, sy);
    hoveredMask = hitTestMaskAtPoint(ix, iy);
    const tolImg = 10 / r.s;
    const sm = selectedMask();
    if (sm && sm.points.length > 0) {
      overPoint = hitTestPointOnSelectedMask(ix, iy, tolImg) >= 0;
    } else if (!sm && board.stagingPoints.length > 0) {
      overPoint = hitTestStagingPoint(ix, iy, tolImg) >= 0;
    }
  }

  if (hoveredMask !== board.hoveredMaskIdx) {
    board.hoveredMaskIdx = hoveredMask;
    drawView();
  }

  /* Guarded cursor write — see module docstring, CURSOR WRITES. */
  const newCursor = board.regionMode ? "crosshair"
                  : overPoint        ? "not-allowed"
                  : hoveredMask >= 0 ? "pointer"
                  :                    "crosshair";
  if (canvas.style.cursor !== newCursor) canvas.style.cursor = newCursor;
});

/* ============================================================
   Wheel — the factory zooms; update board.mouse to track it
   ============================================================ */

canvas.addEventListener("wheel", (e) => {
  const rect = canvas.getBoundingClientRect();
  const mx = e.clientX - rect.left;
  const my = e.clientY - rect.top;
  const r = fittedImageRect();
  if (r) {
    const [ix, iy] = screenToImage(mx, my);
    board.mouse.x = ix;
    board.mouse.y = iy;
    board.mouse.inside = mx >= r.x0 && mx <= r.x0 + r.w
                      && my >= r.y0 && my <= r.y0 + r.h;
  }
}, { passive: true });

/* ============================================================
   Mouseup / Keyup
   ============================================================ */

window.addEventListener("mouseup", () => {
  if (board.freehandActive) _finishFreehand();
  if (_regionStroke.active) {
    _regionStroke.active = false;
    board.regionStrokeActive = false;
    board.regionMode = false;
    pgkitNotifyAll();
    draw();
  }
  if (_resizeActive) _endResize();
});

window.addEventListener("keyup", (e) => {
  if (e.key === "Shift" && _resizeActive) _endResize();
});

canvas.addEventListener("mouseleave", () => {
  board.mouse.inside = false;
  if (board.hoveredMaskIdx !== -1) board.hoveredMaskIdx = -1;
  if (board.regionMode || board.lassoPoints.length > 0
      || board.freehandActive) {
    drawView();
  } else {
    draw();
  }
  if (_panZoom.isPanActive())      canvas.style.cursor = "grabbing";
  else if (_panZoom.isSpaceDown()) canvas.style.cursor = "grab";
  else                             canvas.style.cursor = "crosshair";
});

/* ============================================================
   Keydown — Space and Home are owned by installPanZoom; skip them
   ============================================================ */

window.addEventListener("keydown", (e) => {
  const t = e.target;
  if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA"
            || t.tagName === "SELECT")) return;

  if (e.key === "Enter" && board.regionMode && board.regionTool === 'lasso'
      && board.lassoPoints.length >= 3) {
    e.preventDefault();
    _closeLasso(board.regionSubtract);
    return;
  }

  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
    e.preventDefault();
    selectAllMasks();
    pgkitNotifyAll();
    draw();
    return;
  }

  if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "z") {
    e.preventDefault();
    import("./pg_panel_bindings.js").then(m => m.redoAction()).catch(() => {});
    return;
  }
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "y") {
    e.preventDefault();
    import("./pg_panel_bindings.js").then(m => m.redoAction()).catch(() => {});
    return;
  }
  if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "z") {
    e.preventDefault();
    import("./pg_panel_bindings.js").then(m => m.undoAction()).catch(() => {});
    return;
  }

  if (e.ctrlKey || e.metaKey) return;

  const n = parseInt(e.key, 10);
  if (n >= 1 && n <= 9 && board.masks.length >= n) {
    e.preventDefault();
    if (e.shiftKey) addMaskToSelection(n - 1);
    else            replaceMaskSelection(n - 1);
    pgkitNotifyAll();
    draw();
    return;
  }

  if (e.key === "Enter" || e.key.toLowerCase() === "r") {
    e.preventDefault();
    if (board.running) return;
    import("./pg_panel_bindings.js")
      .then(m => {
        if (e.shiftKey || !selectedMask()) return m.runSegmentAllAction();
        return m.runRefineAction();
      })
      .catch(() => {});
    return;
  }

  if (e.key.toLowerCase() === "m") {
    e.preventDefault();
    board.refineModel = (board.refineModel === 'sam2') ? 'sam3' : 'sam2';
    pgkitNotifyAll();
    draw();
    return;
  }

  if (e.key.toLowerCase() === "b") {
    e.preventDefault();
    if (!selectedMask()) return;
    const order = ['brush', 'lasso', 'freehand'];
    const idx = order.indexOf(board.regionTool);
    board.regionTool = order[(idx + 1) % order.length];
    board.regionMode = true;
    board.lassoPoints = [];
    board.freehandPoints = [];
    board.freehandActive = false;
    board.freehandIsErase = false;
    _lastLassoClickTime = 0;
    pgkitNotifyAll();
    draw();
    return;
  }

  if (e.key === "Escape") {
    e.preventDefault();
    if (board.freehandActive) {
      board.freehandActive  = false;
      board.freehandIsErase = false;
      board.freehandPoints  = [];
      pgkitNotifyAll();
      draw();
      return;
    }
    if (_cancelLasso()) return;
    if (board.regionMode) {
      board.regionMode = false;
      pgkitNotifyAll();
      draw();
      return;
    }
    clearMaskSelection();
    pgkitNotifyAll();
    draw();
  }
});
"""