"""The main draw entry point.

Single canvas.  `drawView()` computes a content signature over
every piece of state that affects the visible output, and short-
circuits on a repeat call where nothing changed.  The signature is
cached in `_layerSigs.image` (from `makeStateBase`) — the base's
`resize()` sets this to `null`, so a resize-driven redraw cannot
short-circuit into a blank canvas.  This replaces the old
`_forceDrawNonce` hack.

BACKGROUND CACHE
================
The composite of *background fill + scaled image + 1px border*
depends only on `(imageHash, zoom, pan, viewport, dpr)` — not on
the context rectangle, the chrome text, or the mouse.  When the
user drags a context handle (the most common interaction) the view
is locked, so that composite is recomputed for *nothing* every
mousemove.  It is now rendered once into an offscreen canvas and
blitted 1:1 on subsequent frames.

The cache key deliberately omits nothing view-independent; any
genuine layout change (window resize, DPR change) changes
`innerWidth`/`innerHeight`/`devicePixelRatio`, all of which are in
the key.

NO MASK STACK
=============
Signature covers image hash + dims, boundary, zoom/pan, viewport,
and the context rectangle.  No mask fields.

CHROME TEXT
===========
Delegated to `makeChromeText` from pgruntime — the same factory
inpaint uses.  On a text-string change it re-measures once and
re-rasterises a single reused offscreen canvas; on a stable
string, `drawImage` costs ~1 μs."""

VIEW_JS = r"""
import {
  ctx, board, view, fittedImageRect, _layerSigs,
} from "./pg_state.js";
import { makeChromeText } from "./pgruntime/js/chrome.js";
import { drawImageLayer } from "./pg_view_image.js";
import { drawContext } from "./pg_view_context.js";

/* ============================================================
   Signature — everything visible, cached in _layerSigs.image
   ============================================================ */

function _sig() {
  return board.imageHash
       + "|" + board.imageWidth + "x" + board.imageHeight
       + "|" + board.fullImageWidth + "x" + board.fullImageHeight
       + "|" + board.boundary.x + "," + board.boundary.y
       + "|" + view.zoom + "|" + view.panX + "|" + view.panY
       + "|" + window.innerWidth + "x" + window.innerHeight
       + "|" + (window.devicePixelRatio || 1)
       + "|" + (board.contextEnabled ? "1" : "0")
       + "|" + board.context.x + "," + board.context.y
       + "|" + board.context.w + "," + board.context.h
       + "|" + (board.context.activeHandle || "");
}

/* ============================================================
   Chrome text — via shared factory
   ============================================================ */

function _chromeText() {
  const ctxLabel = board.contextEnabled ? "CONTEXT ON" : "CONTEXT OFF";

  const contentDim =
    board.fullImageWidth && board.fullImageHeight
      ? "   \u00b7   CONTENT " + board.imageWidth + "\u00d7" + board.imageHeight
        + " \u00f7 " + board.fullImageWidth + "\u00d7" + board.fullImageHeight
      : "";

  return "IMAGE " + board.imageWidth + "\u00d7" + board.imageHeight
       + "   \u00b7   ZOOM " + view.zoom.toFixed(2) + "\u00d7"
       + "   \u00b7   " + ctxLabel
       + contentDim;
}

const _drawChromeText = makeChromeText(ctx, () => _chromeText());

/* ============================================================
   Background cache — fill + image + border
   ============================================================ */

let _bgCanvas = null;
let _bgKey = null;

function _bgCacheKey() {
  return board.imageHash
       + "|" + view.zoom + "|" + view.panX + "|" + view.panY
       + "|" + window.innerWidth + "x" + window.innerHeight
       + "|" + (window.devicePixelRatio || 1);
}

function _renderBackground(r) {
  const cw = window.innerWidth, ch = window.innerHeight;
  const dpr = window.devicePixelRatio || 1;
  const W = Math.round(cw * dpr);
  const H = Math.round(ch * dpr);

  if (!_bgCanvas) _bgCanvas = document.createElement("canvas");
  if (_bgCanvas.width !== W || _bgCanvas.height !== H) {
    _bgCanvas.width  = W;
    _bgCanvas.height = H;
  }

  const cctx = _bgCanvas.getContext("2d");
  cctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  cctx.fillStyle = "#0a0e14";
  cctx.fillRect(0, 0, cw, ch);

  drawImageLayer(cctx, r);

  _bgKey = _bgCacheKey();
  return _bgCanvas;
}

/* ============================================================
   Public entry point
   ============================================================ */

export function drawView() {
  const sig = _sig();
  if (sig === _layerSigs.image) return;
  _layerSigs.image = sig;

  const cw = window.innerWidth, ch = window.innerHeight;
  const r = fittedImageRect();

  if (!r || !board.imageEl) {
    ctx.fillStyle = "#0a0e14";
    ctx.fillRect(0, 0, cw, ch);
    ctx.fillStyle = "#5a6774";
    ctx.font = "700 12px 'JetBrains Mono', monospace";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(
      "load a workflow in the docker to pull @thecanvas",
      cw / 2, ch / 2,
    );
    return;
  }

  const key = _bgCacheKey();
  const bg = (key === _bgKey && _bgCanvas)
    ? _bgCanvas
    : _renderBackground(r);

  ctx.drawImage(bg, 0, 0, cw, ch);

  drawContext(r);
  _drawChromeText();
}

/* Defeat the sig cache on the next drawView call.  Used by the
   Home-key handler and the Reset View button.  `resize()` now
   clears `_layerSigs.image` automatically, so visibility / focus
   redraws don't need this — but Home / Reset View do, because
   they change no `board` field that appears in the sig. */
export function invalidateDrawSig() { _layerSigs.image = null; }
"""