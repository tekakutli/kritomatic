"""
sl_panel.py — grid rendering, event handling, and state sync.

Shared action chrome (save/load/export/new/version-polling/warn banner)
from `pgruntime.js_tagged_panel`.  Slides-specific: scan directory,
reload files, per-slot canvas rendering.
"""

from pgruntime.js_tagged_panel import TAGGED_PANEL_ACTIONS_JS

SL_PANEL_PRELUDE = r"""
import {
    fetchState, setState, saveState, exportState, loadState,
    loadStateFromJson, version, newState,
    scanDirectory, refreshSlots,
} from "./sl_client.js";
import { renderSlotCanvas } from "./sl_view.js";
import { flashStatus } from "./pgkit/panel_core.js";

const SYNC_DEBOUNCE_MS = 250;
const VERSION_POLL_MS  = 2000;

let _slots            = [];
let _recentMissing    = [];
let _version          = "";
let _syncTimer        = null;
let _lastSyncedJson   = "";
let _saveInProgress   = false;
let _exportInProgress = false;
let _loadInProgress   = false;
let _newInProgress    = false;
let _refreshInProgress = false;
let _versionPollTimer = null;

let _cellEls = [];
"""

SL_PANEL_SPECIFIC = r"""
/* ============================================================
   Install
   ============================================================ */

export async function installPanel() {
    document.getElementById("slRefreshBtn")
        .addEventListener("click", refreshFromServer);
    document.getElementById("slNewStateBtn")
        .addEventListener("click", newStateAction);
    document.getElementById("slSaveBtn")
        .addEventListener("click", saveStateAction);
    document.getElementById("slLoadBtn")
        .addEventListener("click", loadStateAction);
    document.getElementById("slSaveFileBtn")
        .addEventListener("click", saveStateToFileAction);
    document.getElementById("slLoadFileBtn")
        .addEventListener("click", loadStateFromFileAction);

    const scanBtn = document.getElementById("slScanBtn");
    if (scanBtn) scanBtn.addEventListener("click", _scanDirectoryAction);

    const reloadBtn = document.getElementById("slReloadBtn");
    if (reloadBtn) reloadBtn.addEventListener("click", _reloadFilesAction);

    const dirInput = document.getElementById("slDirInput");
    if (dirInput) dirInput.value = _loadLastDir();

    const grid = document.getElementById("slGrid");
    grid.addEventListener("click",  onGridClick);
    grid.addEventListener("input",  onGridInput);

    await refreshFromServer();
    _startVersionPolling();
}

/* ============================================================
   Last directory (localStorage)
   ============================================================ */

const LAST_DIR_KEY = "slides.lastDirectory";

function _loadLastDir() {
    try { return localStorage.getItem(LAST_DIR_KEY) || ""; }
    catch (_) { return ""; }
}

function _saveLastDir(path) {
    try { localStorage.setItem(LAST_DIR_KEY, path); }
    catch (_) {}
}

/* ============================================================
   Version-poll guard
   ============================================================ */

function _shouldSkipVersionPoll() {
    return false;
}

/* ============================================================
   Server → local
   ============================================================ */

function _applySlotsResponse(slotsRaw) {
    _slots = (slotsRaw || []).map(s => ({
        tag:    String(s.tag || ""),
        path:   String(s.path || ""),
        width:  s.width  || 0,
        height: s.height || 0,
        shapes: Array.isArray(s.shapes) ? s.shapes.map(sh => ({
            text:       String(sh.text || ""),
            x:          Number(sh.x) || 0,
            y:          Number(sh.y) || 0,
            w:          Number(sh.w) || 1,
            h:          Number(sh.h) || 1,
            fontSize:   Number(sh.fontSize) || 12,
            fontFamily: String(sh.fontFamily || "sans-serif"),
            color:      String(sh.color || "#000000"),
        })) : [],
        error: s.error || null,
    }));
    _lastSyncedJson = _snapshotJson();
}

async function refreshFromServer() {
    if (_refreshInProgress) return;
    _refreshInProgress = true;
    try {
        flashStatus("Refreshing\u2026", "");
        const data = await fetchState();
        if (!data || !data.success) {
            flashStatus(
                "Refresh failed: " + ((data && data.message) || "unknown"),
                "bad",
            );
            return;
        }

        _applySlotsResponse(data.slots);
        _recentMissing = data.recent_missing || [];
        _version       = data.version || "";

        render();
        flashStatus("Loaded " + _slots.length + " slot(s)", "ok");
    } catch (e) {
        flashStatus("Refresh failed: " + (e && e.message || e), "bad");
    } finally {
        _refreshInProgress = false;
    }
}

/* ============================================================
   Local → server snapshot
   ============================================================ */

function _snapshotJson() {
    return JSON.stringify(_slots.map(s => ({
        tag:    s.tag,
        path:   s.path,
        width:  s.width,
        height: s.height,
        shapes: s.shapes,
        error:  s.error,
    })));
}

/* ============================================================
   Scan directory
   ============================================================ */

let _scanInProgress = false;

async function _scanDirectoryAction() {
    if (_scanInProgress) return;
    const dirInput = document.getElementById("slDirInput");
    const path = (dirInput && dirInput.value || "").trim();
    if (!path) {
        flashStatus("Enter a directory path first", "warn");
        return;
    }
    _scanInProgress = true;
    try {
        _saveLastDir(path);
        flashStatus("Scanning " + path + "\u2026", "");
        const resp = await scanDirectory(path);
        if (!resp || !resp.success) {
            flashStatus(
                "Scan failed: " + ((resp && resp.message) || "?"),
                "bad",
            );
            return;
        }

        _applySlotsResponse(resp.slots);
        render();

        const totalShapes = _slots.reduce(
            (sum, s) => sum + (s.shapes || []).length, 0,
        );
        flashStatus(
            "Scanned " + _slots.length + " file(s), "
            + totalShapes + " shape(s)",
            "ok",
        );
    } catch (e) {
        flashStatus("Scan failed: " + (e && e.message || e), "bad");
    } finally {
        _scanInProgress = false;
    }
}

/* ============================================================
   Reload files (re-read shapes from disk)
   ============================================================ */

let _reloadInProgress = false;

async function _reloadFilesAction() {
    if (_reloadInProgress) return;
    if (_slots.length === 0) {
        flashStatus("No slots to reload", "warn");
        return;
    }
    _reloadInProgress = true;
    try {
        flashStatus("Reloading\u2026", "");
        const resp = await refreshSlots();
        if (!resp || !resp.success) {
            flashStatus(
                "Reload failed: " + ((resp && resp.message) || "?"),
                "bad",
            );
            return;
        }

        _applySlotsResponse(resp.slots);
        render();

        const totalShapes = _slots.reduce(
            (sum, s) => sum + (s.shapes || []).length, 0,
        );
        flashStatus(
            "Reloaded " + _slots.length + " file(s), "
            + totalShapes + " shape(s)",
            "ok",
        );
    } catch (e) {
        flashStatus("Reload failed: " + (e && e.message || e), "bad");
    } finally {
        _reloadInProgress = false;
    }
}

/* ============================================================
   Render
   ============================================================ */

function _slotSig(slot) {
    return [
        slot.tag || "",
        slot.path || "",
        slot.width || 0,
        slot.height || 0,
        (slot.shapes || []).length,
        slot.error || "",
    ].join("|");
}

function render() {
    const grid = document.getElementById("slGrid");
    if (!grid) return;

    _renderWarn("slWarn");

    while (_cellEls.length > _slots.length) {
        const old = _cellEls.pop();
        if (old && old.parentNode) old.parentNode.removeChild(old);
    }
    while (_cellEls.length < _slots.length) {
        _cellEls.push(null);
    }

    _slots.forEach((slot, i) => {
        const sig  = _slotSig(slot);
        const cell = _cellEls[i];

        if (cell && cell.dataset.sig === sig
                  && cell.parentNode === grid) {
            return;
        }

        const fresh = makeCell(slot, i);
        fresh.dataset.sig = sig;

        if (cell && cell.parentNode === grid) {
            grid.replaceChild(fresh, cell);
        } else {
            grid.appendChild(fresh);
        }
        _cellEls[i] = fresh;
    });
}

function makeCell(slot, index) {
    const cell = document.createElement("div");
    cell.className = "tag-cell";
    if (slot.error) cell.classList.add("error");
    cell.dataset.index = String(index);

    const wrap = document.createElement("div");
    wrap.className = "thumb-wrap";
    const canvas = document.createElement("canvas");
    canvas.className = "slot-canvas";
    wrap.appendChild(canvas);
    cell.appendChild(wrap);

    requestAnimationFrame(() => renderSlotCanvas(canvas, slot));

    const input = document.createElement("input");
    input.type = "text";
    input.className = "tag-input";
    input.placeholder = "tag";
    input.value = slot.tag || "";
    input.dataset.action = "rename";
    cell.appendChild(input);

    const info = document.createElement("div");
    info.className = "slot-info";
    if (slot.error) {
        info.textContent = "error: " + slot.error;
    } else {
        const parts = (slot.path || "").split("/");
        const filename = parts[parts.length - 1] || "(no path)";
        const n = (slot.shapes || []).length;
        const shapeTag = n === 0
            ? "no text"
            : n + " text shape" + (n === 1 ? "" : "s");
        info.textContent = filename + "  \u00b7  " + shapeTag;
    }
    info.title = slot.path || "";
    cell.appendChild(info);

    const actions = document.createElement("div");
    actions.className = "row-actions";

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "del";
    delBtn.textContent = "\u00d7";
    delBtn.title = "Remove slot";
    delBtn.dataset.action = "delete";
    actions.appendChild(delBtn);

    cell.appendChild(actions);
    return cell;
}

/* ============================================================
   Clicks / edits
   ============================================================ */

function onGridClick(ev) {
    const btn = ev.target.closest("[data-action]");
    if (!btn) return;
    const cell = btn.closest(".tag-cell");
    if (!cell) return;
    const idx = parseInt(cell.dataset.index, 10);
    if (isNaN(idx) || idx < 0 || idx >= _slots.length) return;

    const action = btn.dataset.action;
    if (action === "delete") {
        _slots.splice(idx, 1);
        scheduleSync();
        render();
    }
}

function onGridInput(ev) {
    const input = ev.target;
    if (!input.classList.contains("tag-input")) return;
    const cell = input.closest(".tag-cell");
    if (!cell) return;
    const idx = parseInt(cell.dataset.index, 10);
    if (isNaN(idx) || idx < 0 || idx >= _slots.length) return;
    _slots[idx].tag = input.value;
    scheduleSync();
}
"""

SL_PANEL_JS = SL_PANEL_PRELUDE + TAGGED_PANEL_ACTIONS_JS + SL_PANEL_SPECIFIC