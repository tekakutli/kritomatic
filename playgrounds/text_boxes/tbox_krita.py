"""
tbox_krita.py — fetch glue for the /krita endpoints.

SINGLE-DOCUMENT DISPLAY
=======================
`refreshFromKrita` fetches ALL shapes from `/krita/dump_text`, extracts
the set of available documents into `board.availableDocuments`,
resolves `board.displayedDocumentPath` (kept if still valid, else
default = active_document or most-shapes), filters shapes to that doc,
and hands the filtered set to `mergeIncomingShapes`.

REBIND DOC
==========
`rebindDocument()` POSTs to `/rebind_document`.  The server returns
`{success, message, active_document?}`.  `_rebindDocAction` (in
tbox_panel_bindings.py) sets `board.displayedDocumentPath` from
`active_document` if present, then calls `refreshFromKrita()`.
"""

KRITA_JS = r"""
import {
  board, fitAll, mergeIncomingShapes, _pathBasename,
} from "./tbox_core.js";
import { syncItemList, syncDocPicker } from "./tbox_panel_lists.js";
import { _syncEditor } from "./tbox_panel_fields.js";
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

  /* ---- Extract available documents from the full dump ---- */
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

  /* ---- Resolve displayed document ----
     Keep current selection if it's set.  Otherwise pick: active
     (if present in dump) or most-shapes. */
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

  /* Include the displayed doc in the picker even if it has no shapes
     (e.g. after a rebind to an empty document). */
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

  /* ---- Filter to the displayed document ---- */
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