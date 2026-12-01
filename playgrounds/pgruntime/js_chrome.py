CHROME_JS = r"""
/* ==========================================================================
   makeChromeText — cached, non-re-measured chrome text.

   Each call to the returned draw function:
     1. computes the current text via textFn()
     2. on text change, measures once, grows and re-rasterises a
        single offscreen canvas, and remembers the blit width
     3. blits the (possibly cached) canvas at (x, y)

   On a stable string, the cost per frame is one string compare +
   one drawImage.

   One offscreen canvas, grown on demand.  The previous
   implementation allocated a fresh `<canvas>` on every text change.
   For playgrounds whose chrome string changes on every mouse-move
   during a draft (segment's includes `lassoPoints.length` /
   `freehandPoints.length`), that was one element allocation per
   frame.  Reusing the canvas removes the allocation and the
   associated GC pressure; the blit path is identical.

   Canvas resize semantics (HTML5 spec): setting `.width` /
   `.height` clears the bitmap AND resets the context state
   (fillStyle, font, transform, …) but keeps the same context
   object.  So after any grow, all context properties must be
   re-set before drawing — this function does exactly that.

   Opts:
     x, y       — blit position (top-left of the text)
     font       — CSS font string; default is the project monospace
     color      — fillStyle; default is the project chrome grey
   ========================================================================== */

export function makeChromeText(targetCtx, textFn, opts = {}) {
  const {
    x = 14,
    y = 14,
    font = "700 10px 'JetBrains Mono', 'Fira Code', monospace",
    color = "#5a6774",
  } = opts;

  /* One reusable offscreen canvas.  Starts at 1 px wide; grows
     in-place on demand.  `cx` is stable across grows (per the
     HTML5 spec, the same context object is returned; only its
     state is reset). */
  const c = document.createElement("canvas");
  c.width  = 1;
  c.height = 20;
  const cx = c.getContext("2d");

  let cacheKey = null;
  let cacheW   = 0;

  return function drawChromeText() {
    const text = textFn();

    if (cacheKey !== text) {
      /* Measure with the target ctx so the font metrics match
         whatever the caller has currently set. */
      targetCtx.save();
      targetCtx.font = font;
      const w = Math.ceil(targetCtx.measureText(text).width) + 4;
      targetCtx.restore();

      /* Grow before re-rasterising.  Setting `.width` clears the
         canvas AND resets the context state; the properties set
         below are the re-initialisation. */
      if (w > c.width) {
        c.width = w + 32;
      }

      cx.clearRect(0, 0, c.width, c.height);
      cx.font          = font;
      cx.fillStyle     = color;
      cx.textAlign     = "left";
      cx.textBaseline  = "top";
      cx.fillText(text, 0, 0);

      cacheKey = text;
      cacheW   = w;
    }

    /* Blit only the used width so a wider-than-needed canvas
       doesn't drag invisible whitespace into the target. */
    targetCtx.drawImage(c, 0, 0, cacheW, 20, x, y, cacheW, 20);
  };
}
"""