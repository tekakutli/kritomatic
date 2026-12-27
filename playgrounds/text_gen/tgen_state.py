"""
tgen_state.py — client-side state sync + save/load actions.

Same shape as pattern_gen's pgen_state.js, but simpler: no images to
serialize, just text + recentFonts + cfg.

Partial sync: only keys that differ from the last acked sync are sent.
"""

TGEN_STATE_JS = r"""
import { state, requestDraw } from "./tgen_core.js";
import { invalidateRender, ensureFontLoaded } from "./tgen_render.js";
import { flashStatus } from "./pgkit/panel_core.js";

const SYNC_DEBOUNCE_MS = 250;

let _syncTimer = null;
let _version   = "";
let _busy      = false;

let _lastSentText        = null;
let _lastSentCfgStr      = null;
let _lastSentRecentFonts = null;

function _arraysEqual(a, b) {
  if (!a || !b) return false;
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) {
    if (a[i] !== b[i]) return false;
  }
  return true;
}

function _resetLastSent() {
  _lastSentText        = null;
  _lastSentCfgStr      = null;
  _lastSentRecentFonts = null;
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
   APPLYING SERVER STATE TO CLIENT
   ========================================================================== */

export async function _applyLoadedState(data) {
  if (!data || typeof data !== "object") return;

  state.text = data.text || "";

  if (data.cfg && typeof data.cfg === "object") {
    state.cfg = Object.assign({}, state.cfg, data.cfg);
  }

  state.recentFonts = Array.isArray(data.recentFonts)
    ? data.recentFonts.filter(x => typeof x === "string").slice(0, 20)
    : [];

  // Keep the current font visible in the Recent row
  if (state.cfg.fontId && !state.recentFonts.includes(state.cfg.fontId)) {
    state.recentFonts = [state.cfg.fontId, ...state.recentFonts].slice(0, 20);
  }

  const panel = await import("./tgen_panel.js");
  panel._refreshAllConfigInputs();
  panel._refreshFontSelection();

  if (state.cfg.fontId) {
    try { await ensureFontLoaded(state.cfg.fontId); }
    catch (e) { console.error("[state] font load failed:", e); }
  }

  invalidateRender();
  const viewMod = await import("./tgen_view.js");
  viewMod.fitToViewport();
  requestDraw();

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

  if (state.text !== _lastSentText) payload.text = state.text;

  const cfgStr = JSON.stringify(state.cfg);
  if (cfgStr !== _lastSentCfgStr) payload.cfg = state.cfg;

  if (!_arraysEqual(state.recentFonts, _lastSentRecentFonts)) {
    payload.recentFonts = (state.recentFonts || []).slice();
  }

  if (Object.keys(payload).length === 0) return;

  const resp = await _post("/state", { op: "set", state: payload });
  if (resp && resp.success) {
    _lastSentText        = state.text;
    _lastSentCfgStr      = cfgStr;
    _lastSentRecentFonts = (state.recentFonts || []).slice();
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
  flashStatus("Refreshing state…", "");
  try {
    const resp = await _post("/state", {});
    if (!resp || !resp.success) { flashStatus("Refresh failed", "bad"); return; }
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
    + "is not touched — use Save to overwrite it, or Load to recover."
  )) return;
  _busy = true;
  flashStatus("Clearing…", "");
  try {
    const resp = await _post("/new_state", {});
    if (!resp || !resp.success) { flashStatus("Clear failed", "bad"); return; }
    _version = resp.version || "";
    state.text = "";
    state.recentFonts = [];
    state.cfg = {
      fontId:          state.cfg.fontId,
      fontSize:        100,
      lineSpacing:     1.5,
      letterSpacing:   0,
      textAlign:       "left",
      textColor:       "#000000",
      bgColor:         "transparent",
      bgOpacity:       100,
      overallOpacity:  100,
      strokeColor:     "",
      strokeWidth:     0,
      shadowEnabled:   false,
      shadowOffsetX:   5,
      shadowOffsetY:   5,
      shadowColor:     "rgba(0,0,0,0.5)",
      padding:         20,
      exportScale:     1,
    };

    const panel = await import("./tgen_panel.js");
    panel._refreshAllConfigInputs();
    panel._refreshFontSelection();

    invalidateRender();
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
    + "This replaces the current config and text with what's in "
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
    if (!resp || !resp.success) { flashStatus("Export failed", "bad"); return; }
    const blob = new Blob([resp.json], { type: "application/json" });
    const url  = URL.createObjectURL(blob);
    const a    = document.createElement("a");
    a.href     = url;
    a.download = resp.filename || "text_gen_state.json";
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