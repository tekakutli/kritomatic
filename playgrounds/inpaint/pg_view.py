"""The main `drawView()` entry point, sig-dispatched per layer.

Two layers, two signatures — the split exists so rotation repaints
the image layer only.  Chrome text goes through `makeChromeText`
(cached offscreen blit).

`_getMasksVersion()` is included in the image sig.  See
`pg_state.py`'s MASKS VERSION note.
"""

VIEW_JS = r"""
import {
  ctx, overlayCtx, board, view, fittedImageRect, _layerSigs,
  _getMasksVersion,
} from "./pg_state.js";
import { makeChromeText } from "./pgruntime/js/chrome.js";
import { drawImageLayer } from "./pg_view_image.js";
import { drawInpaintContext } from "./pg_view_inpaint.js";

/* ============================================================
   Signatures
   ============================================================ */

function _viewportKey() {
  return window.innerWidth + "x" + window.innerHeight
       + "@" + (window.devicePixelRatio || 1);
}

function _imageSig() {
  return board.imageHash
       + "|" + board.imageWidth + "x" + board.imageHeight
       + "|" + view.zoom + "|" + view.panX + "|" + view.panY
       + "|" + view.rotation
       + "|" + _viewportKey()
       + "|" + board.hoveredMaskIdx
       + "|" + board.selectedMaskIndices.join(",")
       + "|" + board.masks.length
       + "|" + _getMasksVersion();
}

function _overlaySig() {
  return board.imageHash
       + "|" + board.imageWidth + "x" + board.imageHeight
       + "|" + view.zoom + "|" + view.panX + "|" + view.panY
       // NOTE: view.rotation deliberately absent — that is the win.
       + "|" + _viewportKey()
       + "|" + (board.inpaintEnabled ? "1" : "0")
       + "|" + board.inpaintContext.x
       + "|" + board.inpaintContext.y
       + "|" + board.inpaintContext.w
       + "|" + board.inpaintContext.h
       + "|" + (board.inpaintContext.activeHandle || "")
       + "|" + board.masks.length
       + "|" + board.selectedMaskIndices.length;
}

/* ============================================================
   Chrome text — cached offscreen blit
   ============================================================ */

const _drawChromeText = makeChromeText(overlayCtx, () => {
  const selIdx = (board.selectedMaskIndices.length === 1)
    ? board.selectedMaskIndices[0] : -1;
  let ctxLabel;
  if (selIdx >= 0) {
    ctxLabel = "MASK " + (selIdx + 1) + " SELECTED";
  } else if (board.selectedMaskIndices.length > 1) {
    ctxLabel = "MULTIPLE SELECTED";
  } else if (board.masks.length === 0) {
    ctxLabel = "IMPORT A MASK to begin";
  } else {
    ctxLabel = "NO MASK SELECTED";
  }

  if (board.inpaintEnabled) ctxLabel += " \u00b7 INPAINT";

  return "IMAGE " + board.imageWidth + "\u00d7" + board.imageHeight
       + "   \u00b7   ZOOM " + view.zoom.toFixed(2) + "\u00d7"
       + "   \u00b7   " + ctxLabel
       + "   \u00b7   MASKS " + board.masks.length;
});

/* ============================================================
   Layer draws
   ============================================================ */

function _drawImageLayerCanvas() {
  const cw = window.innerWidth, ch = window.innerHeight;
  ctx.clearRect(0, 0, cw, ch);

  const r = fittedImageRect();
  if (!r || !board.imageEl) return;

  drawImageLayer(r);
}

function _drawOverlayCanvas() {
  const cw = window.innerWidth, ch = window.innerHeight;
  overlayCtx.clearRect(0, 0, cw, ch);

  const r = fittedImageRect();
  if (!r || !board.imageEl) {
    overlayCtx.fillStyle = "#5a6774";
    overlayCtx.font = "700 12px 'JetBrains Mono', monospace";
    overlayCtx.textAlign = "center";
    overlayCtx.textBaseline = "middle";
    overlayCtx.fillText(
      "load a workflow in the docker to pull @thecanvas",
      cw / 2, ch / 2,
    );
    return;
  }

  drawInpaintContext(r);
  _drawChromeText();
}

/* ============================================================
   Public entry point — sig-dispatched
   ============================================================ */

export function drawView() {
  const imgSig = _imageSig();
  const ovlSig = _overlaySig();

  if (imgSig !== _layerSigs.image) {
    _layerSigs.image = imgSig;
    _drawImageLayerCanvas();
  }
  if (ovlSig !== _layerSigs.overlay) {
    _layerSigs.overlay = ovlSig;
    _drawOverlayCanvas();
  }
}
"""