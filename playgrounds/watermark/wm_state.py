"""
wm_state.py — client-side state sync + save/load actions.

Partial sync: only keys that differ from the last acked sync are sent.

SOURCE PERSISTENCE RULES
========================
For `.kra` sources: `dataUrl` (base64 archive) is sent and stored — it's
needed to regenerate later.
For image sources: `dataUrl` is sent as `""` — the pixels are session-
only.

`state.sourceImg` and `state.sourceImgDataUrl` are never in the payload.
`state.showSourceImage` is session-only too.

ROTATION NORMALIZATION
======================
On load, `cfg.rotation` is snapped to the nearest cardinal (0/90/180/270)
— defensive against old saves.

MARGIN MODE MIGRATION
=====================
`cfg.marginMode` was added in an earlier iteration with "of axis"
semantics (0..100 scale).  This version switched to "of travel"
semantics (0..1 scale) — industry-standard (CSS background-position,
object-position, Figma constraints).  Old saves may carry 0..100 values
in percent mode.  We migrate best-effort:

    if marginMode == "percent" and |marginX| > 1: divide by 100

This gets the watermark into a sane 0..1 range.  The visual position
may shift slightly (of-axis 0.5 → of-travel 0.5 moves by wmW/2 for
left-anchored watermarks) but stays in a reasonable area.  Users who
care about exact placement should re-position after loading.
"""

WM_STATE_JS = r"""
import { state, requestDraw, loadImageFromDataUrl } from "./wm_core.js";
import { flashStatus } from "./pgkit/panel_core.js";

const SYNC_DEBOUNCE_MS = 250;

let _syncTimer = null;
let _version   = "";
let _busy      = false;

let _lastSentSource    = null;
let _lastSentWatermark = null;
let _lastSentCfgStr    = null;

function _resetLastSent() {
  _lastSentSource    = null;
  _lastSentWatermark = null;
  _lastSentCfgStr    = null;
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

function _normalizeRotation(r) {
  const n = Number(r);
  if (!isFinite(n)) return 0;
  const mod = ((n % 360) + 360) % 360;
  return (Math.round(mod / 90) * 90) % 360;
}

/* ==========================================================================
   SNAPSHOTS — the persisted slice of state
   ========================================================================== */

function _sourceSnapshot() {
  return {
    kind:    state.sourceKind,
    name:    state.sourceName,
    dataUrl: state.sourceKind === "kra" ? state.sourceDataUrl : "",
    width:   state.sourceWidth,
    height:  state.sourceHeight,
  };
}

function _sourceEqual(a, b) {
  if (!a || !b) return false;
  return a.kind === b.kind && a.name === b.name &&
         a.dataUrl === b.dataUrl && a.width === b.width &&
         a.height === b.height;
}

function _watermarkSnapshot() {
  return {
    name:    state.watermarkName,
    dataUrl: state.watermarkDataUrl,
  };
}

function _watermarkEqual(a, b) {
  if (!a || !b) return false;
  return a.name === b.name && a.dataUrl === b.dataUrl;
}

/* ==========================================================================
   APPLYING SERVER STATE TO CLIENT
   ========================================================================== */

export async function _applyLoadedState(data) {
  if (!data || typeof data !== "object") return;

  // ---- Source ----
  const src = data.source || {};
  state.sourceKind   = src.kind   || "";
  state.sourceName   = src.name   || "";
  state.sourceWidth  = src.width  || 0;
  state.sourceHeight = src.height || 0;
  if (state.sourceKind === "kra") {
    state.sourceDataUrl = src.dataUrl || "";
  } else {
    state.sourceDataUrl = "";
  }
  state.sourceImg        = null;
  state.sourceImgDataUrl = "";

  // ---- Watermark ----
  const wm = data.watermark || {};
  state.watermarkName    = wm.name    || "";
  state.watermarkDataUrl = wm.dataUrl || "";
  state.watermarkImg     = null;
  state.watermarkW       = 0;
  state.watermarkH       = 0;
  if (state.watermarkDataUrl) {
    try {
      const img = await loadImageFromDataUrl(state.watermarkDataUrl);
      state.watermarkImg = img;
      state.watermarkW = img.naturalWidth;
      state.watermarkH = img.naturalHeight;
    } catch (e) {
      console.error("[state] watermark decode failed:", e);
    }
  }

  // ---- Cfg ----
  if (data.cfg && typeof data.cfg === "object") {
    state.cfg = Object.assign({}, state.cfg, data.cfg);
    state.cfg.rotation = _normalizeRotation(state.cfg.rotation);

    // Migration: old percent mode (0..100) → new (0..1).  See the
    // module docstring, MARGIN MODE MIGRATION.
    if (state.cfg.marginMode === "percent") {
      if (Math.abs(state.cfg.marginX) > 1) state.cfg.marginX /= 100;
      if (Math.abs(state.cfg.marginY) > 1) state.cfg.marginY /= 100;
    }
  }

  const panel = await import("./wm_panel.js");
  panel.refreshSourceAndWatermarkUI();
  panel._refreshAllConfigInputs();

  const viewMod = await import("./wm_view.js");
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

  const srcSnap = _sourceSnapshot();
  if (!_sourceEqual(srcSnap, _lastSentSource)) {
    payload.source = srcSnap;
  }

  const wmSnap = _watermarkSnapshot();
  if (!_watermarkEqual(wmSnap, _lastSentWatermark)) {
    payload.watermark = wmSnap;
  }

  const cfgStr = JSON.stringify(state.cfg);
  if (cfgStr !== _lastSentCfgStr) {
    payload.cfg = state.cfg;
  }

  if (Object.keys(payload).length === 0) return;

  const resp = await _post("/state", { op: "set", state: payload });
  if (resp && resp.success) {
    _lastSentSource    = srcSnap;
    _lastSentWatermark = wmSnap;
    _lastSentCfgStr    = cfgStr;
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
    + "Empties the working state. The save file on disk is untouched."
  )) return;
  _busy = true;
  flashStatus("Clearing\u2026", "");
  try {
    const resp = await _post("/new_state", {});
    if (!resp || !resp.success) { flashStatus("Clear failed", "bad"); return; }
    _version = resp.version || "";
    state.sourceKind       = "";
    state.sourceName       = "";
    state.sourceDataUrl    = "";
    state.sourceWidth      = 0;
    state.sourceHeight     = 0;
    state.sourceImg        = null;
    state.sourceImgDataUrl = "";
    state.watermarkName    = "";
    state.watermarkDataUrl = "";
    state.watermarkImg     = null;
    state.watermarkW       = 0;
    state.watermarkH       = 0;
    state.cfg = {
      rotation: 0, flipH: false, flipV: false,
      sizeMode: "relative", sizeReference: "width", sizeValue: 0.15,
      anchor: "bottom_right", marginX: 40, marginY: 40,
      marginMode: "absolute",
      snapToCenter: true,
      snapToBoundaries: true,
      opacity: 100, sourceEmbedMode: "kra_group",
      outputPath: "/tmp/watermarked.kra",
    };

    const panel = await import("./wm_panel.js");
    panel.refreshSourceAndWatermarkUI();
    panel._refreshAllConfigInputs();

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
    "Load saved state?\n\n"
    + "This replaces the current config and images."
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
    if (!resp || !resp.success) { flashStatus("Export failed", "bad"); return; }
    const blob = new Blob([resp.json], { type: "application/json" });
    const url  = URL.createObjectURL(blob);
    const a    = document.createElement("a");
    a.href     = url;
    a.download = resp.filename || "watermark_state.json";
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
    if (!confirm("Load state from:\n\n" + file.name + "\n\n"
                 + "This replaces current state.")) return;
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