"""
sc_canvas.py — draw the loaded source's canvas in the right-side area,
and the text-shape overlay of the currently selected slide on top.

Creates #scCanvasArea + #scSourceCanvas via document.createElement and
appends them to <body>.  Listens for:
  · `sc-source-changed` (fired by sc_source.js) — source dropzone
    load/clear/show-toggle.
  · `resize` — refit the canvas after viewport changes.
  · selection changes — selectSlot() / clearSelectedSlot() call
    drawSource() directly.

DRAWING ORDER:
  1. Background (#0e1622)
  2. Source image content (image sources only, and only if
     sourceState.showSource)
  3. Selected slot's overlay — every text field's geometry (x, y, w, h)
     is DILATED/SQUEEZED independently per axis so the slide's document
     rect maps exactly onto the canvas rect (scaleX = canvasW / slotW,
     scaleY = canvasH / slotH).  The transformed boxes are then DRAWN
     AT NATIVE CANVAS RESOLUTION: 1.5px white contour stays crisp, the
     cyan fill is drawn at the box's transformed bounds, and the text
     inside renders at a font size derived from the transformed box
     height (glyphs are NOT distorted — they render properly at canvas
     scale).  Only the geometry calculations are dilated/squeezed.
  4. Dimension pill (top-left) + kind tag (bottom-right) when a source
     is loaded.
  5. Slot pill (bottom-left) — name, dims, shape count — when a slot
     is selected.

BOUNDARY:
  The CSS border on #scSourceCanvas (1px dashed #34445a) is the SINGLE
  boundary, visible at all times.  The JS does NOT draw a duplicate
  stroke — that was the double line.  Casting a slide does not change
  the border.

CANVAS SIZING:
  · If a source is loaded: sized to the source's aspect ratio.
  · If no source but a slot is selected: sized to the slot's aspect
    ratio, filling the available area.
  · If neither: canvas hidden, empty hint shown.
"""

SC_CANVAS_JS = r"""
import { sourceState } from "./sc_source.js";

/* ==========================================================================
   SELECTED SLOT
   ========================================================================== */

let _selectedSlot = null;

export function selectSlot(slot) {
  _selectedSlot = slot || null;
  drawSource();
}

export function clearSelectedSlot() {
  _selectedSlot = null;
  drawSource();
}

export function getSelectedSlot() {
  return _selectedSlot;
}

/* ==========================================================================
   ELEMENT CREATION
   ========================================================================== */

export function installCanvas() {
  if (document.getElementById("scCanvasArea")) return;

  const area = document.createElement("div");
  area.id = "scCanvasArea";

  const empty = document.createElement("div");
  empty.id = "scCanvasEmpty";
  empty.textContent = "drop a source in the panel to see its canvas here";
  area.appendChild(empty);

  const canvas = document.createElement("canvas");
  canvas.id = "scSourceCanvas";
  area.appendChild(canvas);

  document.body.appendChild(area);

  window.addEventListener("sc-source-changed", drawSource);
  window.addEventListener("resize", drawSource);
  drawSource();
}

/* ==========================================================================
   DRAW
   ========================================================================== */

export function drawSource() {
  const canvas = document.getElementById("scSourceCanvas");
  const area   = document.getElementById("scCanvasArea");
  const empty  = document.getElementById("scCanvasEmpty");
  if (!canvas || !area) return;

  const hasSource = sourceState.width > 0 && sourceState.height > 0;
  const hasSlot   = !!_selectedSlot
                 && _selectedSlot.width > 0
                 && _selectedSlot.height > 0;

  if (empty) empty.style.display = (hasSource || hasSlot) ? "none" : "";
  canvas.classList.toggle("has-source", hasSource || hasSlot);
  if (!hasSource && !hasSlot) return;

  const dpr = window.devicePixelRatio || 1;
  const pad = 24;
  const areaW = area.clientWidth  - pad * 2;
  const areaH = area.clientHeight - pad * 2;
  if (areaW <= 0 || areaH <= 0) return;

  /* Reference dimensions for sizing the canvas.  Source wins when
     present; otherwise the selected slot's document. */
  const refW = hasSource ? sourceState.width  : _selectedSlot.width;
  const refH = hasSource ? sourceState.height : _selectedSlot.height;

  const scale = Math.min(areaW / refW, areaH / refH);
  const drawW = Math.max(1, Math.floor(refW * scale));
  const drawH = Math.max(1, Math.floor(refH * scale));

  canvas.width  = drawW * dpr;
  canvas.height = drawH * dpr;
  canvas.style.width  = drawW + "px";
  canvas.style.height = drawH + "px";

  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  /* ---- Background ---- */
  ctx.fillStyle = "#0e1622";
  ctx.fillRect(0, 0, drawW, drawH);

  /* ---- Source image content ---- */
  if (hasSource
      && sourceState.kind === "image"
      && sourceState.img
      && sourceState.showSource) {
    ctx.drawImage(sourceState.img, 0, 0, drawW, drawH);
  }

  /* ---- Selected slot overlay (on top of source) ---- */
  if (hasSlot) {
    _drawSlotOverlay(ctx, _selectedSlot, 0, 0, drawW, drawH);
  }

  /* (No JS source outline — the CSS border on #scSourceCanvas is the
     single boundary, visible at all times.) */

  /* ---- Source dimension pill (top-left) + kind tag (bottom-right) ---- */
  if (hasSource) {
    const label = `${sourceState.width} \u00d7 ${sourceState.height}`;
    ctx.font = "700 12px 'JetBrains Mono', monospace";
    const tw  = ctx.measureText(label).width;
    const padPill = 8;
    const pillH   = 22;
    ctx.fillStyle = "rgba(10, 14, 20, 0.85)";
    ctx.fillRect(padPill, padPill, tw + padPill * 2, pillH);
    ctx.fillStyle = "rgba(0, 229, 255, 0.9)";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(label, padPill + padPill, padPill + pillH / 2);

    const kindLabel = sourceState.kind === "kra" ? ".kra" : "image";
    ctx.font = "600 10px 'JetBrains Mono', monospace";
    const kw = ctx.measureText(kindLabel).width;
    ctx.fillStyle = "rgba(10, 14, 20, 0.85)";
    ctx.fillRect(drawW - kw - padPill * 2 - 8, drawH - pillH - 8,
                 kw + padPill * 2, pillH);
    ctx.fillStyle = "rgba(90, 103, 116, 0.9)";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(kindLabel,
                 drawW - kw - padPill - 8,
                 drawH - pillH / 2 - 8);
  }

  /* ---- Slot pill (bottom-left) when a slot is selected ---- */
  if (hasSlot) {
    const nShapes = (_selectedSlot.shapes || []).length;
    const label = `${_selectedSlot.tag || "?"}  \u00b7  `
                + `${_selectedSlot.width} \u00d7 ${_selectedSlot.height}  \u00b7  `
                + `${nShapes} text`;
    ctx.font = "600 10px 'JetBrains Mono', monospace";
    const lw = ctx.measureText(label).width;
    const padPill = 8;
    const pillH   = 20;
    ctx.fillStyle = "rgba(10, 14, 20, 0.85)";
    ctx.fillRect(padPill, drawH - pillH - 8, lw + padPill * 2, pillH);
    ctx.fillStyle = "rgba(255, 230, 0, 0.9)";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText(label, padPill + padPill, drawH - pillH / 2 - 8);
  }
}

/* ==========================================================================
   SLOT OVERLAY — text-field geometry dilated/squeezed per axis, then
   DRAWN at native canvas resolution.

   For each shape we compute its transformed bounds:

       tx = x + shape.x * scaleX
       ty = y + shape.y * scaleY
       tw = shape.w * scaleX
       th = shape.h * scaleY

   where scaleX = w / slotW and scaleY = h / slotH (independent, so
   the slide "takes the shape of the target canvas" — no aspect
   preservation).

   Then we draw at that rectangle using the CANVAS's native coordinate
   system (no ctx.scale): the white contour is a crisp 1.5px regardless
   of the dilation, the cyan fill covers the transformed bounds, and
   the text inside is rendered at a font size derived from the
   transformed box height — glyphs are NOT stretched, they render at
   proper canvas scale, clipped to the box.

   Net effect: the vector shapes are dilated/squeezed; their rendering
   is clean.
   ========================================================================== */

function _drawSlotOverlay(ctx, slot, x, y, w, h) {
  const W = slot.width  || 0;
  const H = slot.height || 0;
  if (W <= 0 || H <= 0) return;

  /* Non-uniform per-axis scale — slide doc → canvas rect. */
  const scaleX = w / W;
  const scaleY = h / H;

  ctx.save();
  ctx.beginPath();
  ctx.rect(x, y, w, h);
  ctx.clip();

  const shapes = slot.shapes || [];
  for (const shape of shapes) {
    /* ---- Dilate / squeeze the box's geometry ---- */
    const tx = x + (shape.x || 0) * scaleX;
    const ty = y + (shape.y || 0) * scaleY;
    const tw = (shape.w || 1) * scaleX;
    const th = (shape.h || 1) * scaleY;

    /* Off-canvas — skip. */
    if (tx + tw < x || ty + th < y || tx > x + w || ty > y + h) {
      continue;
    }

    /* ---- Draw at native resolution ---- */

    /* Fill — semi-transparent cyan so the source shows through. */
    ctx.fillStyle = "rgba(0, 229, 255, 0.18)";
    ctx.fillRect(tx, ty, tw, th);

    /* White contour — crisp 1.5px regardless of dilation. */
    const half = 0.75;
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = 1.5;
    ctx.strokeRect(
      tx + half,
      ty + half,
      Math.max(tw - 1.5, 0.5),
      Math.max(th - 1.5, 0.5),
    );

    /* Text content — font size derived from the transformed box
       height; glyphs render at proper canvas scale (no stretch). */
    if (th >= 11 && tw >= 22) {
      const text = shape.text || "";
      if (text) {
        const lines = text.split("\n");
        const lineHeight = th / Math.max(lines.length, 1);
        const fontSize = Math.min(lineHeight * 0.7, 14);
        if (fontSize >= 6) {
          ctx.save();
          ctx.beginPath();
          ctx.rect(tx, ty, tw, th);
          ctx.clip();
          ctx.font = `${fontSize}px 'JetBrains Mono', monospace`;
          ctx.fillStyle = "#dce6f2";
          ctx.textAlign = "left";
          ctx.textBaseline = "middle";
          for (let li = 0; li < lines.length; li++) {
            const ly = ty + (li + 0.5) * lineHeight;
            if (ly > ty + th) break;
            ctx.fillText(lines[li], tx + 2, ly);
          }
          ctx.restore();
        }
      }
    }
  }

  ctx.restore();

  if (shapes.length === 0) {
    ctx.fillStyle = "#5a6776";
    ctx.font = "italic 10px 'JetBrains Mono', monospace";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("no text found", x + w / 2, y + h / 2);
  }
}
"""
