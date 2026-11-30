"""The main draw entry point.

Single canvas.  `drawView()` computes a content signature over
every piece of state that affects the visible output, and short-
circuits on a repeat call where nothing changed.  This is what
keeps panel-diff repaints cheap.

BACKGROUND CACHE
================
The composite of *background fill + scaled image + 1px border*
depends only on `(imageHash, zoom, pan, viewport, dpr)` — not on
the context rectangle, the chrome text, or the mouse.  When the
user drags a context handle (the most common interaction) the
view is locked, so that composite is recomputed for *nothing*
every mousemove.  It is now rendered once into an offscreen
canvas and blitted 1:1 on subsequent frames.

A cache miss (pan / zoom / image load) costs one extra blit vs.
the old path; a cache hit (context drag, redraw on return from
background) replaces a scaled `drawImage` with a 1:1 blit, which
is materially cheaper, especially on large images.  Net positive.

The cache key deliberately omits `_forceDrawNonce`: `resize()`
bumps it but also changes `innerWidth/innerHeight` or DPR, both
of which are in the key — so the cache is still correctly
invalidated on every genuine layout change, and a non-resize
draw that just needs to defeat `_lastSig` can blit the (still
valid) cache.

NO MASK STACK
=============
The signature no longer includes `_masksVersion` / `masks.length`
/ `selectedMaskIndices` / `hoveredMaskIdx` — those fields are
gone.  `drawView()`'s content surface is: image hash + dims,
boundary, zoom/pan, viewport size, and the context rectangle.

FORCE-DRAW NONCE
================
`_forceDrawNonce` (from `pg_state.js`) is part of the signature.
`resize()` bumps it after reallocating the canvas backing buffer,
which guarantees the follow-up `drawView()` cannot short-circuit
into a blank canvas — this is the fix for the "canvas clears on
tab focus return" bug.  See `pg_state.js`'s module docstring.

CHROME TEXT
===========
The chrome text (`IMAGE W×H · ZOOM N× · CONTEXT ON/OFF ·
CONTENT W×H`) is cached as an offscreen blit.  On a hit,
`drawImage` costs ~1 μs vs ~50 μs for `fillText` of the same
string."""

VIEW_JS = r"""
import {
  ctx, board, view, fittedImageRect, _forceDrawNonce,
} from "./pg_state.js";
import { drawImageLayer } from "./pg_view_image.js";
import { drawContext } from "./pg_view_context.js";

let _lastSig = null;

function _sig() {
  return _forceDrawNonce
       + "|" + board.imageHash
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
   Chrome text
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

let _chromeCache = { key: null, canvas: null };

function _drawChromeText() {
  const text = _chromeText();

  let entry = _chromeCache;
  if (entry.key !== text) {
    ctx.save();
    ctx.font = "700 10px 'JetBrains Mono', monospace";
    const w = Math.ceil(ctx.measureText(text).width) + 4;
    ctx.restore();

    const c = document.createElement("canvas");
    c.width  = Math.max(1, w);
    c.height = 20;
    const cx = c.getContext("2d");
    cx.font = "700 10px 'JetBrains Mono', monospace";
    cx.fillStyle = "#5a6774";
    cx.textAlign = "left";
    cx.textBaseline = "top";
    cx.fillText(text, 0, 0);

    entry = _chromeCache = { key: text, canvas: c };
  }

  ctx.drawImage(entry.canvas, 14, 14);
}

/* ============================================================
   Background cache — fill + image + border

   Keyed on the state that actually changes those pixels, and
   nothing else.  See module docstring, BACKGROUND CACHE. */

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
  if (sig === _lastSig) return;
  _lastSig = sig;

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

  /* 1:1 physical-pixel blit — `bg` is `cw*dpr × ch*dpr`, and the
     main ctx has `setTransform(dpr, 0, 0, dpr, 0, 0)`, so the
     4-arg drawImage destination `(cw, ch)` maps to that exact
     physical extent.  No resampling on the blit. */
  ctx.drawImage(bg, 0, 0, cw, ch);

  drawContext(r);
  _drawChromeText();
}

/* Force a full repaint on the next `drawView()` call.  Called by
   `pg_dispatch.js`'s Home-key handler, the Reset View button, and
   the visibility / focus redraw hooks — `resetView()` and the
   return-from-background case change no `board` field, so the sig
   would be identical.  The sig is purely a cache; we need to
   defeat it in those cases.

   Note: `resize()` now bumps `_forceDrawNonce`, so resize-driven
   repaints no longer need this escape hatch — but the Home key
   and Reset View button still do.  The background cache does not
   need invalidating here: if the view or image genuinely changed
   the `_bgCacheKey()` will already differ; if it didn't, blitting
   the still-valid cache is exactly correct. */
export function invalidateDrawSig() { _lastSig = null; }
"""