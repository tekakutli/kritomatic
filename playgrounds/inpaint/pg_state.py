"""Mutable state, canvas handles, view transforms, draw hook, mask
palette.

Delegates universal canvas/view/fit/schedule boilerplate to
`makeStateBase` with both `overlay: true` and `rotation: true`:

  · `overlay: true` creates `overlayCanvas` / `overlayCtx` for the
    context rect, chrome text, and empty-state placeholder.  The two
    layers exist so rotation repaints the image layer only (the
    overlay's sig excludes `view.rotation`).
  · `rotation: true` adds `view.rotation` and rotates
    `imageToScreen` / `screenToImage` around the image centre.
    `screenToImageUnrotated` (always present) skips the rotation for
    the context rect, which is anchored to the un-rotated fit rect.

Inpaint extends the base with:

  · `original*` fields (set by `setImage` on state-load, dead but
    preserved for scene round-trip compatibility)
  · `masks` / `selectedMaskIndices` / `hoveredMaskIdx`
  · `inpaintEnabled` / `inpaintContext` (context rect in image px)
  · `lastSync` / `syncing` / `syncError` (from `pg_sync.js`)
  · `mouse`

`applyCanvasImage` re-implements the base's version to also
invalidate mask pixel caches and bump `_masksVersion` — the base
doesn't know about masks, and the bump is what makes the tinted
overlay rebuild against the new image frame even when selection and
hover are unchanged.  `_applyRotation` is defined locally (5 lines)
rather than in the base: the base already has `clampPan` and
`_scheduleDraw`, and a standalone `_applyRotation` in the base's
return would be dead code for every non-rotation playground.
"""

STATE_JS = r"""
import { makeStateBase } from "./pgruntime/js/state_base.js";

const _base = makeStateBase(document.getElementById("c"), {
  overlay: true,
  rotation: true,
});

export const {
  canvas, ctx, overlayCanvas, overlayCtx,
  view, board,
  resetView, clampPan, zoomAt,
  fittedImageRect, imageToScreen, screenToImage, screenToImageUnrotated,
  _setDraw, _scheduleDraw,
  _setDrawView, _scheduleDrawView,
  _bumpMasksVersion, _getMasksVersion,
  _layerSigs,
  resize,
} = _base;

/* ============================================================
   Inpaint-specific board fields
   ============================================================ */

Object.assign(board, {
  originalImageEl:  null,
  originalWidth:    0,
  originalHeight:   0,
  originalDataUrl:  null,

  mouse: { x: 0, y: 0, inside: false },

  masks:               [],
  selectedMaskIndices: [],
  hoveredMaskIdx:      -1,

  lastSync:  null,
  syncing:   false,
  syncError: null,

  inpaintEnabled: false,
  inpaintContext: {
    x: 0, y: 0, w: 0, h: 0,
    activeHandle: null,
  },
});

/* ============================================================
   Rotation helper — sets the display angle, then re-clamps and
   schedules a repaint.  Only the display angle; never touches the
   context rect, never re-renders the image.
   ============================================================ */

export function _applyRotation(angle) {
  view.rotation = ((Number(angle) || 0) % 360 + 360) % 360;
  clampPan();
  _scheduleDraw();
}

/* `_rotateMask` is a no-op cache-invalidation hook — the base
   already hands us clean state on image change.  Kept as an export
   because `pg_masks.js` calls it on mask load. */

export function _rotateMask(entry, _angle) {
  entry.rotatedCanvas = null;
  entry.rotatedW = entry.w || 0;
  entry.rotatedH = entry.h || 0;
}

/* ============================================================
   Image install — overrides the base so mask caches are
   invalidated and `_masksVersion` bumped on every image swap.

   The context rect resets only when the image dimensions change,
   matching the base's `resetViewerToFit`-on-dims-changed pattern.

   `original*` fields are written here for scene-load compatibility;
   nothing reads them at runtime.
   ============================================================ */

export function applyCanvasImage(hash, dataUrl, width, height) {
  const oldW = board.imageWidth;
  const oldH = board.imageHeight;
  const dimsMatch = (oldW === 0 || oldH === 0
                     || (width === oldW && height === oldH));

  board.imageHash       = hash;
  board.originalDataUrl = dataUrl;
  board.originalWidth   = width;
  board.originalHeight  = height;

  const img = new Image();
  img.onload = () => {
    board.originalImageEl = img;
    board.originalWidth   = img.naturalWidth;
    board.originalHeight  = img.naturalHeight;
    board.imageEl         = img;
    board.imageWidth      = img.naturalWidth;
    board.imageHeight     = img.naturalHeight;
    board.imageDataUrl    = dataUrl;

    for (const m of board.masks) {
      m._pixels = null;
      m._bbox = null;
      m._tinted = null;
      m._tintedKey = null;
    }
    _bumpMasksVersion();

    if (!dimsMatch) {
      board.inpaintContext = {
        x: 0, y: 0, w: 0, h: 0, activeHandle: null,
      };
    }

    _scheduleDraw();
  };
  img.onerror = () => _scheduleDraw();
  img.src = dataUrl;
  _scheduleDraw();
}

/* ============================================================
   setImage — full reset (image + masks + context + view).

   Used by the save/load state flow (`pg_panel_bindings.js`'s
   `_loadStateAction`) and by the removed pick-image button's
   successor path.  Kept verbatim.
   ============================================================ */

function _defaultScratchRect() {
  return { x: 0, y: 0, w: 0, h: 0, activeHandle: null };
}

export function setImage(hash, dataUrl, width, height) {
  board.imageHash       = hash;
  board.originalDataUrl = dataUrl;
  board.originalWidth   = width;
  board.originalHeight  = height;
  board.originalImageEl = null;

  board.imageEl      = null;
  board.imageWidth   = 0;
  board.imageHeight  = 0;
  board.imageDataUrl = null;

  board.masks               = [];
  board.selectedMaskIndices = [];
  board.hoveredMaskIdx      = -1;
  board.inpaintContext      = _defaultScratchRect();
  resetView();

  const img = new Image();
  img.onload = () => {
    board.originalImageEl = img;
    board.originalWidth   = img.naturalWidth;
    board.originalHeight  = img.naturalHeight;
    board.imageEl         = img;
    board.imageWidth      = img.naturalWidth;
    board.imageHeight     = img.naturalHeight;
    board.imageDataUrl    = dataUrl;
    _scheduleDraw();
  };
  img.onerror = () => {
    board.originalImageEl = null;
    _scheduleDraw();
  };
  img.src = dataUrl;
  _scheduleDraw();
}

/* ============================================================
   Mask palette
   ============================================================ */

export const MASK_COLORS = [
  { r: 255, g:  90, b: 105 },
  { r: 120, g: 220, b: 255 },
  { r: 255, g: 200, b:  90 },
  { r: 140, g: 225, b: 160 },
  { r: 180, g: 155, b: 255 },
  { r: 255, g: 165, b: 105 },
  { r: 110, g: 220, b: 210 },
  { r: 220, g: 230, b: 120 },
];

export function maskColor(idx) {
  return MASK_COLORS[((idx % MASK_COLORS.length)
                      + MASK_COLORS.length) % MASK_COLORS.length];
}
"""