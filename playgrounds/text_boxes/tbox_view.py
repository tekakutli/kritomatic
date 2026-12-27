"""
tbox_view.py — draw the board.

Single document: `_drawDocumentBounds` draws one document rectangle
centered at the origin.

WORD LABELS
===========
Each word box in `it.wordBoxes` is drawn with its corresponding word
inside it.  The word is resolved by index from `it.text` split on
whitespace (`/\s+/`, empty tokens dropped) — this matches how Krita's
`dump_all_text_shapes` reports word boxes (one per whitespace-separated
token, in reading order).  If a word box ever carries its own `text`
field, that takes precedence over the split.

Each label is a small dark pill with a thin cyan border and cyan text —
same visual language as the card label below the visor, just smaller
and positioned inside the box.  Font size is chosen from the box height
and shrunk until the word fits; if it still won't fit (box too small
or word too long), the label is skipped and the box outline alone
remains.  The card label below the visor — `layerName · text.slice(0,
40)` — is unchanged.
"""

VIEW_JS = r"""
import {
  b2s, view, ctx, board, _zSortedIndices, _rgba, _rgbaLight,
  _docLayout,
} from "./tbox_core.js";

/* ==========================================================================
   DOCUMENT BOUNDS — one document, centered at origin
   ========================================================================== */

function _drawDocumentBounds() {
  const layout = _docLayout();
  if (layout.length === 0) return;
  const entry = layout[0];

  const [x0, y0] = b2s(entry.bx, entry.by);
  const x1 = x0 + entry.bw * view.zoom;
  const y1 = y0 + entry.bh * view.zoom;

  ctx.save();
  ctx.fillStyle = "rgba(0, 229, 255, 0.025)";
  ctx.fillRect(x0, y0, x1 - x0, y1 - y0);

  ctx.strokeStyle = "rgba(0, 229, 255, 0.35)";
  ctx.lineWidth = 1.2;
  ctx.setLineDash([6, 6]);
  ctx.strokeRect(x0 + 0.5, y0 + 0.5, (x1 - x0) - 1, (y1 - y0) - 1);
  ctx.setLineDash([]);

  if (x1 - x0 > 120) {
    ctx.font = "700 11px 'JetBrains Mono', monospace";
    ctx.textAlign    = "left";
    ctx.textBaseline = "bottom";
    ctx.fillStyle = "rgba(0, 229, 255, 0.55)";
    ctx.fillText(entry.docW + " \u00d7 " + entry.docH, x0 + 2, y0 - 4);
  }
  ctx.restore();
}

/* ==========================================================================
   BACKGROUND GRID
   ========================================================================== */

function _drawBoardGrid() {
  const cw = window.innerWidth;
  const ch = window.innerHeight;

  let step = 64;
  while (step * view.zoom < 16) step *= 2;
  while (step * view.zoom > 160) step /= 2;

  const startBx = Math.floor((-view.panX / view.zoom) / step) * step;
  const startBy = Math.floor((-view.panY / view.zoom) / step) * step;
  const endBx   = (cw - view.panX) / view.zoom + step;
  const endBy   = (ch - view.panY) / view.zoom + step;

  const z  = view.zoom;
  const px = view.panX;
  const py = view.panY;

  ctx.save();
  ctx.fillStyle = "rgba(0, 229, 255, 0.10)";
  ctx.beginPath();
  for (let bx = startBx; bx < endBx; bx += step) {
    const sx = bx * z + px;
    for (let by = startBy; by < endBy; by += step) {
      ctx.rect(sx, by * z + py, 1.1, 1.1);
    }
  }
  ctx.fill();
  ctx.restore();
}

/* ==========================================================================
   CARD
   ========================================================================== */

function _roundRect(x, y, w, h, r) {
  if (w <= 2 * r) r = Math.max(0, w / 2 - 0.01);
  if (h <= 2 * r) r = Math.max(0, h / 2 - 0.01);
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y,     x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x,     y + h, r);
  ctx.arcTo(x,     y + h, x,     y,     r);
  ctx.arcTo(x,     y,     x + w, y,     r);
  ctx.closePath();
}

const _CARD_LABEL_FONT = "700 11px 'JetBrains Mono', 'Fira Code', monospace";
const _WORD_LABEL_FONT = "'JetBrains Mono', 'Fira Code', monospace";

function _cardLabelWidth(it, label) {
  if (it._labelText === label && typeof it._labelWidth === "number") {
    return it._labelWidth;
  }
  const w = ctx.measureText(label).width;
  it._labelText  = label;
  it._labelWidth = w;
  return w;
}

/* ==========================================================================
   WORD BOX + WORD LABEL
   ==========================================================================
   Draws each word box (cyan quad outline) and, when the box is big
   enough, its corresponding word as a small dark pill + cyan text.

   Word resolution:
     · prefer `wb.text` if the daemon ever provides it,
     · otherwise `words[wi]` where `words = it.text.split(/\s+/)`
       (empty tokens dropped).

   Geometry:
     · center: average of the four corners (correct for rotated quads),
     · boxW / boxH: average of opposite-edge lengths (also correct for
       rotated quads — min/max bounding would overestimate them).
   ========================================================================== */

function _drawWordBoxes(it, ox, oy, s) {
  const words = (it.text || "").split(/\s+/).filter(w => w.length > 0);

  ctx.save();
  ctx.strokeStyle = "rgba(0, 229, 255, 0.85)";
  ctx.lineWidth   = 1.4;

  for (let wi = 0; wi < it.wordBoxes.length; wi++) {
    const wb = it.wordBoxes[wi];
    const corners = wb.corners;
    if (!corners || corners.length < 4) continue;

    /* Screen-space corners. */
    const sc = [];
    for (let k = 0; k < 4; k++) {
      sc.push([
        ox + corners[k][0] * s,
        oy + corners[k][1] * s,
      ]);
    }

    /* Box outline. */
    ctx.beginPath();
    ctx.moveTo(sc[0][0], sc[0][1]);
    for (let k = 1; k < 4; k++) {
      ctx.lineTo(sc[k][0], sc[k][1]);
    }
    ctx.closePath();
    ctx.stroke();

    /* Word label. */
    const word = (wb.text != null ? String(wb.text) : (words[wi] || ""));
    if (!word) continue;

    const cx = (sc[0][0] + sc[1][0] + sc[2][0] + sc[3][0]) / 4;
    const cy = (sc[0][1] + sc[1][1] + sc[2][1] + sc[3][1]) / 4;
    const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
    const boxW = (dist(sc[0], sc[1]) + dist(sc[3], sc[2])) / 2;
    const boxH = (dist(sc[0], sc[3]) + dist(sc[1], sc[2])) / 2;

    /* Skip if the box is too small to carry readable text. */
    if (boxW < 14 || boxH < 8) continue;

    /* Pick a font size from box height, then shrink until the word
       fits the box width.  A word too long for even the minimum font
       gets skipped — the outline alone remains. */
    let fontSize = Math.max(7, Math.min(11, boxH * 0.6));

    ctx.save();
    ctx.font = `700 ${fontSize}px ${_WORD_LABEL_FONT}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";

    let textW = ctx.measureText(word).width;
    while (textW > boxW - 4 && fontSize > 6) {
      fontSize -= 0.5;
      ctx.font = `700 ${fontSize}px ${_WORD_LABEL_FONT}`;
      textW = ctx.measureText(word).width;
    }
    if (textW > boxW - 2) {
      ctx.restore();
      continue;
    }

    /* Dark pill + thin cyan border + cyan text — same visual language
       as the card label below, just smaller and inside the box. */
    const padX = 2, padY = 1;
    const bh = fontSize + 2 * padY;
    const bw = textW + 2 * padX;
    const pillX = cx - bw / 2;
    const pillY = cy - bh / 2;

    ctx.fillStyle = "rgba(10, 14, 20, 0.86)";
    ctx.fillRect(pillX, pillY, bw, bh);
    ctx.strokeStyle = "rgba(0, 229, 255, 0.75)";
    ctx.lineWidth = 0.6;
    ctx.strokeRect(pillX + 0.3, pillY + 0.3, bw - 0.6, bh - 0.6);

    ctx.fillStyle = "rgba(0, 229, 255, 0.95)";
    ctx.fillText(word, cx, cy);

    ctx.restore();
  }

  ctx.restore();
}

function _drawItemCard(it, isSelected) {
  const cw = window.innerWidth;
  const ch = window.innerHeight;

  const [csx, csy] = b2s(it.bx, it.by);
  const sw = it.bw * view.zoom;
  const sh = it.bh * view.zoom;

  const CULL_LABEL_MARGIN = 26;
  if (csx + sw < 0 || csy + sh + CULL_LABEL_MARGIN < 0 ||
      csx > cw || csy > ch) {
    return;
  }

  const hue = it.colorRGB || board.palette[0];
  const RADIUS = 3;

  if (isSelected) {
    ctx.save();
    ctx.shadowColor   = "rgba(0, 0, 0, 0.55)";
    ctx.shadowBlur    = 16;
    ctx.shadowOffsetY = 4;
    ctx.fillStyle     = "#0e1622";
    ctx.beginPath();
    _roundRect(csx, csy, sw, sh, RADIUS);
    ctx.fill();
    ctx.restore();
  } else {
    ctx.fillStyle = "rgba(0, 0, 0, 0.35)";
    ctx.beginPath();
    _roundRect(csx + 2, csy + 3, sw, sh, RADIUS);
    ctx.fill();
    ctx.fillStyle = "#0e1622";
    ctx.beginPath();
    _roundRect(csx, csy, sw, sh, RADIUS);
    ctx.fill();
  }

  const borderAlpha = isSelected ? 0.95 : 0.30;
  const borderW     = Math.max(1.0, isSelected ? 2.4 : 1.1);
  ctx.strokeStyle = _rgba(hue, borderAlpha);
  ctx.lineWidth   = borderW;
  ctx.beginPath();
  _roundRect(csx + borderW / 2, csy + borderW / 2,
             sw - borderW, sh - borderW, RADIUS);
  ctx.stroke();

  if (isSelected) {
    ctx.save();
    ctx.shadowColor = _rgba(hue, 0.75);
    ctx.shadowBlur  = 12;
    ctx.strokeStyle = _rgba(hue, 0.90);
    ctx.lineWidth   = 1.2;
    ctx.beginPath();
    _roundRect(csx + borderW + 0.5, csy + borderW + 0.5,
               sw - 2 * borderW - 1, sh - 2 * borderW - 1, RADIUS);
    ctx.stroke();
    ctx.restore();
  }

  if (board.showWordBoxes && it.wordBoxes && it.wordBoxes.length) {
    const sb = it.shapeBounds;
    const s  = board.scale * view.zoom;
    const ox = (it.bx - sb.x * board.scale) * view.zoom + view.panX;
    const oy = (it.by - sb.y * board.scale) * view.zoom + view.panY;
    _drawWordBoxes(it, ox, oy, s);
  }

  if (sw > 40) {
    ctx.font = _CARD_LABEL_FONT;
    ctx.textAlign    = "left";
    ctx.textBaseline = "top";
    const label = (it.layerName || it.documentName || "?") + " \u00b7 " +
                  (it.text || "").slice(0, 40);
    const labelW = _cardLabelWidth(it, label);
    const padX = 6;
    const lh   = 18;
    const lx   = csx;
    const ly   = csy + sh + 6;

    ctx.fillStyle = "rgba(10, 14, 20, 0.86)";
    ctx.fillRect(lx, ly, labelW + 2 * padX, lh);
    ctx.strokeStyle = _rgba(hue, 0.75);
    ctx.lineWidth = 0.8;
    ctx.strokeRect(lx + 0.4, ly + 0.4, labelW + 2 * padX - 0.8, lh - 0.8);
    ctx.fillStyle = _rgba(hue, 0.95);
    ctx.fillText(label, lx + padX, ly + 4);
  }
}

/* ==========================================================================
   VIEW
   ========================================================================== */

export function drawBoardView() {
  const cw = window.innerWidth;
  const ch = window.innerHeight;

  ctx.fillStyle = "#0a0e14";
  ctx.fillRect(0, 0, cw, ch);

  _drawDocumentBounds();
  _drawBoardGrid();

  const order = _zSortedIndices();
  for (const i of order) {
    _drawItemCard(board.items[i], i === board.selectedIdx);
  }

  if (board.items.length === 0) {
    ctx.save();
    ctx.fillStyle = "#5a6774";
    ctx.font = "700 12px 'JetBrains Mono', monospace";
    ctx.textAlign    = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("empty board — press R to pull every text shape from Krita",
                 cw / 2, ch / 2);
    ctx.restore();
  }
}
"""