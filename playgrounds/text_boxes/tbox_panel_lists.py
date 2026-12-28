"""
tbox_panel_lists.py — the item list, the cursor readout, the document
picker, and the canvas-JSON export.

`syncDocPicker()` populates the `<select id="docPicker">` from
`board.availableDocuments` and highlights `board.displayedDocumentPath`.
"""

TEXT_BOXES_PANEL_LISTS_JS = r"""
import {
  board, b2s, view, _rgba, _docLayout, documentAtBoardPoint,
  bringToTop, _contentBounds, _pathBasename,
} from "./tbox_core.js";
import { _syncEditor } from "./tbox_panel_fields.js";
import { pgkitNotifyEntities } from "./pgkit/remote_client.js";
import { flashStatus } from "./pgkit/panel_core.js";

/* ==========================================================================
   ITEM LIST
   ========================================================================== */

export function syncItemList() {
  const list = document.getElementById("itemList");
  const countEl = document.getElementById("itemCount");
  if (!list) return;
  list.innerHTML = "";
  if (countEl) countEl.textContent = String(board.items.length);

  if (board.items.length === 0) {
    const e = document.createElement("div");
    e.className = "empty";
    e.textContent = "no text shapes yet — press Refresh from Krita";
    list.appendChild(e);
    pgkitNotifyEntities();
    return;
  }

  for (let i = 0; i < board.items.length; i++) {
    const it = board.items[i];
    const isSel = (i === board.selectedIdx);

    const row = document.createElement("div");
    row.className = "itemRow" + (isSel ? " selected" : "");

    const sw = document.createElement("span");
    sw.className = "itemSwatch";
    const hue = it.colorRGB || board.palette[0];
    sw.style.background = _rgba(hue, isSel ? 0.95 : 0.55);
    sw.style.border     = "1px solid " + _rgba(hue, isSel ? 1.0 : 0.85);
    row.appendChild(sw);

    const t = document.createElement("span");
    t.className = "itemText";
    t.textContent = (it.text || "(empty)").slice(0, 48);
    t.title = it.text || "";
    row.appendChild(t);

    const m = document.createElement("span");
    m.className = "itemMeta";
    m.textContent = it.layerName || "";
    m.title = it.documentName + " / " + it.layerName;
    row.appendChild(m);

    row.addEventListener("click", () => {
      board.selectedIdx = i;
      bringToTop(i);
      syncItemList();
      _syncEditor();
      import("./tbox_dispatch.js").then(m => m.draw()).catch(() => {});
    });

    row.addEventListener("dblclick", (e) => {
      e.stopPropagation();
      import("./tbox_krita.js").then(m => m.activateItemDocument(it)).catch(() => {});
      flashStatus("activating " + (it.documentName || "document"), "ok");
    });

    list.appendChild(row);
  }

  pgkitNotifyEntities();
}

/* ==========================================================================
   DOCUMENT PICKER
   ========================================================================== */

export function syncDocPicker() {
  const sel = document.getElementById("docPicker");
  if (!sel) return;
  sel.innerHTML = "";

  if (board.availableDocuments.length === 0) {
    const opt = document.createElement("option");
    opt.value = "";
    opt.textContent = "(no documents)";
    sel.appendChild(opt);
    sel.disabled = true;
    return;
  }

  sel.disabled = false;
  for (const d of board.availableDocuments) {
    const opt = document.createElement("option");
    opt.value = d.path;
    opt.textContent = d.name + " \u00b7 " + d.shapeCount
      + " shape" + (d.shapeCount === 1 ? "" : "s");
    if (d.path === board.displayedDocumentPath) opt.selected = true;
    sel.appendChild(opt);
  }
}

/* ==========================================================================
   CURSOR COORDINATE READOUT
   ========================================================================== */

const _CURSOR_COLORS = {
  dim:    "#7b8794",
  dim2:   "#5a6774",
  brt:    "#b8ecff",
  accent: "#00e5ff",
};

let _lastCursorDoc = null;
let _lastCursorPos = null;

export function updateCursorReadout(sx, sy) {
  const docEl = document.getElementById("cursorDoc");
  const posEl = document.getElementById("cursorPos");
  if (!docEl || !posEl) return;

  const bx = (sx - view.panX) / view.zoom;
  const by = (sy - view.panY) / view.zoom;
  const hit = documentAtBoardPoint(bx, by);

  let docText, docColor, posText, posColor;

  if (!hit) {
    docText  = "\u2014";
    docColor = "dim";
    posText  = "\u2014";
    posColor = "dim2";
  } else {
    docText  = hit.slot.name || (hit.slot.docW + "\u00d7" + hit.slot.docH);
    docColor = "brt";

    let px = Math.floor(hit.docX);
    let py = Math.floor(hit.docY);
    if (px < 0) px = 0;
    if (py < 0) py = 0;
    if (px >= hit.docW) px = hit.docW - 1;
    if (py >= hit.docH) py = hit.docH - 1;

    posText  = px + ", " + py;
    posColor = "accent";
  }

  if (docEl.textContent !== docText) docEl.textContent = docText;
  if (posEl.textContent !== posText) posEl.textContent = posText;

  if (_lastCursorDoc !== docColor) {
    docEl.style.color = _CURSOR_COLORS[docColor];
    _lastCursorDoc = docColor;
  }
  if (_lastCursorPos !== posColor) {
    posEl.style.color = _CURSOR_COLORS[posColor];
    _lastCursorPos = posColor;
  }
}

export function clearCursorReadout() {
  const docEl = document.getElementById("cursorDoc");
  const posEl = document.getElementById("cursorPos");
  if (docEl) {
    if (docEl.textContent !== "\u2014") docEl.textContent = "\u2014";
    if (_lastCursorDoc !== "dim") {
      docEl.style.color = _CURSOR_COLORS.dim;
      _lastCursorDoc = "dim";
    }
  }
  if (posEl) {
    if (posEl.textContent !== "\u2014") posEl.textContent = "\u2014";
    if (_lastCursorPos !== "dim2") {
      posEl.style.color = _CURSOR_COLORS.dim2;
      _lastCursorPos = "dim2";
    }
  }
}

/* ==========================================================================
   CANVAS JSON EXPORT
   ==========================================================================
   Full per-word data for comparison against the scripter ink-dump.
   Breaking change vs. the old export: `document.wordBoxes` is now an
   array of `{word, docCorners, docBounds, screenCorners}` objects,
   not a count.
   ========================================================================== */

export function exportCanvasJSON() {
  // doc-pixel -> screen-pixel transform (constant for the whole doc)
  const [docOriginScreenX, docOriginScreenY] = b2s(0, 0);
  const docToScreenScale = board.scale * view.zoom;

  const docToScreen = (dx, dy) => [
    dx * docToScreenScale + docOriginScreenX,
    dy * docToScreenScale + docOriginScreenY,
  ];

  const data = {
    exportedAt: new Date().toISOString(),
    window: {
      innerWidth:       window.innerWidth,
      innerHeight:      window.innerHeight,
      devicePixelRatio: window.devicePixelRatio,
    },
    view: { zoom: view.zoom, panX: view.panX, panY: view.panY },
    board: {
      defaultWidth:  board.defaultWidth,
      boardScale:    board.scale,
      gridGap:       board.gridGap,
      scaleUserSet:  board._scaleUserSet,
      autoFitDone:   board._autoFitDone,
      showWordBoxes: board.showWordBoxes,
    },
    document: board.documentPath
      ? {
          path:   board.documentPath,
          name:   board.documentName || _pathBasename(board.documentPath),
          width:  board.documentWidth,
          height: board.documentHeight,
        }
      : null,
    contentBounds: _contentBounds(),
    canvasTransform: {
      docToScreenScale,
      docOriginOnScreen: { x: docOriginScreenX, y: docOriginScreenY },
    },
    items: [],
  };

  for (const it of board.items) {
    const [scrX, scrY] = b2s(it.bx, it.by);
    const sb = it.shapeBounds;

    const fullText = it.text || '';
    const expectedLines = fullText.split('\n');
    const expectedWordsPerLine = expectedLines.map(
      l => l.split(/\s+/).filter(w => w.length > 0)
    );
    const expectedWords = expectedWordsPerLine.flat();

    const rawWordBoxes = it.wordBoxes || [];
    const detailedWordBoxes = rawWordBoxes.map((wb, idx) => {
      const corners = (wb.corners || []).map(c => ({ x: c[0], y: c[1] }));
      const xs = corners.map(c => c.x);
      const ys = corners.map(c => c.y);
      const docBounds = {
        x: xs.length ? Math.min.apply(null, xs) : 0,
        y: ys.length ? Math.min.apply(null, ys) : 0,
        w: xs.length ? Math.max.apply(null, xs) - Math.min.apply(null, xs) : 0,
        h: ys.length ? Math.max.apply(null, ys) - Math.min.apply(null, ys) : 0,
      };
      const screenCorners = corners.map(c => {
        const [sx, sy] = docToScreen(c.x, c.y);
        return { x: sx, y: sy };
      });
      return {
        index: idx,
        word: wb.word || '',
        docCorners: corners,
        docBounds,
        screenCorners,
      };
    });

    const actualWordLabels = detailedWordBoxes.map(wb => wb.word);

    let unionBounds = null;
    if (rawWordBoxes.length > 0) {
      const allXs = [];
      const allYs = [];
      for (const wb of rawWordBoxes) {
        const cs = wb.corners || [];
        for (const c of cs) {
          allXs.push(c[0]);
          allYs.push(c[1]);
        }
      }
      if (allXs.length) {
        unionBounds = {
          x: Math.min.apply(null, allXs),
          y: Math.min.apply(null, allYs),
          w: Math.max.apply(null, allXs) - Math.min.apply(null, allXs),
          h: Math.max.apply(null, allYs) - Math.min.apply(null, allYs),
        };
      }
    }

    let shapeBoundsScreen = null;
    if (sb) {
      const [sx, sy] = docToScreen(sb.x, sb.y);
      shapeBoundsScreen = {
        x: sx, y: sy,
        w: sb.w * docToScreenScale,
        h: sb.h * docToScreenScale,
      };
    }

    let labelsMatchExpected = false;
    if (actualWordLabels.length === expectedWords.length) {
      labelsMatchExpected = true;
      for (let i = 0; i < expectedWords.length; i++) {
        if (actualWordLabels[i] !== expectedWords[i]) {
          labelsMatchExpected = false;
          break;
        }
      }
    }

    data.items.push({
      id: it.id,
      documentPath: it.documentPath,
      documentName: it.documentName,
      layerName: it.layerName,
      textIndex: it.textIndex,
      text: it.text,

      fontFamily: it.fontFamily,
      fontSize: it.fontSize,
      color: it.color,
      alignment: it.alignment,
      rotationDeg: it.rotationDeg,

      // expected vs actual comparison
      expectedLines,
      expectedWordsPerLine,
      expectedWords,
      expectedWordCount: expectedWords.length,
      actualWordLabels,
      actualWordBoxCount: detailedWordBoxes.length,
      labelsMatchExpected,

      // shape-level geometry in doc space
      document: {
        x: it.x,
        y: it.y,
        shapeBounds: sb,
        documentWidth: it.documentWidth,
        documentHeight: it.documentHeight,
        wordBoxes: detailedWordBoxes,
        unionBounds,
      },

      // shape-level geometry in screen space
      documentScreen: {
        shapeBounds: shapeBoundsScreen,
      },

      // card position in board space
      board: {
        x: it.bx,
        y: it.by,
        w: it.bw,
        h: it.bh,
        screenX: scrX,
        screenY: scrY,
        screenW: it.bw * view.zoom,
        screenH: it.bh * view.zoom,
      },
    });
  }

  const text = JSON.stringify(data, null, 2);
  const url  = "data:application/json;charset=utf-8," + encodeURIComponent(text);
  const a = document.createElement("a");
  a.href = url;
  a.download = "text_boxes.json";
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  flashStatus("exported " + board.items.length + " item(s)", "ok");
}
"""