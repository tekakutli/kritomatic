"""The loaded image.

Draws on either the main canvas (`ctx`, `#c`) or the offscreen
background cache, depending on the `targetCtx` argument.  No
rotation transform — rmbg has no rotation.  Drawn against the
fitted image rect `r` from `pg_state.fittedImageRect`.

NO MASK TINTING
===============
The per-mask tinted overlay (inherited from inpaint) is gone —
there is no mask stack.  The image layer is the image and the
1px border, nothing else."""

VIEW_IMAGE_JS = r"""
import { board } from "./pg_state.js";

export function drawImageLayer(targetCtx, r) {
  targetCtx.imageSmoothingEnabled = true;
  targetCtx.imageSmoothingQuality = "high";
  targetCtx.drawImage(board.imageEl, r.x0, r.y0, r.w, r.h);

  targetCtx.strokeStyle = "#1e2836";
  targetCtx.lineWidth = 1;
  targetCtx.strokeRect(r.x0 + 0.5, r.y0 + 0.5, r.w - 1, r.h - 1);
}
"""