"""
tbox_state.py — client-side state sync, save/load actions, boot fetch.

Mirrors text_gen's `tgen_state.js` pattern:

  · `scheduleSync()` — debounced partial sync (250ms).  Each top-level
    state slice (`board`, `view`, `selectedIdx`, `items`,
    `formatBundles`) is JSON-snapshotted and only re-sent when it
    changed since last send.
  · `bootFetchState()` — fetch `/state` on boot, apply via
    `_applyLoadedState`.
  · `installStateActions()` — wire the six buttons.
  · `_applyLoadedState(data)` — apply server state to client state.
    Overlays item positions/z/bundle-assignments onto existing items
    (matched by id); does NOT remove or add items — the daemon is the
    source of truth for shape existence.

STATE IS DOCUMENT-INDEPENDENT
=============================
No validation against the current Krita document.  Format bundles are
the primary saved content and apply globally — the same bundle
definitions work across every document.  Board settings (defaultWidth,
gridGap, showWordBoxes) and view (zoom/pan) are also document-agnostic.

Item overlays are keyed by item ID
(`<documentPath>::<layerName>::<textIndex>`).  They apply only to
items whose ID matches — i.e. same document, layer, and text index.
Loading a state from a different document leaves format bundles intact
while item overlays simply find no matches.

`board.scale` is NOT saved.  It is always computed fresh from
`defaultWidth / documentWidth` by `mergeIncomingShapes` on refresh, so
applying a saved state to a different document never leaves the board
at the wrong scale.

`board.displayedDocumentPath` is NOT saved either.  On boot,
`refreshFromKrita` picks the active document or the one with the most
text shapes; the user can switch via the doc picker.
"""

STATE_JS = r"""
import {
  board, view, _rebaseAllItems, _computeBoardScale,
} from "./tbox_core.js";
import { syncItemList, syncDocPicker } from "./tbox_panel_lists.js";
import { _syncEditor, syncPanelSliders } from "./tbox_panel_fields.js";
import { pgkitNotifyAll } from "./pgkit/remote_client.js";
import { flashStatus } from "./pgkit/panel_core.js";

const SYNC_DEBOUNCE_MS = 250;

let _syncTimer = null;
let _version = "";
let _busy = false;

let _lastSentBoard = null;
let _lastSentView = null;
let _lastSentSelected = null;
let _lastSentItems = null;
let _lastSentBundles = null;

function _resetLastSent() {
  _lastSentBoard = null;
  _lastSentView = null;
  _lastSentSelected = null;
  _lastSentItems = null;
  _lastSentBundles = null;
}

async function _post(url, body) {
  try {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) return { success: false, message: "HTTP " + res.status };
    return await res.json();
  } catch (e) {
    return { success: false, message: e.message || String(e) };
  }
}

/* ==========================================================================
   Snapshot builders
   ========================================================================== */

function _snapshotBoard() {
  return {
    defaultWidth:  board.defaultWidth,
    gridGap:       board.gridGap,
    showWordBoxes: board.showWordBoxes,
    scaleUserSet:  !!board._scaleUserSet,
    autoFitDone:   !!board._autoFitDone,
  };
}

function _snapshotView() {
  return { zoom: view.zoom, panX: view.panX, panY: view.panY };
}

function _snapshotItems() {
  return board.items.map(it => ({
    id:               it.id,
    bx:               it.bx,
    by:               it.by,
    bw:               it.bw,
    bh:               it.bh,
    bz:               it.bz || 0,
    paragraphFormatId: it.paragraphFormatId || "",
    characterRanges:  (it.characterRanges || []).map(r => ({
      start:    r.start,
      end:      r.end,
      formatId: r.formatId,
    })),
  }));
}

function _snapshotBundles() {
  return (board.formatBundles || []).map(b => ({
    id:     b.id,
    name:   b.name,
    mode:   b.mode,
    format: { ...(b.format || {}) },
  }));
}

/* ==========================================================================
   Apply loaded state to client
   ==========================================================================
   No document validation — format bundles are document-independent and
   always apply.  Item overlays apply only where the item ID matches.
   See the module docstring, STATE IS DOCUMENT-INDEPENDENT. */

export async function _applyLoadedState(data) {
  if (!data || typeof data !== "object") {
    console.warn("[state] _applyLoadedState: malformed state");
    return;
  }

  /* 1. board settings */
  if (data.board && typeof data.board === "object") {
    if (typeof data.board.defaultWidth === "number") board.defaultWidth = data.board.defaultWidth;
    if (typeof data.board.gridGap === "number") board.gridGap = data.board.gridGap;
    if (typeof data.board.showWordBoxes === "boolean") board.showWordBoxes = data.board.showWordBoxes;
    if (typeof data.board.scaleUserSet === "boolean") board._scaleUserSet = data.board.scaleUserSet;
    if (typeof data.board.autoFitDone === "boolean") board._autoFitDone = data.board.autoFitDone;
    // Recompute scale from defaultWidth / documentWidth — scale is
    // always derivable, never saved.  Keeps the board consistent when
    // the state was saved from a different-sized document.
    board.scale = _computeBoardScale();
  }

  /* 2. view */
  if (data.view && typeof data.view === "object") {
    if (typeof data.view.zoom === "number") view.zoom = data.view.zoom;
    if (typeof data.view.panX === "number") view.panX = data.view.panX;
    if (typeof data.view.panY === "number") view.panY = data.view.panY;
  }

  /* 3. format bundles */
  if (Array.isArray(data.formatBundles)) {
    board.formatBundles = data.formatBundles.map(b => ({
      id:     b.id,
      name:   b.name,
      mode:   b.mode,
      format: { ...(b.format || {}) },
    }));
  }

  /* 4. selection */
  if (typeof data.selectedIdx === "number") {
    board.selectedIdx = data.selectedIdx;
  }

  /* 5. item overlays */
  _rebaseAllItems();

  if (Array.isArray(data.items)) {
    const savedById = new Map();
    for (const s of data.items) {
      if (s && s.id) savedById.set(s.id, s);
    }
    for (const it of board.items) {
      const s = savedById.get(it.id);
      if (!s) continue;
      if (typeof s.bx === "number") it.bx = s.bx;
      if (typeof s.by === "number") it.by = s.by;
      if (typeof s.bw === "number") it.bw = s.bw;
      if (typeof s.bh === "number") it.bh = s.bh;
      if (typeof s.bz === "number") it.bz = s.bz;
      if (typeof s.paragraphFormatId === "string") {
        it.paragraphFormatId = s.paragraphFormatId;
      }
      if (Array.isArray(s.characterRanges)) {
        it.characterRanges = s.characterRanges.map(r => ({
          start:    r.start,
          end:      r.end,
          formatId: r.formatId,
        }));
      }
    }
  }

  /* 6. bump nextZ */
  let maxZ = 0;
  for (const it of board.items) {
    if ((it.bz || 0) > maxZ) maxZ = it.bz;
  }
  board.nextZ = Math.max(board.nextZ, maxZ + 1);

  /* 7. refresh panel */
  syncPanelSliders();
  syncItemList();
  syncDocPicker();
  _syncEditor();

  /* 8. refresh format bundle UI */
  try {
    const fmtMod = await import("./tbox_formats.js");
    if (fmtMod && fmtMod.refreshBundleUI) fmtMod.refreshBundleUI();
  } catch (e) {
    console.error("[state] format UI refresh failed:", e);
  }

  /* 9. draw */
  try {
    const drawMod = await import("./tbox_dispatch.js");
    if (drawMod && drawMod.draw) drawMod.draw();
  } catch (e) {}

  /* 10. notify remote panel */
  try { pgkitNotifyAll(); } catch (e) {}

  /* 11. reset last-sent (next sync sends full state) */
  if (_syncTimer) { clearTimeout(_syncTimer); _syncTimer = null; }
  _resetLastSent();
}

/* ==========================================================================
   Auto-sync — partial, debounced
   ========================================================================== */

export function scheduleSync() {
  if (_syncTimer) clearTimeout(_syncTimer);
  _syncTimer = setTimeout(_doSync, SYNC_DEBOUNCE_MS);
}

async function _doSync() {
  _syncTimer = null;
  const payload = {};

  const boardStr = JSON.stringify(_snapshotBoard());
  if (boardStr !== _lastSentBoard) {
    payload.board = _snapshotBoard();
    _lastSentBoard = boardStr;
  }

  const viewStr = JSON.stringify(_snapshotView());
  if (viewStr !== _lastSentView) {
    payload.view = _snapshotView();
    _lastSentView = viewStr;
  }

  const selStr = JSON.stringify(board.selectedIdx);
  if (selStr !== _lastSentSelected) {
    payload.selectedIdx = board.selectedIdx;
    _lastSentSelected = selStr;
  }

  const itemsStr = JSON.stringify(_snapshotItems());
  if (itemsStr !== _lastSentItems) {
    payload.items = _snapshotItems();
    _lastSentItems = itemsStr;
  }

  const bundlesStr = JSON.stringify(_snapshotBundles());
  if (bundlesStr !== _lastSentBundles) {
    payload.formatBundles = _snapshotBundles();
    _lastSentBundles = bundlesStr;
  }

  if (Object.keys(payload).length === 0) return;

  const resp = await _post("/state", { op: "set", state: payload });
  if (resp && resp.success && resp.version) {
    _version = resp.version;
  }
}

async function _flushSync() {
  if (_syncTimer) {
    clearTimeout(_syncTimer);
    await _doSync();
  }
}

/* ==========================================================================
   Boot — fetch state from server on startup
   ========================================================================== */

export async function bootFetchState() {
  try {
    const resp = await _post("/state", {});
    if (resp && resp.success) {
      _version = resp.version || "";
      if (resp.state) {
        await _applyLoadedState(resp.state);
      }
    }
  } catch (e) {
    console.error("[boot] fetchState:", e);
  }
}

/* ==========================================================================
   Actions
   ========================================================================== */

async function _refreshStateAction() {
  if (_busy) return;
  _busy = true;
  flashStatus("Refreshing state…", "");
  try {
    const resp = await _post("/state", {});
    if (!resp || !resp.success) {
      flashStatus("Refresh failed", "bad");
      return;
    }
    _version = resp.version || "";
    if (resp.state) {
      await _applyLoadedState(resp.state);
    }
    flashStatus("Refreshed", "ok");
  } finally {
    _busy = false;
  }
}

async function _newStateAction() {
  if (_busy) return;
  if (!confirm(
    "Clear all state?\n\n"
    + "This empties the current working state. The save file on disk "
    + "is not touched — use Save to overwrite it, or Load to recover."
  )) return;
  _busy = true;
  flashStatus("Clearing…", "");
  try {
    const resp = await _post("/new_state", {});
    if (!resp || !resp.success) {
      flashStatus("Clear failed", "bad");
      return;
    }
    _version = resp.version || "";

    board.formatBundles = [];
    board.defaultWidth  = 320;
    board.gridGap       = 24;
    board.showWordBoxes = true;
    board._scaleUserSet = false;
    board._autoFitDone  = false;
    board.selectedIdx   = -1;
    board.displayedDocumentPath = "";
    view.zoom = 1; view.panX = 0; view.panY = 0;

    for (const it of board.items) {
      it.paragraphFormatId = "";
      it.characterRanges = [];
      if (typeof it._baseBx === "number") it.bx = it._baseBx;
      if (typeof it._baseBy === "number") it.by = it._baseBy;
    }

    syncPanelSliders();
    syncItemList();
    syncDocPicker();
    _syncEditor();

    try {
      const fmtMod = await import("./tbox_formats.js");
      if (fmtMod && fmtMod.refreshBundleUI) fmtMod.refreshBundleUI();
    } catch (e) {}

    try {
      const drawMod = await import("./tbox_dispatch.js");
      if (drawMod && drawMod.draw) drawMod.draw();
    } catch (e) {}

    try { pgkitNotifyAll(); } catch (e) {}

    if (_syncTimer) { clearTimeout(_syncTimer); _syncTimer = null; }
    _resetLastSent();

    flashStatus("Cleared", "ok");
  } finally {
    _busy = false;
  }
}

async function _saveStateAction() {
  if (_busy) return;
  _busy = true;
  flashStatus("Saving state…", "");
  try {
    await _flushSync();
    const resp = await _post("/save_state", {});
    if (!resp || !resp.success) {
      flashStatus("Save failed: " + ((resp && resp.message) || "?"), "bad");
      return;
    }
    flashStatus(resp.message || "Saved", "ok");
  } finally {
    _busy = false;
  }
}

async function _loadStateAction() {
  if (_busy) return;
  if (!confirm(
    "Load the saved state?\n\n"
    + "This replaces the current config and overlays with what's in "
    + "the default save file."
  )) return;
  _busy = true;
  flashStatus("Loading state…", "");
  try {
    const resp = await _post("/load_state", {});
    if (!resp || !resp.success) {
      flashStatus("Load failed: " + ((resp && resp.message) || "?"), "bad");
      return;
    }
    _version = resp.version || "";
    if (resp.state) {
      await _applyLoadedState(resp.state);
    }
    flashStatus(resp.message || "Loaded", "ok");
  } finally {
    _busy = false;
  }
}

async function _exportStateAction() {
  if (_busy) return;
  _busy = true;
  try {
    await _flushSync();
    const resp = await _post("/export_state", {});
    if (!resp || !resp.success) {
      flashStatus("Export failed", "bad");
      return;
    }
    const blob = new Blob([resp.json], { type: "application/json" });
    const url  = URL.createObjectURL(blob);
    const a    = document.createElement("a");
    a.href     = url;
    a.download = resp.filename || "glyphforge_state.json";
    a.style.display = "none";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    flashStatus("Downloaded " + (resp.filename || "state.json"), "ok");
  } finally {
    _busy = false;
  }
}

async function _importStateAction() {
  if (_busy) return;
  const fileInput = document.createElement("input");
  fileInput.type = "file";
  fileInput.accept = ".json,application/json";
  fileInput.addEventListener("change", async () => {
    const file = fileInput.files && fileInput.files[0];
    if (!file) return;
    if (!confirm(
      "Load state from:\n\n" + file.name + "\n\n"
      + "This replaces the current state."
    )) return;
    _busy = true;
    flashStatus("Loading " + file.name + "…", "");
    try {
      const text = await file.text();
      const resp = await _post("/load_state_from_content", {
        json: text, filename: file.name,
      });
      if (!resp || !resp.success) {
        flashStatus("Load failed: " + ((resp && resp.message) || "?"), "bad");
        return;
      }
      _version = resp.version || "";
      if (resp.state) {
        await _applyLoadedState(resp.state);
      }
      flashStatus(resp.message || "Loaded", "ok");
    } finally {
      _busy = false;
    }
  });
  fileInput.click();
}

/* ==========================================================================
   Install
   ========================================================================== */

export function installStateActions() {
  const refreshBtn = document.getElementById("gfRefreshStateBtn");
  const newBtn     = document.getElementById("gfNewStateBtn");
  const saveBtn    = document.getElementById("gfSaveStateBtn");
  const loadBtn    = document.getElementById("gfLoadStateBtn");
  const exportBtn  = document.getElementById("gfSaveFileBtn");
  const importBtn  = document.getElementById("gfLoadFileBtn");

  if (refreshBtn) refreshBtn.addEventListener("click", _refreshStateAction);
  if (newBtn)     newBtn.addEventListener("click", _newStateAction);
  if (saveBtn)    saveBtn.addEventListener("click", _saveStateAction);
  if (loadBtn)    loadBtn.addEventListener("click", _loadStateAction);
  if (exportBtn)  exportBtn.addEventListener("click", _exportStateAction);
  if (importBtn)  importBtn.addEventListener("click", _importStateAction);
}

/* ==========================================================================
   Remote-action exports
   ========================================================================== */

export async function saveStateAndFlash()   { return _saveStateAction(); }
export async function loadStateAndFlash()   { return _loadStateAction(); }
export async function newStateAndFlash()    { return _newStateAction(); }
export async function refreshStateAndFlash(){ return _refreshStateAction(); }
export async function exportStateAndFlash() { return _exportStateAction(); }
export async function importStateAndFlash() { return _importStateAction(); }

export async function loadStateFromJsonText(jsonText, filename) {
  if (!jsonText) return;
  const resp = await _post("/load_state_from_content", {
    json: String(jsonText),
    filename: filename || "(remote)",
  });
  if (!resp || !resp.success) return;
  _version = resp.version || "";
  if (resp.state) await _applyLoadedState(resp.state);
}
"""


def module_sources():
    return {"tbox_state.js": STATE_JS}