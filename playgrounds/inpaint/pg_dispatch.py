"""The draw orchestrator and the canvas event listeners.

Pan / zoom / space / Home / 0 / crosshair-initialisation come from
`installPanZoom`.  Pan wins over context-rect interaction (space+left
or middle-click starts a pan even when the cursor is over a context
handle) — matching the pre-port priority tree.

The priority tree after pan (the `onBeforeMouseDown` callback):
  1. Alt+click → mask selection (rotated image coords)
  2. Left-click on context handle/interior → context drag
  3. Nothing → no-op (mask deselect is on Escape, not click)

Mousemove stays local for the context drag, context hover, and mask
hover.  Pan and space-held mousemoves are handled by the factory and
skipped here via `_panZoom.isPanActive()` / `isSpaceDown()`.

Every cursor/redraw path uses `_scheduleDrawView` (canvas-only
scheduler), matching magi and layout.  Full `draw()` is used only
where the mask list or panel field actually needs updating — alt+click
selection, Escape, Ctrl+A, mask-number shortcuts.
"""

DISPATCH_JS = r"""
import {
  canvas, board, view,
  screenToImage, screenToImageUnrotated, fittedImageRect,
  clampPan, zoomAt, resetView,
  _scheduleDraw, _scheduleDrawView,
} from "./pg_state.js";
import {
  selectedMask,
  toggleMaskSelection, addMaskToSelection, replaceMaskSelection,
  clearMaskSelection, selectAllMasks,
} from "./pg_masks.js";
import { hitTestMaskAtPoint } from "./pg_pixels.js";
import {
  hitContextRect, handleCursor, applyContextDrag,
  ensureDefaultContext,
} from "./pg_inpaint.js";
import { drawView } from "./pg_view.js";
import { installPanZoom } from "./pgruntime/js/pan_zoom.js";
import { syncMaskList } from "./pg_panel_lists.js";
import { syncPanelFields } from "./pg_panel_fields.js";
import { scheduleSync } from "./pg_sync.js";
import { pgkitNotifyAll } from "./pgkit/remote_client.js";

export function draw() {
  drawView();
  syncPanelFields();
  syncMaskList();
}

/* ============================================================
   Context-rect drag state
   ============================================================ */

let _contextDrag = {
  active: false,
  handle: null,
  startIx: 0,
  startIy: 0,
  startRect: null,
};

/* ============================================================
   Mousedown — the priority tree (pan handled by the factory)
   ============================================================ */

function _mousedownPriority(e) {
  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left, sy = e.clientY - rect.top;
  const r = fittedImageRect();
  if (!r) return false;

  const [ix, iy] = screenToImage(sx, sy);
  const [uix, uiy] = screenToImageUnrotated(sx, sy);
  const overImage = ix >= 0 && ix <= board.imageWidth
                 && iy >= 0 && iy <= board.imageHeight;

  if (e.altKey && e.button === 0) {
    if (overImage) {
      const idx = hitTestMaskAtPoint(ix, iy);
      if (idx >= 0) {
        if (e.shiftKey)                  addMaskToSelection(idx);
        else if (e.ctrlKey || e.metaKey) toggleMaskSelection(idx);
        else                             replaceMaskSelection(idx);
        pgkitNotifyAll();
        scheduleSync();
        draw();
      }
    }
    return true;
  }

  if (e.button === 0 && board.inpaintEnabled) {
    ensureDefaultContext();
    const hit = hitContextRect(r, uix, uiy);
    if (hit) {
      e.preventDefault();
      _contextDrag.active    = true;
      _contextDrag.handle    = (hit.kind === 'handle') ? hit.handle : 'move';
      _contextDrag.startIx   = uix;
      _contextDrag.startIy   = uiy;
      _contextDrag.startRect = {
        x: board.inpaintContext.x,
        y: board.inpaintContext.y,
        w: board.inpaintContext.w,
        h: board.inpaintContext.h,
      };
      board.inpaintContext.activeHandle = _contextDrag.handle;
      canvas.style.cursor = (_contextDrag.handle === 'move')
        ? 'grabbing'
        : handleCursor(_contextDrag.handle);
      _scheduleDrawView();
      return true;
    }
  }

  return false;
}

const _panZoom = installPanZoom(canvas, {
  view, clampPan, zoomAt, resetView,
  _scheduleDrawView,
  onBeforeMouseDown: _mousedownPriority,
});

/* ============================================================
   Contextmenu
   ============================================================ */

canvas.addEventListener("contextmenu", (e) => e.preventDefault());

/* ============================================================
   Mousemove — context drag + hover (pan handled by the factory)
   ============================================================ */

canvas.addEventListener("mousemove", (e) => {
  if (_panZoom.isPanActive()) return;
  if (_panZoom.isSpaceDown()) {
    canvas.style.cursor = "grab";
    return;
  }

  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left, sy = e.clientY - rect.top;

  const r = fittedImageRect();
  let ix = 0, iy = 0, uix = 0, uiy = 0, overImage = false;
  if (r) {
    [ix, iy] = screenToImage(sx, sy);
    [uix, uiy] = screenToImageUnrotated(sx, sy);
    board.mouse.x = ix;
    board.mouse.y = iy;
    overImage = ix >= 0 && ix <= board.imageWidth
             && iy >= 0 && iy <= board.imageHeight;
    board.mouse.inside = overImage;
  }

  if (_contextDrag.active && r) {
    const newRect = applyContextDrag(
      _contextDrag.startRect,
      _contextDrag.startIx, _contextDrag.startIy,
      uix, uiy,
      _contextDrag.handle,
      e.shiftKey);
    board.inpaintContext.x = newRect.x;
    board.inpaintContext.y = newRect.y;
    board.inpaintContext.w = newRect.w;
    board.inpaintContext.h = newRect.h;
    canvas.style.cursor = (_contextDrag.handle === 'move')
      ? 'grabbing'
      : handleCursor(_contextDrag.handle);
    _scheduleDrawView();
    return;
  }

  if (board.inpaintEnabled && r && !_contextDrag.active) {
    const hit = hitContextRect(r, uix, uiy);
    if (hit) {
      canvas.style.cursor = (hit.kind === 'handle')
        ? handleCursor(hit.handle)
        : handleCursor('move');
      if (board.hoveredMaskIdx !== -1) {
        board.hoveredMaskIdx = -1;
        _scheduleDrawView();
      }
      return;
    }
  }

  let hoveredMask = -1;
  if (overImage) {
    hoveredMask = hitTestMaskAtPoint(ix, iy);
  }

  if (hoveredMask !== board.hoveredMaskIdx) {
    board.hoveredMaskIdx = hoveredMask;
    _scheduleDrawView();
  }

  if (hoveredMask >= 0) canvas.style.cursor = "pointer";
  else                  canvas.style.cursor = "crosshair";
});

/* ============================================================
   Mouseup — context drag end
   ============================================================ */

window.addEventListener("mouseup", () => {
  if (_contextDrag.active) {
    _contextDrag.active = false;
    _contextDrag.handle = null;
    _contextDrag.startRect = null;
    board.inpaintContext.activeHandle = null;
    canvas.style.cursor = "crosshair";
    pgkitNotifyAll();
    scheduleSync();
    _scheduleDrawView();
  }
});

/* ============================================================
   Mouseleave
   ============================================================ */

canvas.addEventListener("mouseleave", () => {
  board.mouse.inside = false;
  if (board.hoveredMaskIdx !== -1) {
    board.hoveredMaskIdx = -1;
    _scheduleDrawView();
  }
});

/* ============================================================
   Keyboard — Escape, Ctrl+A, mask-number shortcuts.
   Space / Home / 0 are in the factory.
   ============================================================ */

window.addEventListener("keydown", (e) => {
  const t = e.target;
  if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA"
            || t.tagName === "SELECT")) return;

  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
    e.preventDefault();
    selectAllMasks();
    pgkitNotifyAll();
    scheduleSync();
    draw();
    return;
  }

  if (e.ctrlKey || e.metaKey) return;

  const n = parseInt(e.key, 10);
  if (n >= 1 && n <= 9 && board.masks.length >= n) {
    e.preventDefault();
    if (e.shiftKey) addMaskToSelection(n - 1);
    else            replaceMaskSelection(n - 1);
    pgkitNotifyAll();
    scheduleSync();
    draw();
    return;
  }

  if (e.key === "Escape") {
    e.preventDefault();
    clearMaskSelection();
    pgkitNotifyAll();
    scheduleSync();
    draw();
  }
});
"""