"""Main draw entry point."""

VIEW_JS = r"""
import { ctx, board, view, fittedImageRect } from "./pg_state.js";
import { drawImageLayer } from "./pg_view_image.js";

function _chromeText() {
  return "AREA " + board.areaWidth + "\u00d7" + board.areaHeight
       + "   \u00b7   ZOOM " + view.zoom.toFixed(2) + "\u00d7";
}

/* Chrome label is rasterised into a single persistent offscreen
 * canvas and blitted per frame.  The text string changes on
 * area-dims changes and on every zoom tick during a wheel-zoom, so
 * the old code (which allocated a fresh <canvas> element on every
 * string change) was doing exactly one element allocation per frame
 * while the user was scrubbing the wheel.  This version reuses one
 * canvas and only re-rasterises when the string actually differs
 * from the last one blitted.  The canvas only ever grows; it is
 * sized once at module load and grown on demand if a longer label
 * ever appears. */
const _CHROME_FONT = "700 10px 'JetBrains Mono', monospace";
const _chromeCanvas = document.createElement("canvas");
_chromeCanvas.width  = 512;
_chromeCanvas.height = 20;
const _chromeCtx = _chromeCanvas.getContext("2d");
let _chromeKey = null;
let _chromeW   = 0;

function _drawChrome() {
  const text = _chromeText();

  if (_chromeKey !== text) {
    ctx.save();
    ctx.font = _CHROME_FONT;
    _chromeW = Math.ceil(ctx.measureText(text).width) + 4;
    ctx.restore();

    if (_chromeW > _chromeCanvas.width) {
      // Growing a canvas resets its context state and clears its
      // contents, so all context properties below must be set
      // *after* this point.
      _chromeCanvas.width = _chromeW + 32;
    }

    _chromeCtx.clearRect(0, 0, _chromeCanvas.width, _chromeCanvas.height);
    _chromeCtx.font          = _CHROME_FONT;
    _chromeCtx.fillStyle     = "#5a6774";
    _chromeCtx.textAlign     = "left";
    _chromeCtx.textBaseline  = "top";
    _chromeCtx.fillText(text, 0, 0);

    _chromeKey = text;
  }

  ctx.drawImage(_chromeCanvas, 0, 0, _chromeW, 20, 14, 14, _chromeW, 20);
}

export function drawView() {
  const cw = window.innerWidth, ch = window.innerHeight;
  ctx.fillStyle = "#0a0e14";
  ctx.fillRect(0, 0, cw, ch);

  const r = fittedImageRect();
  if (!r) {
    ctx.fillStyle = "#5a6774";
    ctx.font = "700 12px 'JetBrains Mono', monospace";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(
      "set an area size in the panel, then drag the viewer",
      cw / 2, ch / 2,
    );
    return;
  }

  drawImageLayer(r);
  _drawChrome();
}
"""