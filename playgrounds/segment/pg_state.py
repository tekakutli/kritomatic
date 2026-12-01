"""Segment state — three canvases (image / region / overlay), view,
board fields, mask palette.

Delegated to `makeStateBase({ overlay: true, region: true })`.  The
base owns the three canvases, view transforms, sig-driven draw
scheduling, and the `_layerSigs` cache; segment adds:

  · board fields for the mask stack, staging points, region tool,
    per-mask prompts, and Krita export options
  · `applyHooks.onLoad` — invalidate each mask's pixel / tint /
    region caches when the image is swapped, and bump the masks
    version so the swap actually repaints
  · the MASK_COLORS palette

WHY THE ONLOAD HOOK BUMPS THE MASKS VERSION
===========================================
`applyCanvasImage` sets `board.imageHash` synchronously and schedules
a draw *before* `img.onload` fires.  That first draw sees the new
`imageHash` (so `_imageSig()` in `pg_view.js` differs from the
previous frame) but `board.imageEl` is still the OLD image — the
new sig gets cached against the old image content.  When `img.onload`
then sets `board.imageEl = newImage`, the sig is unchanged (imageHash
has not moved), so `_drawImageCanvas()` is skipped.  The canvas
keeps showing the old image until something else moves the sig — a
zoom, a pan, a mask select.  That's the "Refresh @thesegment
doesn't display until I zoom" symptom.

`_bumpMasksVersion()` inside the onLoad hook — which fires from
`img.onload`, after `board.imageEl` has been reassigned — makes the
sig differ from the pre-onload value, so the next `_scheduleDraw()`
repaints with the new imageEl.  The explicit `_scheduleDraw()` is
defensive; base normally schedules one itself, and `_scheduleDraw`
is idempotent within a frame.

The per-mask caches (pixel / bbox / tint / region-edge) are nulled
by the same hook because they were computed against the old image
dimensions and need to be rebuilt at the new size on next access.
"""

STATE_JS = r"""
import { makeStateBase } from "./pgruntime/js/state_base.js";

const _base = makeStateBase(document.getElementById("c"), {
  overlay: true,
  region:  true,
  applyHooks: {
    onLoad: (board) => {
      // Image swapped: every mask's pixel / bbox / tint / region-edge
      // cache is now against stale dimensions.  Nulling forces the
      // next draw to rebuild from the (unchanged) mask.img at the new
      // board.imageWidth / imageHeight.
      for (const m of board.masks || []) {
        m._pixels           = null;
        m._bbox             = null;
        m._tinted           = null;
        m._tintedKey        = null;
        m._regionEdgePoints = null;
        m._regionChains     = null;
      }
      // Bump the masks version so _imageSig() in pg_view.js moves
      // past the sig the pre-onload rAF cached against the OLD
      // imageEl.  See the module docstring, WHY THE ONLOAD HOOK
      // BUMPS THE MASKS VERSION.
      _base._bumpMasksVersion();
      // Defensive: base normally schedules a draw after onLoad, but
      // if a future base revision stops doing so the bump alone
      // would not repaint until the next unrelated sig change.
      // `_scheduleDraw` is idempotent within a frame, so calling it
      // here when base also calls it costs nothing.
      _base._scheduleDraw();
    },
  },
});

export const {
  canvas, ctx,
  regionCanvas, regionCtx,
  overlayCanvas, overlayCtx,
  view, board,
  resetView, clampPan, zoomAt,
  fittedImageRect, imageToScreen, screenToImage,
  applyCanvasImage,
  _setDraw, _scheduleDraw, _setDrawView, _scheduleDrawView,
  _bumpMasksVersion, _getMasksVersion,
  _layerSigs, resize,
} = _base;

/* ============================================================
   Segment-specific board fields
   ============================================================ */

Object.assign(board, {
  textPrompt:    "",
  stagingPoints: [],
  refineModel:   'sam2',

  threshold:        0.5,
  refineIterations: 2,
  individualMasks:  true,
  autoRun:          false,

  regionMode:          false,
  regionTool:          'brush',
  regionSubtract:      false,
  regionSize:          30,
  regionStrokeActive:  false,
  regionStrokeIsErase: false,
  freehandActive:      false,
  freehandIsErase:     false,
  freehandPoints:      [],
  resizeAnchor:        null,
  lassoPoints:         [],

  mouse: { x: 0, y: 0, inside: false },

  masks:               [],
  selectedMaskIndices: [],
  hoveredMaskIdx:      -1,

  opLog:    [],
  redoLog:  [],

  running:    false,
  lastTiming: null,

  kritaFeather:        0,
  kritaExpand:         0,
  kritaContract:       0,
  kritaSmooth:         0,
  kritaInvert:         false,
  kritaSelMode:        "replace",
  kritaBlendMode:      "",
  kritaOpacity:        100,
  kritaOpacityEnabled: false,
  kritaGroup:          "",
});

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