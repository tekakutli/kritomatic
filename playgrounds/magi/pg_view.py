"""Main draw entry point and chrome text."""

VIEW_JS = r"""
import { ctx, board, view, fittedImageRect } from "./pg_state.js";
import { makeChromeText } from "./pgruntime/js/chrome.js";
import { drawImageLayer } from "./pg_view_image.js";

const _drawChromeText = makeChromeText(ctx, () => {
  if (board.viewingCharacterIdx >= 0) {
    const idx = board.viewingCharacterIdx;
    const total = board.characterBboxes.length;
    const bbox = board.characterBboxes[idx];
    const label = (bbox && bbox.label)
      ? ("\u00ab" + bbox.label + "\u00bb")
      : "(unlabeled)";
    return "VIEWING CHARACTER " + (idx + 1) + "/" + total
         + "   \u00b7   " + label;
  }
  const total = board.characterBboxes.length;
  const analyzed = board.referenceEmbeddings.filter(r => r !== null).length;
  return "IMAGE " + board.imageWidth + "\u00d7" + board.imageHeight
       + "   \u00b7   ZOOM " + view.zoom.toFixed(2) + "\u00d7"
       + "   \u00b7   CHAR " + total
       + "   \u00b7   EMB " + analyzed + "/" + total;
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
    ctx.fillText(
      "import a reference image, then place the scratch rectangle",
      cw / 2, ch / 2,
    );
    return;
  }

  drawImageLayer(r);
  _drawChromeText();
}
"""