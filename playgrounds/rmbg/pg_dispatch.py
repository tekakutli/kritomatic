"""The draw orchestrator and the canvas event listeners.

Pan / zoom / space / Home come from `installPanZoom` (pgruntime
shared factory — same one inpaint uses).  Pan wins over
context-rectangle interaction (space+left or middle-click starts a
pan even when the cursor is over a context handle) — matching the
pre-port priority tree.

The priority tree after pan (the `onBeforeMouseDown` callback):
  1. Left-click on context handle/interior → context drag
  2. Nothing → no-op

Mousemove stays local for the context drag and context hover.  Pan
and space-held mousemoves are handled by the factory and skipped
here via `_panZoom.isPanActive()` / `isSpaceDown()`.

Every cursor/redraw path uses `_scheduleDrawView` (canvas-only
scheduler), matching inpaint.  The base's `_scheduleDrawView`
coalesces multiple events inside one `requestAnimationFrame`; on a
200 Hz mousemove stream this halves the number of actual repaints.

Visibility / focus / pageshow returns call `resize()` directly —
the base's `resize()` reallocates the canvas buffer, clears
`_layerSigs.image`, re-clamps pan, and fires a full redraw.  That
combination is what fixes the "canvas clears on tab focus return"
bug; no separate invalidation needed.

NO MASK STACK
=============
The alt-click mask selection, mask hover, and keyboard mask
shortcuts inherited from inpaint are gone — there is no mask stack
anymore.  Context-rectangle dragging is the only canvas
interaction beyond pan / zoom."""

DISPATCH_JS = r"""
import {
  canvas, board, screenToImage, fittedImageRect,
  view, clampPan, zoomAt, resetView, resize,
  _scheduleDrawView,
} from "./pg_state.js";
import {
  hitContextRect, handleCursor, applyContextDrag,
  ensureDefaultContext,
} from "./pg_context.js";
import { drawView } from "./pg_view.js";
import { syncPanelFields } from "./pg_panel_fields.js";
import { installPanZoom } from "./pgruntime/js/pan_zoom.js";
import { scheduleSync } from "./pg_sync.js";
import { pgkitNotifyAll } from "./pgkit/remote_client.js";

export function draw() {
  drawView();
  syncPanelFields();
}

/* ============================================================
   Interaction state
   ============================================================ */

let _contextDrag = {
  active: false,
  handle: null,
  startIx: 0,
  startIy: 0,
  startRect: null,
};

/* ============================================================
   Mousedown priority (pan handled by the factory)
   ============================================================ */

function _mousedownPriority(e) {
  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left, sy = e.clientY - rect.top;
  const r = fittedImageRect();
  if (!r) return false;

  const [ix, iy] = screenToImage(sx, sy);

  if (e.button === 0 && board.contextEnabled) {
    ensureDefaultContext();
    const hit = hitContextRect(r, ix, iy);
    if (hit) {
      e.preventDefault();
      _contextDrag.active    = true;
      _contextDrag.handle    = (hit.kind === 'handle') ? hit.handle : 'move';
      _contextDrag.startIx   = ix;
      _contextDrag.startIy   = iy;
      _contextDrag.startRect = {
        x: board.context.x,
        y: board.context.y,
        w: board.context.w,
        h: board.context.h,
      };
      board.context.activeHandle = _contextDrag.handle;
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
  let ix = 0, iy = 0, overImage = false;
  if (r) {
    [ix, iy] = screenToImage(sx, sy);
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
      ix, iy,
      _contextDrag.handle,
      e.shiftKey);
    board.context.x = newRect.x;
    board.context.y = newRect.y;
    board.context.w = newRect.w;
    board.context.h = newRect.h;
    canvas.style.cursor = (_contextDrag.handle === 'move')
      ? 'grabbing'
      : handleCursor(_contextDrag.handle);
    _scheduleDrawView();
    return;
  }

  if (board.contextEnabled && r && !_contextDrag.active) {
    const hit = hitContextRect(r, ix, iy);
    if (hit) {
      canvas.style.cursor = (hit.kind === 'handle')
        ? handleCursor(hit.handle)
        : handleCursor('move');
      _scheduleDrawView();
      return;
    }
  }

  canvas.style.cursor = "crosshair";
});

/* ============================================================
   Mouseup — context drag end (pan handled by the factory)
   ============================================================ */

window.addEventListener("mouseup", () => {
  if (_contextDrag.active) {
    _contextDrag.active = false;
    _contextDrag.handle = null;
    _contextDrag.startRect = null;
    board.context.activeHandle = null;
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
  if (_panZoom.isPanActive()) {
    canvas.style.cursor = "grabbing";
  } else if (_panZoom.isSpaceDown()) {
    canvas.style.cursor = "grab";
  } else {
    canvas.style.cursor = "crosshair";
  }
  _scheduleDrawView();
});

/* ============================================================
   Visibility / focus — resize() handles the whole redraw
   ============================================================
   `resize()` (from makeStateBase) reallocates the canvas buffer,
   clears `_layerSigs.image`, re-clamps pan, and fires `_drawFn()`
   (which is `draw`).  That is exactly what a return-from-background
   needs — no separate invalidation required.

   `pageshow` covers the back/forward-cache case, which the other
   two events don't; guard on `e.persisted` to avoid double-firing
   on initial load. */

function _redrawAfterReturn() {
  resize();
}

document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") _redrawAfterReturn();
});

window.addEventListener("focus", _redrawAfterReturn);

window.addEventListener("pageshow", (e) => {
  if (e.persisted) _redrawAfterReturn();
});
"""