"""
tbox_core.py — canvas, view, item model, formatting signature.

SINGLE DOCUMENT
===============
The canvas shows exactly one document at a time.  The client-side
picker state lives in `board.displayedDocumentPath` and
`board.availableDocuments` — the server returns all shapes, the
client filters to one document.

`mergeIncomingShapes(shapes)` is called with shapes already filtered
to `board.displayedDocumentPath`.  The doc-switch detection uses
`board.displayedDocumentPath` (not `shapes[0].document_path`) so it
works even when the new document has no shapes.
"""

CORE_JS = r"""
import { pgkitNotifyAll } from "./pgkit/remote_client.js";

/* ==========================================================================
   CANVAS
   ========================================================================== */

export const canvas = document.getElementById("c");
export const ctx    = canvas.getContext("2d");
export let dpr      = window.devicePixelRatio || 1;

/* ==========================================================================
   VIEW
   ========================================================================== */

export const view = { zoom: 1, panX: 0, panY: 0 };

export function b2s(bx, by) {
  return [bx * view.zoom + view.panX,
          by * view.zoom + view.panY];
}
export function s2b(sx, sy) {
  return [(sx - view.panX) / view.zoom,
          (sy - view.panY) / view.zoom];
}

/* ==========================================================================
   BOARD STATE
   ========================================================================== */

export const board = {
  documentPath:          "",
  documentName:          "",
  documentWidth:         0,
  documentHeight:        0,

  displayedDocumentPath: "",
  availableDocuments:    [],

  items:        [],
  selectedIdx:  -1,
  scale:        0.25,
  gridGap:      24,
  defaultWidth: 320,
  nextZ:        1,
  showWordBoxes: true,
  _scaleUserSet: false,
  _autoFitDone:  false,
  palette: [
    { r: 255, g: 200, b:  90 },
    { r: 120, g: 220, b: 255 },
    { r: 255, g: 130, b: 210 },
    { r: 140, g: 225, b: 160 },
    { r: 180, g: 155, b: 255 },
    { r: 255, g: 165, b: 105 },
    { r: 110, g: 220, b: 210 },
    { r: 220, g: 230, b: 120 },
  ],
};

export const MIN_SHAPE_PX_W = 12;
export const MIN_SHAPE_PX_H = 8;

/* ==========================================================================
   DOCUMENT LAYOUT — one entry, centered at origin
   ========================================================================== */

export function _computeBoardScale() {
  if (board.documentWidth <= 0) return 0.25;
  return board.defaultWidth / board.documentWidth;
}

export function _pathBasename(path) {
  if (!path) return "(untitled)";
  const norm = String(path).replace(/\\/g, "/");
  const base = norm.substring(norm.lastIndexOf("/") + 1);
  const dot  = base.lastIndexOf(".");
  return dot > 0 ? base.substring(0, dot) : base;
}

export function _docLayout() {
  if (!board.documentPath
      || !board.documentWidth
      || !board.documentHeight) {
    return [];
  }
  const bw = board.documentWidth  * board.scale;
  const bh = board.documentHeight * board.scale;
  return [{
    slot: {
      path: board.documentPath,
      name: board.documentName || _pathBasename(board.documentPath),
      docW: board.documentWidth,
      docH: board.documentHeight,
    },
    path: board.documentPath,
    bx:   -bw / 2,
    by:   -bh / 2,
    bw:    bw,
    bh:    bh,
    docW:  board.documentWidth,
    docH:  board.documentHeight,
  }];
}

/* ==========================================================================
   DOCUMENT HIT-TEST AND COORDINATE MAPPING
   ========================================================================== */

export function documentAtBoardPoint(bx, by) {
  const layout = _docLayout();
  if (layout.length === 0) return null;
  const entry = layout[0];
  if (bx >= entry.bx && bx <= entry.bx + entry.bw &&
      by >= entry.by && by <= entry.by + entry.bh) {
    return {
      slot: entry.slot,
      docX: (bx - entry.bx) / board.scale,
      docY: (by - entry.by) / board.scale,
      docW: entry.docW,
      docH: entry.docH,
    };
  }
  return null;
}

/* ==========================================================================
   COLOR HELPERS
   ========================================================================== */

export function _rgba(h, a) {
  return "rgba(" + h.r + ", " + h.g + ", " + h.b + ", " + a + ")";
}

export function _rgbaLight(h) {
  const r = Math.round(h.r * 0.7 + 255 * 0.3);
  const g = Math.round(h.g * 0.7 + 255 * 0.3);
  const b = Math.round(h.b * 0.7 + 255 * 0.3);
  return "rgb(" + r + ", " + g + ", " + b + ")";
}

/* ==========================================================================
   FORMATTING SIGNATURE
   ========================================================================== */

export function computeFormatSig(item) {
  const s = [
    (item.fontFamily || "").toLowerCase(),
    String(item.fontSize || 0),
    (item.color || "").toLowerCase(),
    (item.alignment || ""),
  ].join("|");
  let h = 5381;
  for (let i = 0; i < s.length; i++) {
    h = ((h << 5) + h + s.charCodeAt(i)) | 0;
  }
  return String(h >>> 0);
}

function _colorFromSig(sig) {
  let h = 0;
  for (let i = 0; i < sig.length; i++) {
    h = ((h << 5) - h + sig.charCodeAt(i)) | 0;
  }
  return board.palette[Math.abs(h) % board.palette.length];
}

/* ==========================================================================
   ITEM IDENTITY
   ========================================================================== */

export function itemId(rec) {
  return (rec.document_path || "") + "::" +
         (rec.layer_name    || "") + "::" +
         String(rec.text_index || 0);
}

/* ==========================================================================
   CARD GEOMETRY
   ========================================================================== */

function _cardSizeFor(shapeBounds) {
  const wpx = Math.max(MIN_SHAPE_PX_W, shapeBounds.w || 1);
  const hpx = Math.max(MIN_SHAPE_PX_H, shapeBounds.h || 1);
  return {
    bw: wpx * board.scale,
    bh: hpx * board.scale,
  };
}

/* ==========================================================================
   ITEM CONSTRUCTION
   ========================================================================== */

function makeItemFromRecord(rec) {
  const sb  = rec.shape_bounds || { x:0, y:0, w:1, h:1 };
  const sig = computeFormatSig(rec);
  const size = _cardSizeFor(sb);
  return {
    id:            itemId(rec),
    documentPath:  rec.document_path || "",
    documentName:  rec.document_name || "",
    layerName:     rec.layer_name    || "",
    textIndex:     rec.text_index    || 0,

    text:          rec.text          || "",
    fontFamily:    rec.font_family   || "sans-serif",
    fontSize:      rec.font_size     || 12,
    color:         rec.color         || "#000000",
    alignment:     rec.alignment     || "left",
    x:             rec.x             || 0,
    y:             rec.y             || 0,
    rotationDeg:   rec.rotation_deg  || 0,

    wordBoxes:     rec.word_boxes    || [],
    shapeBounds:   sb,
    documentWidth:  rec.document_width  || board.documentWidth  || 1,
    documentHeight: rec.document_height || board.documentHeight || 1,

    bx: 0, by: 0,
    bw: size.bw, bh: size.bh,
    bz: board.nextZ++,

    colorRGB:  _colorFromSig(sig),
    formatSig: sig,
  };
}

/* ==========================================================================
   REBASE
   ========================================================================== */

export function _rebaseAllItems() {
  const layout = _docLayout();
  if (layout.length === 0) {
    for (const it of board.items) { it.bx = 0; it.by = 0; }
    return;
  }
  const entry = layout[0];

  for (const it of board.items) {
    it.bx = entry.bx + it.shapeBounds.x * board.scale;
    it.by = entry.by + it.shapeBounds.y * board.scale;
    const size = _cardSizeFor(it.shapeBounds);
    it.bw = size.bw;
    it.bh = size.bh;
  }
}

/* ==========================================================================
   MERGE POLICY
   ==========================================================================
   `shapes` is already filtered to `board.displayedDocumentPath` by the
   caller (refreshFromKrita).  The doc-switch test uses
   `board.displayedDocumentPath` directly so it works even when the new
   document has no shapes. */

export function mergeIncomingShapes(shapes) {
  const incomingDoc = board.displayedDocumentPath || "";
  const sameDoc = incomingDoc && incomingDoc === board.documentPath;

  board.documentWidth  = 0;
  board.documentHeight = 0;
  board.documentName   = _pathBasename(incomingDoc);
  if (shapes.length > 0) {
    board.documentWidth  = shapes[0].document_width  || 0;
    board.documentHeight = shapes[0].document_height || 0;
  }

  if (!sameDoc) {
    board.items = [];
    board.selectedIdx = -1;
    board._autoFitDone = false;
  }
  board.documentPath = incomingDoc;

  const byId = new Map();
  for (const it of board.items) byId.set(it.id, it);

  const next = [];
  for (const rec of shapes) {
    const id  = itemId(rec);
    const old = byId.get(id);
    if (old) {
      old.documentPath   = rec.document_path || old.documentPath;
      old.documentName   = rec.document_name || old.documentName;
      old.text           = rec.text          || "";
      old.fontFamily     = rec.font_family   || old.fontFamily;
      old.fontSize       = rec.font_size     || old.fontSize;
      old.color          = rec.color         || old.color;
      old.alignment      = rec.alignment     || old.alignment;
      old.x              = rec.x             || 0;
      old.y              = rec.y             || 0;
      old.rotationDeg    = rec.rotation_deg  || 0;
      old.wordBoxes      = rec.word_boxes    || [];
      old.shapeBounds    = rec.shape_bounds  || old.shapeBounds;
      old.documentWidth  = rec.document_width  || old.documentWidth;
      old.documentHeight = rec.document_height || old.documentHeight;
      old.formatSig      = computeFormatSig(rec);
      old.colorRGB       = _colorFromSig(old.formatSig);
      next.push(old);
      byId.delete(id);
    } else {
      const dp = rec.document_path || "";
      if (!dp || dp.indexOf("untitled://") === 0) continue;
      next.push(makeItemFromRecord(rec));
    }
  }

  board.items = next;

  let maxZ = 0;
  for (const it of board.items) if (it.bz > maxZ) maxZ = it.bz;
  board.nextZ = Math.max(board.nextZ, maxZ + 1);

  if (!board._scaleUserSet) board.scale = _computeBoardScale();
  _rebaseAllItems();
  pgkitNotifyAll();
}

/* ==========================================================================
   LAYOUT
   ========================================================================== */

export function arrangeGrid(columns) {
  if (board.items.length === 0) return;
  const gap = board.gridGap;
  if (!columns) columns = Math.max(1, Math.ceil(Math.sqrt(board.items.length)));

  let curX = 0, curY = 0, rowH = 0, col = 0;
  for (const it of board.items) {
    if (col >= columns) {
      curX = 0;
      curY += rowH + gap;
      rowH = 0;
      col  = 0;
    }
    it.bx = curX;
    it.by = curY;
    curX += it.bw + gap;
    rowH = Math.max(rowH, it.bh);
    col++;
  }
}

export function groupByFormat() {
  board.items.sort((a, b) => {
    if (a.formatSig !== b.formatSig)
      return a.formatSig < b.formatSig ? -1 : 1;
    if (a.layerName !== b.layerName)
      return a.layerName < b.layerName ? -1 : 1;
    return a.textIndex - b.textIndex;
  });
  arrangeGrid();
}

/* ==========================================================================
   CONTENT BOUNDS
   ========================================================================== */

export function _contentBounds() {
  let minX =  Infinity, minY =  Infinity;
  let maxX = -Infinity, maxY = -Infinity;
  let any = false;

  const layout = _docLayout();
  if (layout.length > 0) {
    const entry = layout[0];
    minX = Math.min(minX, entry.bx);
    minY = Math.min(minY, entry.by);
    maxX = Math.max(maxX, entry.bx + entry.bw);
    maxY = Math.max(maxY, entry.by + entry.bh);
    any = true;
  }

  for (const it of board.items) {
    minX = Math.min(minX, it.bx);
    minY = Math.min(minY, it.by);
    maxX = Math.max(maxX, it.bx + it.bw);
    maxY = Math.max(maxY, it.by + it.bh);
    any = true;
  }

  if (!any) return null;
  return { x: minX, y: minY, w: maxX - minX, h: maxY - minY };
}

/* ==========================================================================
   FIT TO CONTENT
   ========================================================================== */

export function fitAll() {
  const cw = window.innerWidth;
  const ch = window.innerHeight;
  const bounds = _contentBounds();

  if (!bounds) {
    view.zoom = 1;
    view.panX = cw / 2;
    view.panY = ch / 2;
    if (_drawRef) _drawRef();
    return;
  }

  const pad = 60;
  const bw = bounds.w + pad * 2;
  const bh = bounds.h + pad * 2;

  const z = Math.min(cw / bw, ch / bh);
  view.zoom = Math.max(0.05, Math.min(8, z));

  const cx = bounds.x + bounds.w / 2;
  const cy = bounds.y + bounds.h / 2;
  view.panX = cw / 2 - cx * view.zoom;
  view.panY = ch / 2 - cy * view.zoom;

  if (_drawRef) _drawRef();
}

/* ==========================================================================
   RESIZE
   ========================================================================== */

let _drawRef = null;
export function _setDraw(fn) { _drawRef = fn; }

export function resize() {
  dpr = window.devicePixelRatio || 1;
  const cw = window.innerWidth;
  const ch = window.innerHeight;

  canvas.width  = Math.round(cw * dpr);
  canvas.height = Math.round(ch * dpr);
  canvas.style.width  = cw + "px";
  canvas.style.height = ch + "px";
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  if (_drawRef) _drawRef();
}
window.addEventListener("resize", resize);

/* ==========================================================================
   HIT TESTING
   ========================================================================== */

export function _pointInItem(it, bx, by) {
  return bx >= it.bx && bx <= it.bx + it.bw &&
         by >= it.by && by <= it.by + it.bh;
}

export function _zSortedIndices() {
  const idx = [];
  for (let i = 0; i < board.items.length; i++) idx.push(i);
  idx.sort((a, b) => (board.items[a].bz || 0) - (board.items[b].bz || 0));
  return idx;
}

export function itemHitTest(sx, sy) {
  const order = _zSortedIndices();
  const [bx, by] = s2b(sx, sy);
  for (let k = order.length - 1; k >= 0; k--) {
    const i = order[k];
    if (_pointInItem(board.items[i], bx, by)) return i;
  }
  return -1;
}

export function _anyItemHitTest(sx, sy) {
  const bx = (sx - view.panX) / view.zoom;
  const by = (sy - view.panY) / view.zoom;
  for (let i = 0; i < board.items.length; i++) {
    if (_pointInItem(board.items[i], bx, by)) return true;
  }
  return false;
}

export function bringToTop(idx) {
  if (idx < 0 || idx >= board.items.length) return;
  board.items[idx].bz = board.nextZ++;
}

/* ==========================================================================
   SELECTED ITEM
   ========================================================================== */

export function selectedItem() {
  if (board.selectedIdx < 0 ||
      board.selectedIdx >= board.items.length) return null;
  return board.items[board.selectedIdx];
}
"""