"""Mouse handling: area-handle drag, viewer drag/resize, pan/zoom.

Pan/zoom goes through `installPanZoom` from pgruntime.  Pan wins
over area/viewer interaction (space+left or middle-click starts a
pan even when the cursor is over a handle) — matches the factory's
check order and outpaint's original priority tree.

The area-handle → viewer-handle → viewer-interior priority tree is
the `onBeforeMouseDown` callback.

AREA-HANDLE DRAG
================
The drag itself lives in `pg_state.js` (`beginAreaDrag` /
`updateAreaDrag` / `endAreaDrag`).  This module wires the three
phases to the mouse events and puts the resize cursor on hover.

STATE SYNC AT DRAG END
======================
`syncNow()` fires once at mouseup for area/viewer drags, bypassing
the debounce so a Run clicked right after a drag sees the settled
values.  Pan is not synced (it doesn't affect `/params`).
"""

DISPATCH_JS = r"""
import {
  canvas, board, view,
  screenToImage, fittedImageRect,
  clampPan, zoomAt, resetView,
  beginAreaDrag, updateAreaDrag, endAreaDrag,
  _scheduleDraw,
} from "./pg_state.js";
import {
  hitTestViewerHandle, hitTestViewerInterior,
  hitTestAreaHandle,
  viewerCursorFor, applyViewerMove, applyViewerResize,
} from "./pg_viewer.js";
import { installPanZoom } from "./pgruntime/js/pan_zoom.js";

/* ============================================================
   Area / viewer hit-testing priority — onBeforeMouseDown
   ============================================================ */

function _mousedownPriority(e) {
  if (e.button !== 0) return false;
  if (!board.areaWidth || !board.areaHeight) return false;

  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left, sy = e.clientY - rect.top;
  const r = fittedImageRect();
  if (!r) return false;
  const [cx, cy] = screenToImage(sx, sy);

  // 0) Area corner handle — highest priority
  const areaHandle = hitTestAreaHandle(sx, sy, r);
  if (areaHandle) {
    beginAreaDrag(areaHandle, sx, sy);
    canvas.style.cursor = viewerCursorFor(areaHandle);
    e.preventDefault();
    return true;
  }

  // 1) Viewer corner handle
  const viewerHandle = hitTestViewerHandle(sx, sy, r);
  if (viewerHandle) {
    board.viewerDragActive  = true;
    board.viewerDragHandle  = viewerHandle;
    board.viewerDragStart   = { ...board.viewer };
    board.viewerDragStartIx = cx;
    board.viewerDragStartIy = cy;
    canvas.style.cursor = viewerCursorFor(viewerHandle);
    e.preventDefault();
    return true;
  }

  // 2) Viewer interior
  if (hitTestViewerInterior(cx, cy)) {
    board.viewerDragActive  = true;
    board.viewerDragHandle  = 'move';
    board.viewerDragStart   = { ...board.viewer };
    board.viewerDragStartIx = cx;
    board.viewerDragStartIy = cy;
    canvas.style.cursor = 'move';
    e.preventDefault();
    return true;
  }

  return false;
}

/* ============================================================
   Pan / zoom — from the factory
   ============================================================ */

const _panZoom = installPanZoom(canvas, {
  view, clampPan, zoomAt, resetView,
  _scheduleDrawView: _scheduleDraw,
  onBeforeMouseDown: _mousedownPriority,
});

/* ============================================================
   Contextmenu suppress
   ============================================================ */

canvas.addEventListener("contextmenu", (e) => e.preventDefault());

/* ============================================================
   Drag tracking (pan handled by factory)
   ============================================================ */

canvas.addEventListener("mousemove", (e) => {
  if (_panZoom.isPanActive()) return;
  if (_panZoom.isSpaceDown()) { canvas.style.cursor = "grab"; return; }

  if (!board.areaWidth || !board.areaHeight) {
    canvas.style.cursor = "default";
    return;
  }

  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left, sy = e.clientY - rect.top;
  const r = fittedImageRect();
  if (!r) return;
  const [cx, cy] = screenToImage(sx, sy);

  if (board.areaDragActive) {
    updateAreaDrag(sx, sy);
    canvas.style.cursor = viewerCursorFor(board.areaDragHandle);
    return;
  }

  if (board.viewerDragActive) {
    if (board.viewerDragHandle === 'move') {
      const dx = cx - board.viewerDragStartIx;
      const dy = cy - board.viewerDragStartIy;
      applyViewerMove(dx, dy);
    } else {
      applyViewerResize(board.viewerDragHandle, cx, cy);
    }
    _scheduleDraw();
    return;
  }

  // Hover priority — same order as mousedown.
  const areaHandle = hitTestAreaHandle(sx, sy, r);
  if (areaHandle) {
    canvas.style.cursor = viewerCursorFor(areaHandle);
    return;
  }
  const viewerHandle = hitTestViewerHandle(sx, sy, r);
  if (viewerHandle) {
    canvas.style.cursor = viewerCursorFor(viewerHandle);
    return;
  }
  if (hitTestViewerInterior(cx, cy)) {
    canvas.style.cursor = "move";
    return;
  }
  canvas.style.cursor = "crosshair";
});

/* ============================================================
   Mouseup — area/viewer drag-end (pan handled by factory)
   ============================================================ */

window.addEventListener("mouseup", () => {
  let dragEnded = false;
  if (board.areaDragActive) {
    endAreaDrag();
    canvas.style.cursor = "crosshair";
    dragEnded = true;
  }
  if (board.viewerDragActive) {
    board.viewerDragActive = false;
    board.viewerDragHandle = null;
    board.viewerDragStart  = null;
    canvas.style.cursor = "crosshair";
    dragEnded = true;
    if (window._outpaintOnDragEnd) window._outpaintOnDragEnd();
  }
  if (dragEnded) {
    import("./pg_state.js").then(m => m.syncNow()).catch(() => {});
  }
});

/* ============================================================
   Mouseleave
   ============================================================ */

canvas.addEventListener("mouseleave", () => {
  board.mouse.inside = false;
});
"""
