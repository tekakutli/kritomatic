"""
tbox_krita.py — fetch glue for the /krita endpoints.

PUSH
====
`pushAllToKrita()` flushes every pending text patch (forced — the
debounce is bypassed) and then iterates items that have a drag delta
(`it.bx - _baseBx`, `it.by - _baseBy`), converting the delta to
document pixels and posting a `{translate_dx, translate_dy}` patch to
`/krita/patch_text`.  On success it updates the item's `x, y` (anchor
in document coords), `shapeBounds`, `wordBoxes`, and resets `_baseBx /
_baseBy` so the next drag starts from the new baseline.
"""

KRITA_JS = r"""
import {
  board, fitAll, mergeIncomingShapes, _pathBasename,
} from "./tbox_core.js";
import { syncItemList, syncDocPicker } from "./tbox_panel_lists.js";
import {
  _syncEditor, flushAllPendingTextEdits,
} from "./tbox_panel_fields.js";
import { draw } from "./tbox_dispatch.js";
import { flashStatus } from "./pgkit/panel_core.js";
import { makeKritaClient } from "./pgruntime/js/daemon_client.js";

/* ==========================================================================
   KRITA CLIENT — shared factory, same as rmbg
   ========================================================================== */

export const kritaClient = makeKritaClient({
  krita_status:   "/krita/status",
  active_state:   "/comfy/active_state",
  resource_image: "/krita/resource_image",
  import_image:   "/krita/import",
});

export const checkKritaStatus = kritaClient.checkKritaStatus;

/* ==========================================================================
   ERROR REPORTING
   ========================================================================== */

export function reportError(tag, message) {
  try {
    console.error("[" + tag + "] " + message);
  } catch (_) {}
}

/* ==========================================================================
   REBIND DOC
   ========================================================================== */

export async function rebindDocument() {
  try {
    const res = await fetch("/rebind_document", {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    "{}",
    });
    return await res.json();
  } catch (e) {
    return { success: false, message: e.message };
  }
}

/* ==========================================================================
   REFRESH — picker logic + client-side filtering
   ========================================================================== */

let _refreshInFlight = false;

export async function refreshFromKrita() {
  if (_refreshInFlight) return;
  _refreshInFlight = true;
  console.log("[refresh] → POST /krita/dump_text");

  const statusEl = document.getElementById("status");
  if (statusEl) {
    statusEl.textContent = "pulling every text shape from Krita…";
    statusEl.className   = "";
  }

  let payload;
  try {
    const res = await fetch("/krita/dump_text", {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    "{}",
    });
    payload = await res.json();
  } catch (err) {
    console.error("[refresh] fetch or parse failed:", err);
    if (statusEl) {
      statusEl.textContent = "Request failed: " + err.message;
      statusEl.className   = "bad";
    }
    _refreshInFlight = false;
    return;
  }

  _refreshInFlight = false;

  if (!payload || !payload.success) {
    const msg = (payload && payload.message) ? payload.message : "unknown error";
    console.error("[refresh] daemon reported error:", msg);
    if (statusEl) {
      statusEl.textContent = "Krita: " + msg;
      statusEl.className   = "bad";
    }
    return;
  }

  const allShapes = payload.shapes || [];
  const active    = payload.active_document || null;

  const docMap = new Map();
  for (const s of allShapes) {
    const p = s.document_path;
    if (!p) continue;
    if (!docMap.has(p)) {
      docMap.set(p, {
        path:       p,
        name:       _pathBasename(p),
        shapeCount: 0,
      });
    }
    docMap.get(p).shapeCount++;
  }

  if (!board.displayedDocumentPath) {
    if (active && docMap.has(active)) {
      board.displayedDocumentPath = active;
    } else if (docMap.size > 0) {
      let best = null;
      for (const d of docMap.values()) {
        if (!best || d.shapeCount > best.shapeCount) best = d;
      }
      if (best) board.displayedDocumentPath = best.path;
    }
  }

  if (board.displayedDocumentPath
      && !docMap.has(board.displayedDocumentPath)) {
    docMap.set(board.displayedDocumentPath, {
      path:       board.displayedDocumentPath,
      name:       _pathBasename(board.displayedDocumentPath),
      shapeCount: 0,
    });
  }

  board.availableDocuments = Array.from(docMap.values())
    .sort((a, b) => {
      if (a.path === board.displayedDocumentPath) return -1;
      if (b.path === board.displayedDocumentPath) return 1;
      return b.shapeCount - a.shapeCount;
    });

  const shapes = board.displayedDocumentPath
    ? allShapes.filter(s => s.document_path === board.displayedDocumentPath)
    : [];

  mergeIncomingShapes(shapes);

  if (statusEl) {
    const n = board.items.length;
    const docName = board.documentName || "(no document)";
    statusEl.textContent = n === 0
      ? "loaded 0 shapes from " + docName
      : "loaded " + n + " text shape" + (n === 1 ? "" : "s")
        + " from " + docName;
    statusEl.className = "ok";
  }

  syncItemList();
  syncDocPicker();
  _syncEditor();
  draw();

  if (!board._autoFitDone) {
    board._autoFitDone = true;
    fitAll();
  }
}

/* ==========================================================================
   PUSH — flush pending edits + translate moved cards
   ========================================================================== */

export async function pushAllToKrita() {
  if (board.items.length === 0) {
    return { success: true, message: "nothing to push" };
  }
  if (!board.scale || board.scale <= 0) {
    return { success: false, message: "no document scale" };
  }

  const flushed = await flushAllPendingTextEdits();

  let moved = 0;
  const errors = [];

  for (const it of board.items) {
    const baseBx = (typeof it._baseBx === "number") ? it._baseBx : it.bx;
    const baseBy = (typeof it._baseBy === "number") ? it._baseBy : it.by;
    const dxDoc = (it.bx - baseBx) / board.scale;
    const dyDoc = (it.by - baseBy) / board.scale;

    if (Math.abs(dxDoc) < 0.5 && Math.abs(dyDoc) < 0.5) continue;

    try {
      const res = await fetch("/krita/patch_text", {
        method:  "POST",
        headers: { "Content-Type": "application/json" },
        body:    JSON.stringify({
          document_path: it.documentPath,
          layer_name:    it.layerName,
          text_index:    it.textIndex,
          patch:         { translate_dx: dxDoc, translate_dy: dyDoc },
        }),
      });
      const payload = await res.json();
      if (payload && payload.success) {
        it._baseBx = it.bx;
        it._baseBy = it.by;
        it.x += dxDoc;
        it.y += dyDoc;
        if (it.shapeBounds) {
          it.shapeBounds.x += dxDoc;
          it.shapeBounds.y += dyDoc;
        }
        if (it.wordBoxes) {
          for (const wb of it.wordBoxes) {
            const corners = wb.corners;
            if (!corners) continue;
            for (const c of corners) {
              c[0] += dxDoc;
              c[1] += dyDoc;
            }
          }
        }
        moved++;
      } else {
        errors.push((it.layerName || "?") + ": "
          + ((payload && payload.message) || "patch failed"));
      }
    } catch (e) {
      errors.push((it.layerName || "?") + ": " + e.message);
    }
  }

  if (errors.length > 0) {
    return {
      success: moved > 0,
      message: `pushed ${moved} position(s); ${errors.length} failed: `
        + errors.slice(0, 3).join("; "),
    };
  }
  if (moved === 0 && flushed === 0) {
    return { success: true, message: "nothing to push" };
  }
  if (moved === 0) {
    return { success: true, message: `flushed ${flushed} pending edit(s)` };
  }
  if (flushed === 0) {
    return { success: true, message: `pushed ${moved} position(s)` };
  }
  return { success: true,
           message: `flushed ${flushed} edit(s), pushed ${moved} position(s)` };
}

/* ==========================================================================
   ACTIVATE
   ========================================================================== */

export async function activateItemDocument(it) {
  if (!it || !it.documentPath) return;
  try {
    await fetch("/krita/activate", {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify({ name: it.documentPath }),
    });
  } catch (err) {
    reportError("activate", err.message);
  }
}

/* ==========================================================================
   OPEN (single file)
   ========================================================================== */

export async function openOneFileInKrita(path) {
  if (!path) return false;
  try {
    const res = await fetch("/krita/open", {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify({ path: path, add_view: true }),
    });
    const payload = await res.json();
    if (payload && payload.success) return true;
    const msg = (payload && payload.message) ? payload.message : "unknown";
    reportError("open", msg);
    return false;
  } catch (err) {
    reportError("open", err.message);
    return false;
  }
}
"""