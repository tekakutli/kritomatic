"""The loaded image.

Draws on the single canvas (`ctx`, `#c`).  No rotation transform
— rmbg has no rotation.  Drawn against the fitted image rect `r`
from `pg_state.fittedImageRect`.

NO MASK TINTING
===============
The per-mask tinted overlay (inherited from inpaint) is gone —
there is no mask stack.  The image layer is the image and the
1px border, nothing else."""

VIEW_IMAGE_JS = r"""
import { ctx, board } from "./pg_state.js";

export function drawImageLayer(r) {
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(board.imageEl, r.x0, r.y0, r.w, r.h);

  ctx.strokeStyle = "#1e2836";
  ctx.lineWidth = 1;
  ctx.strokeRect(r.x0 + 0.5, r.y0 + 0.5, r.w - 1, r.h - 1);
}
"""