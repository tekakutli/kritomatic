"""Main draw entry point.  No rotation, no context rectangle.

Chrome text goes through `makeChromeText` from pgruntime — same
cached offscreen-blit pattern, one factory call instead of a local
25-line cache implementation.
"""

VIEW_JS = r"""
import { ctx, board, view, fittedImageRect } from "./pg_state.js";
import { makeChromeText } from "./pgruntime/js/chrome.js";
import { drawImageLayer } from "./pg_view_image.js";

const _drawChromeText = makeChromeText(ctx, () => {
  const sel = board.selectedAreaId
    ? board.areas.find(a => a.id === board.selectedAreaId)
    : null;

  const selLabel = board.areas.length === 0
    ? "NO AREAS \u2014 import masks from Krita"
    : (sel ? "AREA " + sel.name + " SELECTED" : "NO AREA SELECTED");

  return "IMAGE " + board.imageWidth + "\u00d7" + board.imageHeight
       + "   \u00b7   ZOOM " + view.zoom.toFixed(2) + "\u00d7"
       + "   \u00b7   " + selLabel
       + "   \u00b7   AREAS " + board.areas.length;
});

export function drawView() {
  const cw = window.innerWidth, ch = window.innerHeight;
  ctx.fillStyle = "#0a0e14";
  ctx.fillRect(0, 0, cw, ch);

  const r = fittedImageRect();
  if (!r || !board.imageEl) {
    ctx.fillStyle = "#5a6774";
    ctx.font = "700 12px 'JetBrains Mono', monospace";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("drop an image or import from Krita to begin",
                 cw / 2, ch / 2);
    return;
  }

  drawImageLayer(r);
  _drawChromeText();
}
"""