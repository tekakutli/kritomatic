"""
sl_view.py — mini-canvas rendering for one slot.

Each slot (one .kra file) renders as a small canvas showing:
  · the document bounds (dashed outline)
  · every text shape as a rectangle, CLIPPED to the document
  · the text content (multi-line) clipped to the box, if space allows

UNIFORM BOX STYLE
=================
Every text-shape box uses the same fill colour and a white contour —
the shape's own `color` from the SVG (which is the text's ink colour)
is ignored for rendering.  This gives the mini-canvas a consistent
"these are text areas" look instead of a rainbow of boxes whose
colours were chosen for legibility against the original artwork.

    fill   rgba(0, 229, 255, 0.18)   — faint cyan, same on every box
    stroke #ffffff, 1.5 px           — white contour, same on every box
    text   #dce6f2                   — light ink, drawn only when the
                                       box is big enough for it

CLIPPING
========
Shapes whose (x, y, w, h) extend past the document boundary are clipped
to it — the visual "crop".  Without this, a text at x=-50 or extending
past W visibly leaks outside the dashed document outline.

MINIMUM VISIBLE SIZE
====================
No per-axis stretching — that broke the aspect ratio of wide-flat text.
The 1.5px stroke of `strokeRect` provides visibility even when the fill
is sub-pixel.
"""

SL_VIEW_JS = r"""
const CANVAS_SIZE = 400;
const PAD = 16;

/* ==========================================================================
   UNIFORM BOX STYLE
   ==========================================================================
   Fixed values — the shape's own colour is ignored. */

const BOX_FILL        = "rgba(0, 229, 255, 0.18)";
const BOX_STROKE      = "#ffffff";
const BOX_STROKE_W    = 1.5;
const BOX_TEXT_COLOR  = "#dce6f2";

/* ==========================================================================
   SLOT RENDERING
   ========================================================================== */

export function renderSlotCanvas(canvasEl, slot) {
    if (!canvasEl || !slot) return;

    const ctx = canvasEl.getContext("2d");
    const dpr = window.devicePixelRatio || 1;

    canvasEl.width  = CANVAS_SIZE * dpr;
    canvasEl.height = CANVAS_SIZE * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    ctx.fillStyle = "#0a0e14";
    ctx.fillRect(0, 0, CANVAS_SIZE, CANVAS_SIZE);

    const W = slot.width  || 0;
    const H = slot.height || 0;

    if (W <= 0 || H <= 0) {
        ctx.fillStyle = "#5a6774";
        ctx.font = "700 11px 'JetBrains Mono', monospace";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        const msg = slot.error || "no dimensions";
        ctx.fillText(String(msg).slice(0, 40),
                     CANVAS_SIZE / 2, CANVAS_SIZE / 2);
        return;
    }

    const availW = CANVAS_SIZE - PAD * 2;
    const availH = CANVAS_SIZE - PAD * 2;
    const scale  = Math.min(availW / W, availH / H);

    const drawW  = W * scale;
    const drawH  = H * scale;
    const offX   = (CANVAS_SIZE - drawW) / 2;
    const offY   = (CANVAS_SIZE - drawH) / 2;

    // Document background.
    ctx.fillStyle = "#0e1622";
    ctx.fillRect(offX, offY, drawW, drawH);

    // Clip subsequent drawing to the document rectangle — overlays
    // extending past the boundary are cropped to it.
    ctx.save();
    ctx.beginPath();
    ctx.rect(offX, offY, drawW, drawH);
    ctx.clip();

    const shapes = slot.shapes || [];
    for (const shape of shapes) {
        const sx = offX + (shape.x || 0) * scale;
        const sy = offY + (shape.y || 0) * scale;
        const sw = (shape.w || 1) * scale;
        const sh = (shape.h || 1) * scale;

        // Fully outside the document — skip.
        if (sx + sw < offX || sy + sh < offY
            || sx > offX + drawW || sy > offY + drawH) {
            continue;
        }

        // Fill — same colour on every box.
        ctx.fillStyle = BOX_FILL;
        ctx.fillRect(sx, sy, sw, sh);

        // White contour — same on every box.  The stroke is inset by
        // half the line width so the entire outline sits inside the
        // box's natural rectangle (avoids the outline spilling past
        // the document clip when the shape is flush against the edge).
        const half = BOX_STROKE_W / 2;
        ctx.strokeStyle = BOX_STROKE;
        ctx.lineWidth = BOX_STROKE_W;
        ctx.strokeRect(
            sx + half,
            sy + half,
            Math.max(sw - BOX_STROKE_W, 0.5),
            Math.max(sh - BOX_STROKE_W, 0.5),
        );

        // Text content — only when the box is big enough to be
        // legible.
        if (sh >= 11 && sw >= 22) {
            const text = shape.text || "";
            if (text) {
                const lines = text.split("\n");
                const lineHeight = sh / Math.max(lines.length, 1);
                const fontSize = Math.min(lineHeight * 0.7, 10);

                if (fontSize >= 6) {
                    ctx.save();
                    ctx.beginPath();
                    ctx.rect(sx, sy, sw, sh);
                    ctx.clip();
                    ctx.font = `${fontSize}px 'JetBrains Mono', monospace`;
                    ctx.fillStyle = BOX_TEXT_COLOR;
                    ctx.textAlign = "left";
                    ctx.textBaseline = "middle";

                    for (let li = 0; li < lines.length; li++) {
                        const ly = sy + (li + 0.5) * lineHeight;
                        if (ly > sy + sh) break;
                        ctx.fillText(lines[li], sx + 2, ly);
                    }
                    ctx.restore();
                }
            }
        }
    }

    ctx.restore();  // end document-bounds clip

    // Document outline drawn ON TOP of shapes — the dashed border
    // remains visible even when shapes are flush against the edge.
    ctx.strokeStyle = "rgba(0, 229, 255, 0.45)";
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 4]);
    ctx.strokeRect(offX + 0.5, offY + 0.5, drawW - 1, drawH - 1);
    ctx.setLineDash([]);

    if (shapes.length === 0) {
        ctx.fillStyle = "#5a6776";
        ctx.font = "italic 10px 'JetBrains Mono', monospace";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText("no text found",
                     CANVAS_SIZE / 2, CANVAS_SIZE / 2);
    }
}
"""