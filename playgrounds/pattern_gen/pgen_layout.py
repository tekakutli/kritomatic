"""
pgen_layout.py — uniform pipeline for every mode.

Every mode walks the same six-step pipeline:

    1. Global scale:  img = img × (1 + cfg.scale/100)
    2. Height normalization (pair, interleaved): all images → smallest
       post-step-1 height, aspect-preserving
    3. Canonical tile dims from post-step-2 content:
         tileW = max(widths); tileH = max(heights)
       Canvas size locked here — invariant under per-image scale and
       rotation.
    4. Per-image scale:  img = img × (1 + cfg.perImageScale[i]/100)
    5. Rotate each by (cfg.globalRotation + cfg.rotations[i]) to bbox
    6. Tile with gap-based spacing + continuous per-row offset

Variations mode special-cases step 5: generates N variations from
perScaled[0], each rotated by (base + i × 360/N).

Canvas dims (finalW, finalH) come from tile dims + gap + repeat.
Content may overflow the tile (per-image scale or rotation bigger
than canonical) — that's the "no crop" behavior.

`getExportBaseTileDims()` returns {baseW, baseH} for the current mode
at scale=0 — i.e. the canonical tile dims BEFORE any global scaling.
Used by the Canvas Fit feature in pgen_panel.js.

IMAGE-OP MEMOIZATION
====================
The image-preparation steps (`_capImage`, `_scaleSource`,
`_resizeToHeight`, `_rotateToBBox`) each allocate a canvas and
drawImage into it.  They're called on every layout recompute — and
`invalidateLayout()` fires on every cfg edit, including edits like
`repeatX` / `offset` / `vGap` that only affect the tiler, not the
image prep.

`_memo(key, subkey, compute)` caches the result per (source object,
param-key).  Keyed on a WeakMap so the cache is released when the
source image changes (no image → no bucket → canvases GC'd).  Per-
bucket cap of 4 entries bounds memory during parameter scrubbing
(rotation 0..360 → only the last 4 angles kept).

Result: scrubbing `repeatX` / `repeatY` / `offset` / gaps re-tiles
without re-processing any image.  Scrubbing `scale` / `rotation` /
per-image values only recomputes the affected image(s).

The memo is transparent to the pipeline — the call sites are
unchanged; the wrappers just add a cache layer.  New image ops
should be wrapped the same way.
"""

LAYOUT_JS = r"""
import { state, view } from "./pgen_core.js";

const PREVIEW_MAX_DIM = 1024;

let _previewCache = null;
let _exportCache  = null;

export function invalidateLayout() {
  _previewCache = null;
  _exportCache  = null;
}

/* ==========================================================================
   MEMO — WeakMap<source, Map<subkey, value>>, bounded per-bucket
   ========================================================================== */

const _memoCache = new WeakMap();
const _MEMO_MAX_PER_KEY = 4;

function _memo(key, subkey, compute) {
  if (!key || typeof key !== "object") return compute();
  let bucket = _memoCache.get(key);
  if (!bucket) {
    bucket = new Map();
    _memoCache.set(key, bucket);
  }
  if (bucket.has(subkey)) return bucket.get(subkey);
  const result = compute();
  bucket.set(subkey, result);
  if (bucket.size > _MEMO_MAX_PER_KEY) {
    const oldestKey = bucket.keys().next().value;
    bucket.delete(oldestKey);
  }
  return result;
}

/* ==========================================================================
   SOURCE CAP
   ========================================================================== */

function _capImage(img, maxDim) {
  if (!maxDim) return img;
  return _memo(img, "cap:" + maxDim, () => {
    const m = Math.max(img.width, img.height);
    if (m <= maxDim) return img;
    const scale = maxDim / m;
    const c = document.createElement("canvas");
    c.width  = Math.max(1, Math.round(img.width  * scale));
    c.height = Math.max(1, Math.round(img.height * scale));
    c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
    return c;
  });
}

/* ==========================================================================
   SCALE — factor = 1 + pct/100
   ========================================================================== */

function _scaleSource(img, pct) {
  const factor = 1 + (pct || 0) / 100;
  if (Math.abs(factor - 1) < 1e-9) return img;
  return _memo(img, "scale:" + pct, () => {
    const sw = Math.max(1, Math.round((img.width  || img.naturalWidth  || 1) * factor));
    const sh = Math.max(1, Math.round((img.height || img.naturalHeight || 1) * factor));
    const c = document.createElement("canvas");
    c.width  = sw;
    c.height = sh;
    c.getContext("2d").drawImage(img, 0, 0, sw, sh);
    return c;
  });
}

function _resizeToHeight(src, targetH) {
  const srcH = src.height || src.naturalHeight || 0;
  if (srcH === targetH) return src;
  return _memo(src, "resize:" + targetH, () => {
    const srcW = src.width || src.naturalWidth || 1;
    const scale = targetH / srcH;
    const nw = Math.max(1, Math.round(srcW * scale));
    const c = document.createElement("canvas");
    c.width  = nw;
    c.height = targetH;
    c.getContext("2d").drawImage(src, 0, 0, nw, targetH);
    return c;
  });
}

function _rotateToBBox(src, angleDeg) {
  if (!angleDeg || Math.abs(angleDeg % 360) < 0.01) {
    return _memo(src, "rot:0", () => {
      const out = document.createElement("canvas");
      out.width  = src.width  || src.naturalWidth  || 1;
      out.height = src.height || src.naturalHeight || 1;
      out.getContext("2d").drawImage(src, 0, 0, out.width, out.height);
      return out;
    });
  }
  return _memo(src, "rot:" + angleDeg, () => {
    const sw = src.width  || src.naturalWidth  || 1;
    const sh = src.height || src.naturalHeight || 1;
    const rad = angleDeg * Math.PI / 180;
    const c = Math.abs(Math.cos(rad));
    const s = Math.abs(Math.sin(rad));
    const bbW = Math.max(1, Math.ceil(sw * c + sh * s));
    const bbH = Math.max(1, Math.ceil(sw * s + sh * c));
    const out = document.createElement("canvas");
    out.width  = bbW;
    out.height = bbH;
    const octx = out.getContext("2d");
    octx.translate(bbW / 2, bbH / 2);
    octx.rotate(rad);
    octx.drawImage(src, -sw / 2, -sh / 2);
    return out;
  });
}

/* ==========================================================================
   TILERS — share the same spacing / offset logic
   ========================================================================== */

function _computeFinalDims(tileW, tileH, cfg) {
  const vStep = tileH * (1 + cfg.verticalGap   / 100);
  const hStep = tileW * (1 + cfg.horizontalGap / 100);
  const finalW = Math.max(tileW, Math.round(hStep * (cfg.repeatX - 1) + tileW));
  const finalH = Math.max(tileH, Math.round(vStep * (cfg.repeatY - 1) + tileH));
  return { vStep, hStep, finalW, finalH };
}

function _placeLoop(cfg, tileW, tileH, picker, finalW, finalH, vStep, hStep, placements) {
  const safeStep = Math.max(1, Math.abs(hStep));
  for (let row = 0; row < cfg.repeatY; row++) {
    const rowOffset = row * cfg.offset;
    const yBase = row * vStep;
    const extra = Math.abs(cfg.offset) > 0.01
      ? Math.ceil(Math.abs(rowOffset) / safeStep) + 2
      : 1;
    const minCol = cfg.offset >= 0 ? -1         : -extra;
    const maxCol = cfg.offset >= 0 ? cfg.repeatX + extra : cfg.repeatX + 1;

    for (let col = minCol; col <= maxCol; col++) {
      const p = picker(col, row);
      const cx = Math.floor((tileW - p.width)  / 2);
      const cy = Math.floor((tileH - p.height) / 2);
      const x = col * hStep - rowOffset + cx;
      const y = yBase + cy;
      if (x + p.width > 0 && x < finalW && y + p.height > 0 && y < finalH) {
        placements.push({ img: p, x, y });
      }
    }
  }
}

function _tileSingle(prepared, tileW, tileH, cfg) {
  const { vStep, hStep, finalW, finalH } = _computeFinalDims(tileW, tileH, cfg);
  const placements = [];
  _placeLoop(cfg, tileW, tileH, () => prepared,
             finalW, finalH, vStep, hStep, placements);
  return { width: finalW, height: finalH, placements, tileW, tileH };
}

function _tilePair(p1, p2, tileW, tileH, cfg) {
  const { vStep, hStep, finalW, finalH } = _computeFinalDims(tileW, tileH, cfg);
  const placements = [];
  _placeLoop(cfg, tileW, tileH,
    (col, row) => (((col + row) % 2 + 2) % 2 === 0) ? p1 : p2,
    finalW, finalH, vStep, hStep, placements);
  return { width: finalW, height: finalH, placements, tileW, tileH };
}

function _seededRng(seed) {
  if (seed === null || seed === undefined) return Math.random;
  let s = (seed | 0) || 1;
  return () => {
    s = (s * 1664525 + 1013904223) | 0;
    return (s >>> 0) / 4294967296;
  };
}

function _tileVariations(variations, tileW, tileH, cfg) {
  const { vStep, hStep, finalW, finalH } = _computeFinalDims(tileW, tileH, cfg);
  const placements = [];
  const rng = _seededRng(cfg.seed);
  let vIdx = 0;
  _placeLoop(cfg, tileW, tileH,
    () => {
      if (cfg.imageMode === "random") {
        const r = Math.floor(rng() * variations.length);
        return variations[Math.min(r, variations.length - 1)];
      }
      return variations[(vIdx++) % variations.length];
    },
    finalW, finalH, vStep, hStep, placements);
  return { width: finalW, height: finalH, placements, tileW, tileH };
}

function _tileInterleaved(p1, p2, p3, tileW, tileH, cfg) {
  const { vStep, hStep, finalW, finalH } = _computeFinalDims(tileW, tileH, cfg);
  const placements = [];
  _placeLoop(cfg, tileW, tileH,
    (col, row) => {
      const rowType = row % 2;
      if (rowType === 0) return (col % 2 === 0) ? p1 : p2;
      return                     (col % 2 === 0) ? p3 : p1;
    },
    finalW, finalH, vStep, hStep, placements);
  return { width: finalW, height: finalH, placements, tileW, tileH };
}

/* ==========================================================================
   COMPUTE
   ========================================================================== */

function _neededSlots(mode) {
  if (mode === "single" || mode === "variations") return [0];
  if (mode === "pair")        return [0, 1];
  if (mode === "interleaved") return [0, 1, 2];
  return [];
}

function _computeLayout(maxDim) {
  const cfg  = state.cfg;
  const mode = state.mode;
  const imgs = state.images.map(img => img ? _capImage(img, maxDim) : null);

  const needed = _neededSlots(mode);
  for (const s of needed) if (!imgs[s]) return null;

  // 1. Global scale
  const scaled = imgs.map((img, i) => img ? _scaleSource(img, cfg.scale || 0) : null);

  // 2. Height normalization (pair, interleaved)
  let normalized = scaled;
  if (mode === "pair" || mode === "interleaved") {
    const present = needed.map(s => scaled[s]);
    const minH = Math.min(...present.map(x => x.height));
    normalized = scaled.map((x, i) => {
      if (!x) return null;
      if (!needed.includes(i)) return null;
      return _resizeToHeight(x, minH);
    });
  }

  // 3. Canonical tile dims — invariant to per-image scale and rotation
  const presentForTile = needed.map(s => normalized[s]);
  const tileW = Math.max(...presentForTile.map(x => x.width));
  const tileH = Math.max(...presentForTile.map(x => x.height));

  // 4. Per-image scale (secondary, on top of global scale)
  const perScaled = normalized.map((x, i) => {
    if (!x) return null;
    const pct = (cfg.perImageScale && cfg.perImageScale[i]) || 0;
    return _scaleSource(x, pct);
  });

  // 5. Rotate
  const gr = cfg.globalRotation || 0;
  const rotated = perScaled.map((x, i) => {
    if (!x) return null;
    return _rotateToBBox(x, gr + ((cfg.rotations && cfg.rotations[i]) || 0));
  });

  // 6. Tile per mode
  if (mode === "single")      return _tileSingle(rotated[0], tileW, tileH, cfg);
  if (mode === "pair")        return _tilePair(rotated[0], rotated[1], tileW, tileH, cfg);
  if (mode === "interleaved") return _tileInterleaved(rotated[0], rotated[1], rotated[2], tileW, tileH, cfg);
  if (mode === "variations") {
    const source = perScaled[0];
    const N = Math.max(1, (cfg.numVariations | 0));
    const baseRot = gr + ((cfg.rotations && cfg.rotations[0]) || 0);
    const variations = [];
    for (let i = 0; i < N; i++) {
      const angle = ((baseRot + i * 360 / N) % 360 + 360) % 360;
      variations.push(_rotateToBBox(source, angle));
    }
    return _tileVariations(variations, tileW, tileH, cfg);
  }
  return null;
}

/* ==========================================================================
   PUBLIC
   ========================================================================== */

export function getPreviewLayout() {
  if (!_previewCache) _previewCache = _computeLayout(PREVIEW_MAX_DIM);
  return _previewCache;
}

export function getExportLayout() {
  if (!_exportCache) _exportCache = _computeLayout(null);
  return _exportCache;
}

export function getExportBaseTileDims() {
  const mode   = state.mode;
  const imgs   = state.images;
  const needed = _neededSlots(mode);
  for (const s of needed) if (!imgs[s]) return null;

  let prepared = imgs.map(img => img || null);
  if (mode === "pair" || mode === "interleaved") {
    const present = needed.map(s => imgs[s]);
    const minH = Math.min(...present.map(x => x.naturalHeight || x.height));
    prepared = imgs.map((img, i) => {
      if (!img) return null;
      if (!needed.includes(i)) return null;
      return _resizeToHeight(img, minH);
    });
  }

  const present = needed.map(s => prepared[s]);
  return {
    baseW: Math.max(...present.map(x => x.width  || x.naturalWidth)),
    baseH: Math.max(...present.map(x => x.height || x.naturalHeight)),
  };
}

export function fitPatternToViewport() {
  const layout = getPreviewLayout();
  if (!layout) return;
  const cw = window.innerWidth;
  const ch = window.innerHeight;
  const pad = 48;
  const zx = (cw - pad * 2) / layout.width;
  const zy = (ch - pad * 2) / layout.height;
  view.zoom = Math.max(0.05, Math.min(zx, zy, 6));
  view.panX = (cw - layout.width  * view.zoom) / 2;
  view.panY = (ch - layout.height * view.zoom) / 2;
}

export function isMissingMode() {
  return getPreviewLayout() === null;
}
"""