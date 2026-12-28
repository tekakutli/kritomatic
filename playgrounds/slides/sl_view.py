"""
sl_view.py — mini-canvas rendering for one slot.

Each slot (one .kra file) renders as a small canvas whose ASPECT RATIO
matches the document — landscape .kra files get slim cells, portrait
ones get tall cells, square ones stay square.

Inside that canvas:
  · the document bounds (dashed outline)
  · every text shape as a rectangle, CLIPPED to the document
  · the text content (multi-line) clipped to the box, if space allows

CANVAS SIZING
=============
The canvas is sized to fit the document within MAX_SIDE (400 CSS px),
with PAD (12) pixels of breathing room on all sides:

    scale    = min((MAX_SIDE - 2*PAD) / W,  (MAX_SIDE - 2*PAD) / H)
    drawW/H  = W*scale, H*scale
    canvasW/H = drawW + 2*PAD,  drawH + 2*PAD

MIN_CANVAS (60) protects very thin documents — a 10000x100 banner at
the natural aspect ratio would be a 400x28 strip; it gets a 400x60
canvas with the doc centred inside instead.

UNIFORM BOX STYLE
=================
Every text-shape box uses the same fill colour and a white contour —
the shape's own `color` from the SVG (the text ink colour) is ignored
for rendering.  Fixed style:
    fill   rgba(0, 229, 255, 0.18)
    stroke #ffffff, 1.5 px
    text   #dce6f2  (only drawn when the box is big enough for it)

No per-axis minimum box size — that broke aspect ratio of wide-flat
text (a 100:1 doc box became 7.7:1 on screen).  Sub-pixel fills render
as a faint anti-aliased line; the 1.5px stroke guarantees visibility.
"""

SL_VIEW_JS = r"""
const PAD         = 12;
const MAX_SIDE    = 400;
const MIN_CANVAS  = 60;

/* Fixed box style — shape colors are ignored. */
const BOX_FILL       = "rgba(0, 229, 255, 0.18)";
const BOX_STROKE     = "#ffffff";
const BOX_STROKE_W   = 1.5;
const BOX_TEXT_COLOR = "#dce6f2";

/* ==========================================================================
   SLOT RENDERING
   ========================================================================== */

export function renderSlotCanvas(canvasEl, slot) {
    if (!canvasEl || !slot) return;

    const ctx = canvasEl.getContext("2d");
    const dpr = window.devicePixelRatio || 1;

    const W = slot.width  || 0;
    const H = slot.height || 0;

    /* ---- Error case: small fixed canvas with the message ---- */
    if (W <= 0 || H <= 0) {
        const errW = 300, errH = 120;
        canvasEl.width  = errW * dpr;
        canvasEl.height = errH * dpr;
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.fillStyle = "#0a0e14";
        ctx.fillRect(0, 0, errW, errH);
        ctx.fillStyle = "#5a6774";
        ctx.font = "700 11px 'JetBrains Mono', monospace";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        const msg = slot.error || "no dimensions";
        ctx.fillText(String(msg).slice(0, 40), errW / 2, errH / 2);
        return;
    }

    /* ---- Canvas size from document aspect ratio ---- */
    const avail = MAX_SIDE - PAD * 2;
    const scale = Math.min(avail / W, avail / H);

    const drawW = W * scale;
    const drawH = H * scale;

    let canvasW = Math.round(drawW + PAD * 2);
    let canvasH = Math.round(drawH + PAD * 2);
    if (canvasW < MIN_CANVAS) canvasW = MIN_CANVAS;
    if (canvasH < MIN_CANVAS) canvasH = MIN_CANVAS;

    canvasEl.width  = canvasW * dpr;
    canvasEl.height = canvasH * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    ctx.fillStyle = "#0a0e14";
    ctx.fillRect(0, 0, canvasW, canvasH);

    /* Centre the doc inside the canvas (for the MIN_CANVAS case,
       offset grows; otherwise it's just PAD). */
    const offX = (canvasW - drawW) / 2;
    const offY = (canvasH - drawH) / 2;

    /* ---- Document background ---- */
    ctx.fillStyle = "#0e1622";
    ctx.fillRect(offX, offY, drawW, drawH);

    /* ---- Clip subsequent drawing to the document bounds ---- */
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

        /* Fully outside the document — skip. */
        if (sx + sw < offX || sy + sh < offY
            || sx > offX + drawW || sy > offY + drawH) {
            continue;
        }

        /* Fill — same colour on every box. */
        ctx.fillStyle = BOX_FILL;
        ctx.fillRect(sx, sy, sw, sh);

        /* White contour — inset by half the stroke so the whole
           outline sits inside the box's natural rectangle. */
        const half = BOX_STROKE_W / 2;
        ctx.strokeStyle = BOX_STROKE;
        ctx.lineWidth = BOX_STROKE_W;
        ctx.strokeRect(
            sx + half,
            sy + half,
            Math.max(sw - BOX_STROKE_W, 0.5),
            Math.max(sh - BOX_STROKE_W, 0.5),
        );

        /* Text content — only when the box is big enough. */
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

    ctx.restore();  /* end document clip */

    /* ---- Document outline on top ---- */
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
        ctx.fillText("no text found", canvasW / 2, canvasH / 2);
    }
}
"""