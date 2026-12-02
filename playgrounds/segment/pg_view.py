"""The main `drawView()` entry point, sig-dispatched per layer.

THREE LAYERS, THREE SIGNATURES
==============================
`drawView()` computes a content signature for each of the three
stacked canvases and repaints only the layers whose signature
changed:

    image    #c              image, tinted masks
    region   #regionCanvas   live stroke OR edge dots
    overlay  #overlayCanvas  points, drafts, chrome text

`makeChromeText` from pgruntime owns the offscreen chrome cache.
It measures and rasterises only on text change; a blit on a hit.

DEAD `sm.id` FIELD REMOVED
==========================
Earlier revisions included `(sm ? sm.id : "")` in `_overlaySig`.
Mask entries created by `_makeMaskEntry` never set an `id` field, so
that expression always yielded `""` — dead code that forced a
per-frame string concat for nothing.  Removed.

The removal changes the sig string's shape (one extra repaint on the
first frame after deploy), but does not change behaviour: mask swaps
are already caught by `_chromeText`'s inclusion in the sig (which
incorporates the selected index, per-mask region state, and mask
count) and by the per-mask point-count field on the line immediately
above the removed slot.  A mask that changed identity without
changing selection, points, or region would still have moved
`_chromeText`'s label; a mask that changed only its hidden `id` field
does not exist.
"""

VIEW_JS = r"""
import {
  ctx, regionCtx, overlayCtx,
  board, view, fittedImageRect, _layerSigs, _getMasksVersion,
} from "./pg_state.js";
import { selectedMask } from "./pg_masks.js";
import { makeChromeText } from "./pgruntime/js/chrome.js";
import { drawImageLayer } from "./pg_view_image.js";
import { drawRegionLayer } from "./pg_view_region.js";
import { drawPoints } from "./pg_view_points.js";
import {
  drawBrushCursor, drawLassoDraft, drawFreehandDraft,
} from "./pg_view_brush.js";

/* ============================================================
   Signatures
   ============================================================ */

function _viewportKey() { return window.innerWidth + "x" + window.innerHeight; }
function _transformKey() {
  return view.zoom + "," + view.panX + "," + view.panY;
}

function _imageSig() {
  return (board.imageHash || "none")
       + "|" + board.imageWidth + "x" + board.imageHeight
       + "|" + _transformKey()
       + "|" + _viewportKey()
       + "|" + _getMasksVersion()
       + "|" + board.selectedMaskIndices.join(",")
       + "|" + board.hoveredMaskIdx;
}

function _regionSig() {
  const idx = (board.selectedMaskIndices.length === 1)
    ? board.selectedMaskIndices[0] : -1;
  if (idx < 0) return "none";
  const m = board.masks[idx];
  if (!m) return "none";
  return (board.imageHash || "none")
       + "|" + idx
       + "|" + (m.regionCanvas ? "1" : "0")
       + "|" + (m._regionVersion || 0)
       + "|" + (board.regionStrokeActive ? "1" : "0")
       + "|" + (board.regionStrokeIsErase ? "1" : "0")
       + "|" + _transformKey()
       + "|" + _viewportKey()
       + "|" + _getMasksVersion();
}

function _overlaySig() {
  const sm = selectedMask();
  const mouseMatters =
    (board.regionMode && board.regionTool === 'brush' && sm) ||
    board.lassoPoints.length > 0 ||
    board.freehandActive;

  return (board.imageHash || "none")
       + "|" + board.imageWidth + "x" + board.imageHeight
       + "|" + _transformKey()
       + "|" + _viewportKey()
       + "|" + (mouseMatters
                ? (board.mouse.x + "," + board.mouse.y
                   + "," + (board.mouse.inside ? 1 : 0))
                : "")
       + "|" + (board.regionMode ? 1 : 0)
       + "|" + board.regionTool
       + "|" + (board.regionSubtract ? 1 : 0)
       + "|" + board.regionSize
       + "|" + (board.resizeAnchor
                ? (board.resizeAnchor.x + "," + board.resizeAnchor.y)
                : "")
       + "|" + board.lassoPoints.length
       + "|" + (board.freehandActive ? 1 : 0)
       + "|" + board.freehandPoints.length
       + "|" + board.stagingPoints.length
       + "|" + (sm ? sm.points.length : 0)
       + "|" + _chromeText(sm);
}

/* ============================================================
   Chrome text — the one-line status bar at top-left
   ============================================================ */

function _chromeText(sm) {
  const selIdx = (board.selectedMaskIndices.length === 1)
    ? board.selectedMaskIndices[0] : -1;
  let ctxLabel;
  if (selIdx >= 0) {
    ctxLabel = "REFINING MASK " + (selIdx + 1)
             + " via " + board.refineModel.toUpperCase();
    if (sm && sm.regionCanvas) {
      ctxLabel += " \u00b7 REGION (" + board.regionTool
               + (board.regionSubtract ? " \u00b7 subtract" : "") + ")";
    }
    if (board.lassoPoints.length > 0) {
      ctxLabel += " \u00b7 LASSO " + board.lassoPoints.length + " pt";
    }
    if (board.freehandActive) {
      ctxLabel += " \u00b7 FREEHAND " + board.freehandPoints.length + " pt";
    }
  } else if (board.selectedMaskIndices.length > 1) {
    ctxLabel = "MULTIPLE SELECTED";
  } else if (board.masks.length === 0) {
    ctxLabel = "STAGING MODE \u2014 place points then Segment All";
  } else {
    ctxLabel = "NO MASK SELECTED";
  }

  return "IMAGE " + board.imageWidth + "\u00d7" + board.imageHeight
       + "   \u00b7   ZOOM " + view.zoom.toFixed(2) + "\u00d7"
       + "   \u00b7   " + ctxLabel
       + "   \u00b7   STAGING " + board.stagingPoints.length
       + "   \u00b7   MASKS " + board.masks.length;
}

const _drawChromeText = makeChromeText(overlayCtx, () => {
  const sm = selectedMask();
  return _chromeText(sm);
}, { x: 14, y: 14 });

/* ============================================================
   Layer draws
   ============================================================ */

function _drawImageCanvas() {
  const cw = window.innerWidth, ch = window.innerHeight;
  ctx.fillStyle = "#0a0e14";
  ctx.fillRect(0, 0, cw, ch);

  const r = fittedImageRect();
  if (!r || !board.imageEl) {
    ctx.fillStyle = "#5a6774";
    ctx.font = "700 12px 'JetBrains Mono', monospace";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("waiting for @thesegment", cw / 2, ch / 2);
    return;
  }

  drawImageLayer(r);
}

function _drawRegionCanvas() {
  const cw = window.innerWidth, ch = window.innerHeight;
  regionCtx.clearRect(0, 0, cw, ch);

  const r = fittedImageRect();
  if (!r || !board.imageEl) return;

  const sm = selectedMask();
  if (sm && sm.regionCanvas) drawRegionLayer(r, sm);
}

function _drawOverlayCanvas() {
  const cw = window.innerWidth, ch = window.innerHeight;
  overlayCtx.clearRect(0, 0, cw, ch);

  const r = fittedImageRect();
  if (!r || !board.imageEl) return;

  const sm = selectedMask();
  drawPoints(r, sm);
  drawBrushCursor(r);
  drawLassoDraft();
  drawFreehandDraft();
  _drawChromeText();
}

/* ============================================================
   Public entry point — sig-dispatched
   ============================================================ */

export function drawView() {
  const imgSig = _imageSig();
  const regSig = _regionSig();
  const ovlSig = _overlaySig();

  if (imgSig !== _layerSigs.image) {
    _layerSigs.image = imgSig;
    _drawImageCanvas();
  }
  if (board.regionStrokeActive || regSig !== _layerSigs.region) {
    _layerSigs.region = regSig;
    _drawRegionCanvas();
  }
  if (ovlSig !== _layerSigs.overlay) {
    _layerSigs.overlay = ovlSig;
    _drawOverlayCanvas();
  }
}
"""