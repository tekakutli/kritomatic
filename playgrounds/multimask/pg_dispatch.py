"""draw() and canvas event listeners.

Pan/zoom goes through `installPanZoom` from pgruntime.  Pan wins
over area selection — space+drag or middle-click starts a pan even
when the cursor is over a mask.  Matches the factory's check order
and multimask's original behaviour.

The area-selection logic (alt+click to select without changing
focus, plain click to select/deselect) is the `onBeforeMouseDown`
callback.

Hover is a separate mousemove handler that calls `hoverArea()`
(canvas-only repaint via `_scheduleDrawView`); skipped when pan or
space is active.
"""

DISPATCH_JS = r"""
import {
  canvas, board, view,
  screenToImage, fittedImageRect,
  clampPan, zoomAt, resetView,
  _scheduleDrawView,
} from "./pg_state.js";
import { hitTestAreaAtPoint } from "./pg_pixels.js";
import { selectArea, hoverArea } from "./pg_areas.js";
import { installPanZoom } from "./pgruntime/js/pan_zoom.js";
import { drawView } from "./pg_view.js";
import { syncAreaList } from "./pg_panel_lists.js";
import { syncPanelFields } from "./pg_panel_fields.js";

export function draw() {
  drawView();
  syncPanelFields();
  syncAreaList();
}

/* ============================================================
   Area selection — onBeforeMouseDown
   ============================================================ */

function _hitAtScreen(sx, sy) {
  const r = fittedImageRect();
  if (!r) return null;
  const [ix, iy] = screenToImage(sx, sy);
  const overImage = ix >= 0 && ix <= board.imageWidth
                 && iy >= 0 && iy <= board.imageHeight;
  return overImage ? hitTestAreaAtPoint(ix, iy) : null;
}

function _mousedownPriority(e) {
  if (e.button !== 0) return false;

  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left, sy = e.clientY - rect.top;
  const hitId = _hitAtScreen(sx, sy);

  if (e.altKey) {
    if (hitId) { selectArea(hitId); draw(); }
    return true;
  }

  selectArea(hitId);
  draw();
  return true;
}

/* ============================================================
   Pan / zoom — from the factory
   ============================================================ */

const _panZoom = installPanZoom(canvas, {
  view, clampPan, zoomAt, resetView,
  _scheduleDrawView,
  onBeforeMouseDown: _mousedownPriority,
});

/* ============================================================
   Contextmenu suppress (no browser menu on canvas)
   ============================================================ */

canvas.addEventListener("contextmenu", (e) => e.preventDefault());

/* ============================================================
   Hover — canvas-only repaint via _scheduleDrawView
   ============================================================ */

canvas.addEventListener("mousemove", (e) => {
  if (_panZoom.isPanActive()) return;
  if (_panZoom.isSpaceDown()) { canvas.style.cursor = "grab"; return; }

  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left, sy = e.clientY - rect.top;
  const hitId = _hitAtScreen(sx, sy);
  hoverArea(hitId);
  canvas.style.cursor = hitId ? "pointer" : "default";
});

/* ============================================================
   Keyboard — Escape / 1-9 (Space, Home, 0 handled by factory)
   ============================================================ */

window.addEventListener("keydown", (e) => {
  const t = e.target;
  if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA"
            || t.tagName === "SELECT")) return;

  if (e.key === "Escape") {
    e.preventDefault();
    selectArea(null);
    draw();
    return;
  }

  const n = parseInt(e.key, 10);
  if (n >= 1 && n <= 9 && board.areas.length >= n) {
    e.preventDefault();
    selectArea(board.areas[n - 1].id);
    draw();
  }
});
"""
