"""Region rendering.

Two modes:

  live stroke    — while `board.regionStrokeActive` is true, show the
                   inverted image under the region mask.  During an
                   erase stroke, tint the region red.
  idle           — after the stroke, trace the region boundary and
                   place a dot every few screen-pixels along it.  The
                   boundary trace is expensive; the result is cached
                   on the mask entry (`_regionEdgePoints`,
                   `_regionChains`) and invalidated by `pg_region` on
                   every mutation.

Draws on the REGION canvas (`regionCtx`, `#regionCanvas`), a
transparent overlay stacked above `#c`.  Region content is
independent of the image, mask tints, points, drafts, and chrome
text — repainting the region never touches any of them, and
`pg_view.js`'s sig check skips region repaints entirely when the
region hasn't changed (hover, point-click, pan-only chrome update).

INCREMENTAL LIVE-STROKE COMPOSITE
=================================
`_drawLiveRegionStroke` maintains a persistent composite canvas
(`_strokeCompositeCanvas`) that holds `inverted ∩ region`, optionally
tinted during erase.  The composite is rebuilt in full only when:

  · the inverted image changes (`board.imageHash`),
  · the composite canvas is resized (W/H change),
  · the mask's `regionCanvas` object is replaced (mask swap,
    clear-then-repaint, image swap that resized the region canvas).

Otherwise, if `pg_region.js::paintRegionStroke` recorded a
`_strokeDirtyRect` on the mask, only that sub-rect is
re-composited — `clearRect` + `drawImage(inverted)` +
`drawImage(region, destination-in)` + optional tint, all clipped to
the dirty rect.  On any other redraw during a stroke (e.g. a zoom
that flips `_transformKey` in the sig, with no intervening paint),
`_strokeDirtyRect` is null and the composite is used as-is.

The previous implementation rebuilt the entire composite every
stroke frame — ~3M pixel-ops per frame for a 1024² image.  The
incremental path reduces that to a capsule's bounding box, which on
a typical mousemove is 30×30 to 500×500.  See `pg_region.js`'s
module docstring for the paint-side half of this optimisation.

Composite state is tracked at module scope (not on the mask) because
there is exactly one composite canvas, shared by the currently
painted mask.  The `_compositeRegionCanvas` reference check catches
mask swap, clear, and image-swap-triggered regionCanvas recreation
in O(1)."""

VIEW_REGION_JS = r"""
import { regionCtx, board } from "./pg_state.js";
import { selectedMask } from "./pg_masks.js";

/* ============================================================
   Live stroke preview
   ============================================================ */

let _invertedImageCache    = null;
let _invertedImageKey      = null;
let _strokeCompositeCanvas = null;

/* Composite cache validity.  When any of these disagree with the
   current draw's inputs, the composite is rebuilt in full.  See the
   module docstring, INCREMENTAL LIVE-STROKE COMPOSITE. */
let _compositeImgKey          = null;
let _compositeW               = 0;
let _compositeH               = 0;
let _compositeRegionCanvas    = null;

function _getInvertedImage() {
  if (!board.imageEl) return null;
  const key = board.imageHash || "none";
  if (_invertedImageCache && _invertedImageKey === key) {
    return _invertedImageCache;
  }

  const W = board.imageWidth, H = board.imageHeight;
  const cv = document.createElement("canvas");
  cv.width = W; cv.height = H;
  const cx = cv.getContext("2d");

  if (typeof cx.filter === "string") {
    cx.filter = "invert(1)";
    cx.drawImage(board.imageEl, 0, 0, W, H);
    cx.filter = "none";
  } else {
    cx.drawImage(board.imageEl, 0, 0, W, H);
    const id = cx.getImageData(0, 0, W, H);
    const d  = id.data;
    for (let i = 0; i < d.length; i += 4) {
      d[i]     = 255 - d[i];
      d[i + 1] = 255 - d[i + 1];
      d[i + 2] = 255 - d[i + 2];
    }
    cx.putImageData(id, 0, 0);
  }

  _invertedImageCache = cv;
  _invertedImageKey   = key;
  return cv;
}

function _getStrokeCompositeCanvas(W, H) {
  if (_strokeCompositeCanvas &&
      _strokeCompositeCanvas.width  === W &&
      _strokeCompositeCanvas.height === H) {
    return _strokeCompositeCanvas;
  }
  const cv = document.createElement("canvas");
  cv.width = W; cv.height = H;
  _strokeCompositeCanvas = cv;
  /* A fresh canvas has no valid composite content — force the next
     full-rebuild branch. */
  _compositeImgKey = null;
  _compositeW      = 0;
  _compositeH      = 0;
  return cv;
}

function _drawLiveRegionStroke(r, sm) {
  const W = sm.regionCanvas.width;
  const H = sm.regionCanvas.height;

  const inverted = _getInvertedImage();
  if (!inverted) {
    /* No source image — fall back to showing the raw region.  Clear
       any pending dirty rect so the next stroke rebuilds cleanly. */
    sm._strokeDirtyRect = null;
    regionCtx.save();
    regionCtx.globalAlpha = 0.45;
    regionCtx.globalCompositeOperation = "screen";
    regionCtx.imageSmoothingEnabled = false;
    regionCtx.drawImage(sm.regionCanvas, r.x0, r.y0, r.w, r.h);
    regionCtx.restore();
    return;
  }

  const comp = _getStrokeCompositeCanvas(W, H);
  const cctx = comp.getContext("2d");
  const imgKey = board.imageHash || "none";

  const needsFullRebuild =
       _compositeImgKey       !== imgKey
    || _compositeW            !== W
    || _compositeH            !== H
    || _compositeRegionCanvas !== sm.regionCanvas;

  if (needsFullRebuild) {
    cctx.globalCompositeOperation = "source-over";
    cctx.clearRect(0, 0, W, H);
    cctx.drawImage(inverted, 0, 0);
    cctx.globalCompositeOperation = "destination-in";
    cctx.drawImage(sm.regionCanvas, 0, 0);
    if (board.regionStrokeIsErase) {
      cctx.globalCompositeOperation = "source-atop";
      cctx.fillStyle = "rgba(255, 60, 90, 0.30)";
      cctx.fillRect(0, 0, W, H);
    }
    cctx.globalCompositeOperation = "source-over";

    _compositeImgKey       = imgKey;
    _compositeW            = W;
    _compositeH            = H;
    _compositeRegionCanvas = sm.regionCanvas;
  } else if (sm._strokeDirtyRect) {
    /* Incremental update: re-composite only the rect the stroke
       painted since the last draw.  Same op sequence as the full
       rebuild, clipped to the dirty rect so composite content
       outside it (from prior frames) is preserved. */
    const d = sm._strokeDirtyRect;
    cctx.save();
    cctx.beginPath();
    cctx.rect(d.x, d.y, d.w, d.h);
    cctx.clip();

    cctx.globalCompositeOperation = "source-over";
    cctx.clearRect(d.x, d.y, d.w, d.h);
    cctx.drawImage(inverted, 0, 0);
    cctx.globalCompositeOperation = "destination-in";
    cctx.drawImage(sm.regionCanvas, 0, 0);
    if (board.regionStrokeIsErase) {
      cctx.globalCompositeOperation = "source-atop";
      cctx.fillStyle = "rgba(255, 60, 90, 0.30)";
      cctx.fillRect(0, 0, W, H);
    }
    cctx.restore();
  }
  /* else: nothing changed in the composite since the last draw
     (e.g. a zoom that flipped _transformKey without a paint).
     Use the cached content directly. */

  sm._strokeDirtyRect = null;

  regionCtx.save();
  regionCtx.imageSmoothingEnabled = false;
  regionCtx.drawImage(comp, r.x0, r.y0, r.w, r.h);
  regionCtx.restore();
}

/* ============================================================
   Region edge (cached per mask, invalidated on stroke end)
   ============================================================ */

function _computeRegionEdgePoints(mask) {
  if (!mask.regionCanvas) return null;
  if (mask._regionEdgePoints != null) return mask._regionEdgePoints;

  const W = mask.regionCanvas.width;
  const H = mask.regionCanvas.height;
  const rctx = mask.regionCanvas.getContext("2d");
  let regionPx;
  try { regionPx = rctx.getImageData(0, 0, W, H).data; }
  catch (e) { return null; }

  const pts = [];
  for (let y = 0; y < H; y++) {
    const rowBase = y * W * 4;
    for (let x = 0; x < W; x++) {
      const iA = rowBase + x * 4 + 3;
      if (regionPx[iA] < 128) continue;

      const leftA  = x > 0     ? regionPx[iA - 4]     : 0;
      const rightA = x < W - 1 ? regionPx[iA + 4]     : 0;
      const upA    = y > 0     ? regionPx[iA - W * 4] : 0;
      const downA  = y < H - 1 ? regionPx[iA + W * 4] : 0;
      if (leftA >= 128 && rightA >= 128 && upA >= 128 && downA >= 128) continue;

      pts.push(x, y);
    }
  }

  mask._regionEdgePoints = pts;
  return pts;
}

/* ============================================================
   Boundary tracing (even-spacing support)
   ============================================================ */

function _traceBoundaryChains(edgeSet, W) {
  const visited = new Set();
  const chains = [];

  const nbrs8 = [
    [ 1, 0], [ 1, 1], [ 0, 1], [-1, 1],
    [-1, 0], [-1,-1], [ 0,-1], [ 1,-1],
  ];

  const getNeighbors = (key) => {
    const x = key % W, y = (key - x) / W;
    const out = [];
    for (const [dx, dy] of nbrs8) {
      const nx = x + dx, ny = y + dy;
      if (nx < 0 || ny < 0) continue;
      const nk = ny * W + nx;
      if (edgeSet.has(nk)) out.push({ key: nk, dx, dy });
    }
    return out;
  };

  const deg = (key) => getNeighbors(key).length;

  const starts = [];
  const seen = new Set();
  for (const key of edgeSet) {
    if (deg(key) <= 1) { starts.push(key); seen.add(key); }
  }
  for (const key of edgeSet) {
    if (!seen.has(key)) { starts.push(key); seen.add(key); }
  }

  for (const startKey of starts) {
    if (visited.has(startKey)) continue;

    const chain = [];
    let key = startKey;
    let prevDX = 0, prevDY = 0;

    while (key !== undefined && !visited.has(key)) {
      visited.add(key);
      const x = key % W, y = (key - x) / W;
      chain.push(x, y);

      const cands = [];
      for (const n of getNeighbors(key)) {
        if (visited.has(n.key)) continue;
        const dot = n.dx * prevDX + n.dy * prevDY;
        const cross = Math.abs(n.dx * prevDY - n.dy * prevDX);
        cands.push({ ...n, dot, cross });
      }
      if (cands.length === 0) break;

      cands.sort((a, b) => {
        if (a.dot !== b.dot) return b.dot - a.dot;
        return a.cross - b.cross;
      });

      const next = cands[0];
      key = next.key;
      prevDX = next.dx;
      prevDY = next.dy;
    }

    if (chain.length >= 4) {
      const fx = chain[0], fy = chain[1];
      const lx = chain[chain.length - 2], ly = chain[chain.length - 1];
      const dx = fx - lx, dy = fy - ly;
      if (dx * dx + dy * dy <= 2) {
        chain.push(fx, fy);
      }
      chains.push(chain);
    }
  }

  return chains;
}

function _resamplePolyline(chain, spacing) {
  if (chain.length < 4) return [];

  const out = [];
  out.push([chain[0], chain[1]]);

  let toNext = spacing;
  let ax = chain[0], ay = chain[1];

  for (let i = 2; i < chain.length; i += 2) {
    const bx = chain[i], by = chain[i + 1];
    let segLen = Math.hypot(bx - ax, by - ay);

    while (segLen >= toNext) {
      const t = toNext / segLen;
      const nx = ax + (bx - ax) * t;
      const ny = ay + (by - ay) * t;
      out.push([nx, ny]);
      ax = nx; ay = ny;
      segLen -= toNext;
      toNext = spacing;
    }
    toNext -= segLen;
    ax = bx; ay = by;
  }

  return out;
}

/* ============================================================
   Region edge — evenly spaced dots
   ============================================================ */

function _drawRegionEdge(r) {
  const sm = selectedMask();
  if (!sm || !sm.regionCanvas) return;

  if (!sm._regionChains) {
    const edgePts = _computeRegionEdgePoints(sm);
    if (!edgePts) return;
    const W = sm.regionCanvas.width;
    const edgeSet = new Set();
    for (let i = 0; i < edgePts.length; i += 2) {
      edgeSet.add(edgePts[i + 1] * W + edgePts[i]);
    }
    sm._regionChains = edgeSet.size > 0
      ? _traceBoundaryChains(edgeSet, W)
      : [];
  }

  const chains = sm._regionChains;
  if (!chains || chains.length === 0) return;

  const SPACING_SCREEN = 8;
  const spacingImg = SPACING_SCREEN / r.s;

  const dots = [];
  for (const chain of chains) {
    const resampled = _resamplePolyline(chain, spacingImg);
    for (const [dx, dy] of resampled) dots.push(dx, dy);
  }
  if (dots.length === 0) return;

  const halfB = 2, halfD = 2.5, offD = 1;

  regionCtx.save();
  regionCtx.fillStyle = "rgba(10, 10, 10, 0.75)";
  for (let i = 0; i < dots.length; i += 2) {
    const sx = Math.round(r.x0 + dots[i] * r.s);
    const sy = Math.round(r.y0 + dots[i + 1] * r.s);
    regionCtx.fillRect(sx - halfD + offD, sy - halfD + offD,
                       halfD * 2, halfD * 2);
  }
  regionCtx.restore();

  regionCtx.save();
  regionCtx.fillStyle = "rgba(255, 235, 130, 1.0)";
  for (let i = 0; i < dots.length; i += 2) {
    const sx = Math.round(r.x0 + dots[i] * r.s);
    const sy = Math.round(r.y0 + dots[i + 1] * r.s);
    regionCtx.fillRect(sx - halfB, sy - halfB, halfB * 2, halfB * 2);
  }
  regionCtx.restore();
}

/* ============================================================
   Public entry — dispatch on the region's runtime state
   ============================================================ */

export function drawRegionLayer(r, sm) {
  if (board.regionStrokeActive) {
    _drawLiveRegionStroke(r, sm);
  } else {
    _drawRegionEdge(r);
  }
}
"""