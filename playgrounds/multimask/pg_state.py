"""Multimask state — canvas, view, board, areas, draw scheduling.

Universal canvas/view/fit/schedule boilerplate delegated to
`makeStateBase`.  Multimask's board extends the base with:

    · areas[]        — mask entries with per-area metadata
    · globals        — default conditioning parameters
    · selection/hover — areaIds
    · mouse          — cursor position for hover hit-tests
    · nextAreaNum    — name counter for auto-named areas

`applyCanvasImage` preserves `board.areas` (base default) and, on
every load, invalidates each mask's pixel caches so tinted overlays
rebuild against the new frame.  When the new image's dims differ from
the previous, a console warning fires (area masks may no longer
align) — same behaviour as the pre-port inline code.

Two schedulers (from the base):
    `_scheduleDraw`     → full `draw()` (canvas + panel + area list)
    `_scheduleDrawView` → `drawView()` only (canvas repaint)

`hoverArea` in `pg_areas.js` uses `_scheduleDrawView` — hover only
changes `drawImageLayer`'s globalAlpha, not any panel field or card
row.  `selectArea` keeps `_scheduleDraw` — selection is
canvas-visible and flows into pgkit entities.
"""

STATE_JS = r"""
import { makeStateBase } from "./pgruntime/js/state_base.js";

/* ============================================================
   Base — canvas, view, image, schedulers
   ============================================================ */

const _base = makeStateBase(document.getElementById("c"), {
  applyHooks: {
    onDimsChanged: (board, oldW, oldH, newW, newH) => {
      console.warn(
        "[multimask] @thecanvas dims changed from "
        + oldW + "\u00d7" + oldH + " to " + newW + "\u00d7" + newH
        + "; area masks may no longer align"
      );
    },
    onLoad: (board) => {
      for (const a of board.areas) {
        if (a.mask) {
          a.mask._pixels = null;
          a.mask._tinted = null;
          a.mask._tintedKey = null;
        }
      }
    },
  },
});

export const {
  canvas, ctx, view, board,
  resetView, clampPan, zoomAt,
  fittedImageRect, imageToScreen, screenToImage,
  applyCanvasImage,
  _setDraw, _scheduleDraw,
  _setDrawView, _scheduleDrawView,
  resize,
} = _base;

/* ============================================================
   Area colours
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

export function areaColorById(id) {
  let h = 0;
  for (let i = 0; i < id.length; i++) {
    h = ((h << 5) - h + id.charCodeAt(i)) | 0;
  }
  return MASK_COLORS[Math.abs(h) % MASK_COLORS.length];
}

/* ============================================================
   Default globals — conditioning parameters
   ============================================================ */

export function _defaultGlobals() {
  return {
    combine_mode:             "combine",
    use_base_setarea:         false,
    base_area_width:          1024,
    base_area_height:         1024,
    default_strength:         0.9,
    default_set_cond_area:    "default",
    tagger_mode:              "replace",
    tagger_model:             "wd-v1-4-moat-tagger-v2",
    tagger_threshold:         0.35,
    tagger_char_threshold:    0.85,
    bbox:                     true,
    resize:                   true,
    mask_w:                   1024,
    mask_h:                   1024,
    mask_channel:             "red",
  };
}

/* ============================================================
   Multimask-specific board fields
   ============================================================ */

Object.assign(board, {
  mouse: { x: 0, y: 0, inside: false },

  areas: [],
  selectedAreaId: null,
  hoveredAreaId:  null,
  nextAreaNum:    1,

  globals: _defaultGlobals(),
});
"""