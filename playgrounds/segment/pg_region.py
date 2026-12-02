"""Region canvas: lazy allocation, stroke painting, lasso fill, clear.

Every entry point calls `_scheduleDraw()` on state changes (region
visibility, stroke completion) so the canvas reflects the region
promptly.  The actual region-tool dispatch (brush vs lasso vs
freehand, add vs subtract) lives in `pg_dispatch.js`; this module
owns only the canvas-level mutations.

STROKE OPTIMISATION
===================
Two independent optimisations apply to `paintRegionStroke`:

  · **One fill per paint, not N.**  Every step along the stroke is
    an arc.  Combining all step-arcs into one path and calling
    `fill()` once is visually identical to calling `fill()` per arc,
    because the brush colour is fully opaque and the composite op
    (`source-over` when adding, `destination-out` when erasing) is
    idempotent per pixel: painting the same opaque colour twice on
    the same pixel gives the same result as painting it once, and
    erasing the same pixel twice gives the same result as erasing it
    once.  On a fast drag with 10+ steps that's 10+ GPU `fill` calls
    collapsed into one.

  · **Composite dirty-rect tracking.**  The stroke paints only
    inside the capsule from `(lastX, lastY)` to `(ix, iy)` with
    radius `r`.  `paintRegionStroke` accumulates that capsule's
    bounding box into `sm._strokeDirtyRect`.  `pg_view_region.js`'s
    `_drawLiveRegionStroke` consumes the rect on the next draw and
    updates only that sub-region of the composite, instead of
    rebuilding the full W×H composite every stroke frame.  Cleared
    by `_drawLiveRegionStroke` after the update."""

REGION_JS = r"""
import { board, _scheduleDraw } from "./pg_state.js";
import { selectedMask } from "./pg_masks.js";

/* ============================================================
   Region canvas
   ============================================================ */

export function _ensureRegionCanvas(mask) {
  if (mask.regionCanvas) return mask.regionCanvas;
  const c = document.createElement("canvas");
  c.width  = board.imageWidth;
  c.height = board.imageHeight;
  mask.regionCanvas = c;
  return c;
}

export function clearSelectedMaskRegion() {
  const m = selectedMask();
  if (!m || !m.regionCanvas) return false;
  m.regionCanvas = null;
  m._regionEdgePoints = null;
  m._regionChains = null;
  m._regionVersion = (m._regionVersion || 0) + 1;
  m._strokeDirtyRect = null;
  board.regionStrokeActive = false;
  _scheduleDraw();
  return true;
}

export function paintRegionStroke(ix, iy, isErase, lastX, lastY) {
  const m = selectedMask();
  if (!m) return false;
  const c = _ensureRegionCanvas(m);
  const rctx = c.getContext("2d");
  const r = Math.max(1, board.regionSize) / 2;
  const color = isErase ? "rgba(0,0,0,1)" : "rgba(255, 200, 80, 1)";
  rctx.globalCompositeOperation = isErase ? "destination-out" : "source-over";

  const dist = Math.hypot(ix - lastX, iy - lastY);
  const stepPx = Math.max(1, r * 0.5);
  const steps = Math.max(1, Math.ceil(dist / stepPx));

  /* Single-path brush stroke.  All step-arcs go into one path, then
     one fill.  Safe because colour is opaque and the composite op is
     idempotent per pixel.  See the module docstring,
     STROKE OPTIMISATION. */
  rctx.beginPath();
  for (let s = 0; s <= steps; s++) {
    const t = s / steps;
    const px = lastX + (ix - lastX) * t;
    const py = lastY + (iy - lastY) * t;
    rctx.moveTo(px + r, py);
    rctx.arc(px, py, r, 0, Math.PI * 2);
  }
  rctx.fillStyle = color;
  rctx.fill();

  /* Accumulate the composite dirty rect.  Reset on stroke start
     (`regionStrokeActive` is false on the first paint of a stroke —
     `pg_dispatch.js` clears it on mouseup).  Consumed and nulled by
     `pg_view_region.js::_drawLiveRegionStroke`.  See the module
     docstring, STROKE OPTIMISATION. */
  if (!board.regionStrokeActive) m._strokeDirtyRect = null;

  const dirtyX = Math.max(0, Math.min(lastX, ix) - r);
  const dirtyY = Math.max(0, Math.min(lastY, iy) - r);
  const dirtyR = Math.min(c.width,  Math.max(lastX, ix) + r);
  const dirtyB = Math.min(c.height, Math.max(lastY, iy) + r);

  if (m._strokeDirtyRect) {
    const d = m._strokeDirtyRect;
    const nx = Math.min(d.x, dirtyX);
    const ny = Math.min(d.y, dirtyY);
    const nr = Math.max(d.x + d.w, dirtyR);
    const nb = Math.max(d.y + d.h, dirtyB);
    m._strokeDirtyRect = { x: nx, y: ny, w: nr - nx, h: nb - ny };
  } else {
    m._strokeDirtyRect = {
      x: dirtyX, y: dirtyY, w: dirtyR - dirtyX, h: dirtyB - dirtyY,
    };
  }

  board.regionStrokeActive = true;
  board.regionStrokeIsErase = !!isErase;
  m._regionEdgePoints = null;
  m._regionChains = null;
  m._regionVersion = (m._regionVersion || 0) + 1;
  return true;
}

export function fillLassoPolygonInRegion(points, isErase) {
  const m = selectedMask();
  if (!m || points.length < 3) return false;
  const c = _ensureRegionCanvas(m);
  const rctx = c.getContext("2d");
  rctx.globalCompositeOperation = isErase ? "destination-out" : "source-over";
  rctx.beginPath();
  rctx.moveTo(points[0].x, points[0].y);
  for (let i = 1; i < points.length; i++) rctx.lineTo(points[i].x, points[i].y);
  rctx.closePath();
  rctx.fillStyle = isErase ? "rgba(0,0,0,1)" : "rgba(255, 200, 80, 1)";
  rctx.fill();
  m._regionEdgePoints = null;
  m._regionChains = null;
  m._regionVersion = (m._regionVersion || 0) + 1;
  m._strokeDirtyRect = null;
  return true;
}
"""