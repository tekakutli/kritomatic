"""
pgen_state.py — client-side state sync + save/load actions.

The client auto-syncs to the server on a 250ms debounce after any
config or image change.  On boot, `bootFetchState()` pulls the
server's state (which the server may have loaded from disk at
startup) into the client.

PARTIAL SYNC
============
`_doSync` sends only the top-level keys that differ from the last
acked sync — `{mode}`, `{cfg}`, `{images}`, `{imageNames}`, or any
combination.  The server's `/state` handler merges incoming keys into
its existing state (`_merge`), so a partial payload updates only what
changed.

Why this matters: `images` are base64 PNG data URLs.  For a 1920×1080
source that's ~2 MB per image, ~6 MB for all three.  The previous
`_doSync` sent all of them on **every** cfg change — every `scale`
nudge, every `rotation` drag, every gap tweak re-transferred all the
images.  Now a cfg-only change sends a few hundred bytes.

Comparison strategy per key:

    mode        direct ===
    cfg         JSON.stringify (small dict)
    images      element-wise ===, each element either null or a base64
                string; identical dataUrl → identical string → fast ===
    imageNames  element-wise ===

`_lastSent*` holds the last successfully sent values.  Reset on
load / new / boot so the next change pushes full state (once).

IMAGE REUSE ON LOAD
===================
`_applyLoadedState` was decoding every base64 dataUrl into a fresh
`Image` object on every load — 3× (base64 decode + PNG decode) per
refresh.  Now if `state.imageDataUrls[i] === dataUrl` (same base64 as
the current slot's cached dataUrl) and `state.images[i]` exists, the
current `Image` object is reused — no decode, no allocation.  Only
genuinely-changed images get re-decoded.
"""

PGEN_STATE_JS = r"""
import { state, requestDraw } from "./pgen_core.js";
import { invalidateLayout, fitPatternToViewport } from "./pgen_layout.js";
import { flashStatus } from "./pgkit/panel_core.js";

const SYNC_DEBOUNCE_MS = 250;

let _syncTimer = null;
let _version   = "";
let _busy      = false;

/* Last successfully-sent snapshot per top-level key, for partial sync.
   null = unknown; next sync sends full state for that key. */
let _lastSentMode       = null;
let _lastSentCfgStr     = null;
let _lastSentImages     = null;
let _lastSentImageNames = null;

function _resetLastSent() {
  _lastSentMode       = null;
  _lastSentCfgStr     = null;
  _lastSentImages     = null;
  _lastSentImageNames = null;
}

function _arraysEqual(a, b) {
  if (!a || !b) return false;
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) {
    if (a[i] !== b[i]) return false;
  }
  return true;
}

async function _post(url, body) {
  try {
    const res = await fetch(url, {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify(body),
    });
    if (!res.ok) return { success: false, message: "HTTP " + res.status };
    return await res.json();
  } catch (e) {
    return { success: false, message: e.message || String(e) };
  }
}

/* ==========================================================================
   SERIALIZATION
   ========================================================================== */

export function _ensureDataUrl(slot) {
  if (!state.images[slot]) return null;
  if (state.imageDataUrls[slot]) return state.imageDataUrls[slot];
  const img = state.images[slot];
  const w = img.width  || img.naturalWidth  || 1;
  const h = img.height || img.naturalHeight || 1;
  const c = document.createElement("canvas");
  c.width  = w;
  c.height = h;
  c.getContext("2d").drawImage(img, 0, 0, w, h);
  state.imageDataUrls[slot] = c.toDataURL("image/png");
  return state.imageDataUrls[slot];
}

function _dataUrlToImage(dataUrl) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload  = () => resolve(img);
    img.onerror = () => reject(new Error("image decode failed"));
    img.src = dataUrl;
  });
}

/* ==========================================================================
   APPLYING SERVER STATE TO CLIENT
   ========================================================================== */

export async function _applyLoadedState(data) {
  if (!data || typeof data !== "object") return;

  state.mode = data.mode || "single";

  if (data.cfg && typeof data.cfg === "object") {
    // Merge into existing defaults so newly-added cfg keys survive
    // loads of older saves that lack them.
    state.cfg = Object.assign({}, state.cfg, data.cfg);
  }

  const names = (data.imageNames || ["", "", ""]).slice(0, 3);
  while (names.length < 3) names.push("");
  state.imageNames = names;

  const dataUrls = (data.images || [null, null, null]).slice(0, 3);
  while (dataUrls.length < 3) dataUrls.push(null);

  // Reuse current Image when the dataUrl is unchanged — skips decode.
  const newImages = await Promise.all(dataUrls.map(async (url, i) => {
    if (!url) return null;
    if (state.imageDataUrls[i] === url && state.images[i]) {
      return state.images[i];
    }
    try { return await _dataUrlToImage(url); }
    catch (e) { console.error("[state] image decode:", e); return null; }
  }));

  state.images        = newImages;
  state.imageDataUrls = dataUrls.slice();

  // Refresh panel UI
  const panel = await import("./pgen_panel.js");
  panel._updateSlotVisibility();
  panel._updateSectionVisibility();
  panel._updateFieldVisibility();
  for (let i = 0; i < 3; i++) panel._updateImageSlotUI(i);
  panel._refreshAllConfigInputs();

  invalidateLayout();
  fitPatternToViewport();
  requestDraw();

  // Reset partial-sync tracking: the next change sends full state once.
  if (_syncTimer) { clearTimeout(_syncTimer); _syncTimer = null; }
  _resetLastSent();
}

/* ==========================================================================
   AUTO-SYNC — partial, debounced
   ========================================================================== */

export function scheduleSync() {
  if (_syncTimer) clearTimeout(_syncTimer);
  _syncTimer = setTimeout(_doSync, SYNC_DEBOUNCE_MS);
}

async function _doSync() {
  _syncTimer = null;

  const payload = {};

  if (state.mode !== _lastSentMode) {
    payload.mode = state.mode;
  }

  const cfgStr = JSON.stringify(state.cfg);
  if (cfgStr !== _lastSentCfgStr) {
    payload.cfg = state.cfg;
  }

  const images = [
    _ensureDataUrl(0),
    _ensureDataUrl(1),
    _ensureDataUrl(2),
  ];
  if (!_arraysEqual(images, _lastSentImages)) {
    payload.images = images;
  }

  const names = state.imageNames;
  if (!_arraysEqual(names, _lastSentImageNames)) {
    payload.imageNames = names.slice();
  }

  if (Object.keys(payload).length === 0) return;

  const resp = await _post("/state", { op: "set", state: payload });
  if (resp && resp.success) {
    _lastSentMode       = state.mode;
    _lastSentCfgStr     = cfgStr;
    _lastSentImages     = images.slice();
    _lastSentImageNames = names.slice();
    if (resp.version) _version = resp.version;
  }
}

async function _flushSync() {
  if (_syncTimer) {
    clearTimeout(_syncTimer);
    await _doSync();
  }
}

/* ==========================================================================
   BOOT — fetch state from server on startup
   ========================================================================== */

export async function bootFetchState() {
  try {
    const resp = await _post("/state", {});
    if (resp && resp.success) {
      _version = resp.version || "";
      if (resp.state) await _applyLoadedState(resp.state);
    }
  } catch (e) {
    console.error("[boot] fetchState:", e);
  }
}

/* ==========================================================================
   ACTIONS
   ========================================================================== */

async function _refreshStateAction() {
  if (_busy) return;
  _busy = true;
  flashStatus("Refreshing state\u2026", "");
  try {
    const resp = await _post("/state", {});
    if (!resp || !resp.success) {
      flashStatus("Refresh failed", "bad"); return;
    }
    _version = resp.version || "";
    if (resp.state) await _applyLoadedState(resp.state);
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
    + "is not touched \u2014 use Save state to overwrite it, or Load "
    + "state to recover."
  )) return;
  _busy = true;
  flashStatus("Clearing\u2026", "");
  try {
    const resp = await _post("/new_state", {});
    if (!resp || !resp.success) {
      flashStatus("Clear failed", "bad"); return;
    }
    _version = resp.version || "";
    state.mode = "single";
    state.imageNames = ["", "", ""];
    state.images = [null, null, null];
    state.imageDataUrls = [null, null, null];

    const panel = await import("./pgen_panel.js");
    panel._updateSlotVisibility();
    panel._updateSectionVisibility();
    panel._updateFieldVisibility();
    for (let i = 0; i < 3; i++) panel._updateImageSlotUI(i);
    panel._refreshAllConfigInputs();

    invalidateLayout();
    requestDraw();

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
  flashStatus("Saving state\u2026", "");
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
    + "This replaces the current config and images with what's in "
    + "the default save file."
  )) return;
  _busy = true;
  flashStatus("Loading state\u2026", "");
  try {
    const resp = await _post("/load_state", {});
    if (!resp || !resp.success) {
      flashStatus("Load failed: " + ((resp && resp.message) || "?"), "bad");
      return;
    }
    _version = resp.version || "";
    if (resp.state) await _applyLoadedState(resp.state);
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
      flashStatus("Export failed", "bad"); return;
    }
    const blob = new Blob([resp.json], { type: "application/json" });
    const url  = URL.createObjectURL(blob);
    const a    = document.createElement("a");
    a.href     = url;
    a.download = resp.filename || "pattern_gen_state.json";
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
    flashStatus("Loading " + file.name + "\u2026", "");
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
      if (resp.state) await _applyLoadedState(resp.state);
      flashStatus(resp.message || "Loaded", "ok");
    } finally {
      _busy = false;
    }
  });
  fileInput.click();
}

/* ==========================================================================
   INSTALL
   ========================================================================== */

export function installStateActions() {
  const refreshBtn = document.getElementById("pgnRefreshStateBtn");
  const newBtn     = document.getElementById("pgnNewStateBtn");
  const saveBtn    = document.getElementById("pgnSaveStateBtn");
  const loadBtn    = document.getElementById("pgnLoadStateBtn");
  const exportBtn  = document.getElementById("pgnSaveFileBtn");
  const importBtn  = document.getElementById("pgnLoadFileBtn");

  if (refreshBtn) refreshBtn.addEventListener("click", _refreshStateAction);
  if (newBtn)     newBtn.addEventListener("click", _newStateAction);
  if (saveBtn)    saveBtn.addEventListener("click", _saveStateAction);
  if (loadBtn)    loadBtn.addEventListener("click", _loadStateAction);
  if (exportBtn)  exportBtn.addEventListener("click", _exportStateAction);
  if (importBtn)  importBtn.addEventListener("click", _importStateAction);
}
"""