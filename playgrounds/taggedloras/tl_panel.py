"""Panel logic for the taggedloras playground.

Slots are grouped by `tag`.  Group rename propagates to all slots with
that tag.  A "+ LoRA" button per slot opens a filterable picker of
ComfyUI's LoRA list; clicking an entry replaces the textarea content
with that LoRA's name.
"""

TL_PANEL_JS = r"""
import {
    fetchState, setState, saveState, exportState, loadState,
    loadStateFromJson, version, listLoras, newState,
} from "./tl_client.js";
import { flashStatus } from "./pgkit/panel_core.js";

const SYNC_DEBOUNCE_MS   = 250;
const VERSION_POLL_MS    = 2000;
const DEFAULT_TAG_PREFIX = "group_";
const HISTORY_MAX        = 12;
const LORA_LIST_LIMIT    = 100;

let _slots               = [];
let _recentMissing       = [];
let _version             = "";
let _syncTimer           = null;
let _lastSyncedJson      = "";
let _dragHighlightedCell = null;
let _saveInProgress      = false;
let _exportInProgress    = false;
let _loadInProgress      = false;
let _newInProgress       = false;
let _refreshInProgress   = false;
let _versionPollTimer    = null;
let _groupEditInProgress = false;
let _groupNameEditing    = null;
let _loras               = [];
let _loraFetchError      = null;

/* ============================================================
   Install
   ============================================================ */

export async function installPanel() {
    document.getElementById("tlRefreshBtn")
        .addEventListener("click", refreshFromServer);
    document.getElementById("tlNewStateBtn")
        .addEventListener("click", newStateAction);
    document.getElementById("tlSaveBtn")
        .addEventListener("click", saveStateAction);
    document.getElementById("tlLoadBtn")
        .addEventListener("click", loadStateAction);
    document.getElementById("tlSaveFileBtn")
        .addEventListener("click", saveStateToFileAction);
    document.getElementById("tlLoadFileBtn")
        .addEventListener("click", loadStateFromFileAction);
    document.getElementById("tlAddGroupBtn")
        .addEventListener("click", _addGroupAction);
    const loraStatus = document.getElementById("tlLoraStatus");
    if (loraStatus) {
        loraStatus.addEventListener("click", _refreshLorasAction);
    }

    const grid = document.getElementById("tlGrid");
    grid.addEventListener("click",  onGridClick);
    grid.addEventListener("input",  onGridInput);
    grid.addEventListener("change", onGridChange);
    grid.addEventListener("focusout", onGridFocusOut);

    _installDropTargets();

    await refreshFromServer();
    _startVersionPolling();
}

/* ============================================================
   Server → local
   ============================================================ */

function _applySlotsResponse(slotsRaw) {
    _slots = (slotsRaw || []).map(s => ({
        tag:   String(s.tag || ""),
        text:  String(s.text || ""),
        history: (s.history || []).map(h => ({
            text: String(h.text || ""),
        })),
        _lastCommitted: String(s.text || ""),
    }));
    _lastSyncedJson = _snapshotJson();
}

async function refreshFromServer() {
    if (_refreshInProgress) return;
    _refreshInProgress = true;
    try {
        flashStatus("Refreshing\u2026", "");
        const [stateResp, loraResp] = await Promise.all([
            fetchState(),
            listLoras(),
        ]);
        if (!stateResp || !stateResp.success) {
            flashStatus(
                "Refresh failed: "
                + ((stateResp && stateResp.message) || "unknown"),
                "bad",
            );
            return;
        }

        _applySlotsResponse(stateResp.slots);
        _recentMissing = stateResp.recent_missing || [];
        _version       = stateResp.version || "";

        if (loraResp && loraResp.success) {
            _loras = loraResp.loras || [];
            _loraFetchError = null;
        } else {
            _loras = [];
            _loraFetchError = (loraResp && loraResp.message) || "unknown";
        }
        _renderLoraStatus();

        render();
        flashStatus("Loaded " + _slots.length + " slot(s)", "ok");
    } catch (e) {
        flashStatus(
            "Refresh failed: " + (e && e.message || e),
            "bad",
        );
    } finally {
        _refreshInProgress = false;
    }
}

async function _refreshLorasAction(ev) {
    if (ev) ev.stopPropagation();
    const el = document.getElementById("tlLoraStatus");
    if (el) {
        el.textContent = "LoRAs: refreshing\u2026";
        el.className = "tl-lora-status";
    }
    const resp = await listLoras();
    if (resp && resp.success) {
        _loras = resp.loras || [];
        _loraFetchError = null;
    } else {
        _loras = [];
        _loraFetchError = (resp && resp.message) || "unknown";
    }
    _renderLoraStatus();
    render();
}

function _renderLoraStatus() {
    const el = document.getElementById("tlLoraStatus");
    if (!el) return;
    if (_loraFetchError) {
        el.className = "tl-lora-status bad";
        el.textContent = "LoRAs: unavailable \u2014 " + _loraFetchError
            + " (click to retry)";
        el.title = "ComfyUI at the configured URL is not reachable. "
            + "Start ComfyUI, then click here to retry.";
    } else {
        el.className = "tl-lora-status ok";
        el.textContent = "LoRAs: " + _loras.length
            + " available (click to refresh)";
        el.title = "Click to refresh the LoRA list from ComfyUI.";
    }
}

/* ============================================================
   Version polling
   ============================================================ */

function _isEditingSomething() {
    if (_groupEditInProgress) return true;
    const el = document.activeElement;
    if (!el) return false;
    if (el.tagName === "TEXTAREA" && el.closest(".tag-cell")) return true;
    if (el.classList && el.classList.contains("wire-select")) return true;
    if (el.classList && el.classList.contains("group-name-edit")) return true;
    if (el.classList && el.classList.contains("tl-lora-filter")) return true;
    return false;
}

function _startVersionPolling() {
    if (_versionPollTimer) return;
    _versionPollTimer = setInterval(_pollVersion, VERSION_POLL_MS);
}

async function _pollVersion() {
    if (document.hidden) return;
    if (_saveInProgress || _exportInProgress || _loadInProgress
        || _newInProgress) return;
    if (_refreshInProgress) return;
    if (_syncTimer) return;
    if (_isEditingSomething()) return;
    if (_snapshotJson() !== _lastSyncedJson) return;
    if (document.querySelector(".tl-hist-popover")) return;
    if (document.querySelector(".tl-lora-popover")) return;

    try {
        const resp = await version();
        if (!resp || !resp.success) return;
        if (resp.version && resp.version !== _version) {
            await refreshFromServer();
        }
    } catch (_) {}
}

/* ============================================================
   Group helpers
   ============================================================ */

function _computeGroups() {
    const set = new Set();
    for (const s of _slots) {
        if (s.tag) set.add(s.tag);
    }
    return Array.from(set).sort();
}

function _addGroupAction() {
    const existing = _computeGroups();
    let name;
    if (existing.length === 0) {
        name = window.prompt(
            "New group name (this becomes a slot's tag):",
            DEFAULT_TAG_PREFIX + "1",
        );
    } else {
        name = window.prompt(
            "New group name (this becomes a slot's tag):",
            "",
        );
    }
    if (!name) return;
    const trimmed = name.trim();
    if (!trimmed) return;
    if (existing.includes(trimmed)) {
        flashStatus(
            "Group '" + trimmed + "' already exists", "warn",
        );
        return;
    }
    _slots.push({
        tag: trimmed,
        text: "",
        history: [],
        _lastCommitted: "",
    });
    scheduleSync();
    render();
    flashStatus("Added group '" + trimmed + "'", "ok");
}

function _beginGroupRename(oldName, nameBtn) {
    if (_groupEditInProgress) return;
    _groupEditInProgress = true;
    _groupNameEditing = oldName;

    const input = document.createElement("input");
    input.type = "text";
    input.className = "group-name-edit";
    input.value = oldName;
    nameBtn.replaceWith(input);
    input.focus();
    input.select();

    const finish = (commit) => {
        _groupEditInProgress = false;
        _groupNameEditing = null;
        if (!commit) {
            input.replaceWith(nameBtn);
            return;
        }
        const newName = input.value.trim();
        if (!newName || newName === oldName) {
            input.replaceWith(nameBtn);
            return;
        }
        const otherGroups = _computeGroups().filter(g => g !== oldName);
        if (otherGroups.includes(newName)) {
            flashStatus(
                "Group '" + newName + "' already exists — rename "
                + "cancelled",
                "warn",
            );
            input.replaceWith(nameBtn);
            return;
        }
        let n = 0;
        for (const s of _slots) {
            if (s.tag === oldName) {
                s.tag = newName;
                n++;
            }
        }
        scheduleSync();
        render();
        flashStatus(
            "Renamed group '" + oldName + "' \u2192 '" + newName
            + "' (" + n + " slot(s))",
            "ok",
        );
    };

    input.addEventListener("blur", () => finish(true));
    input.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") {
            ev.preventDefault();
            finish(true);
        } else if (ev.key === "Escape") {
            ev.preventDefault();
            finish(false);
        }
    });
}

/* ============================================================
   Save / export / load / new state
   ============================================================ */

async function newStateAction() {
    if (_newInProgress) return;
    if (!confirm(
        "Clear all slots?\n\n"
        + "This empties the current working state.  The save file "
        + "on disk is not touched — Save state overwrites it, "
        + "Load state restores it."
    )) {
        return;
    }
    _newInProgress = true;
    flashStatus("Clearing state\u2026", "");
    try {
        const resp = await newState();
        if (!resp || !resp.success) {
            flashStatus(
                "New state failed: "
                + ((resp && resp.message) || "unknown"),
                "bad",
            );
            return;
        }
        _applySlotsResponse([]);
        _recentMissing = [];
        if (resp.version) _version = resp.version;
        render();
        flashStatus("Cleared state", "ok");
    } catch (e) {
        flashStatus("New state failed: " + (e && e.message || e), "bad");
    } finally {
        _newInProgress = false;
    }
}

async function saveStateAction() {
    if (_saveInProgress) return;
    _saveInProgress = true;
    flashStatus("Saving state\u2026", "");
    try {
        const resp = await saveState();
        if (!resp || !resp.success) {
            flashStatus(
                "Save failed: " + ((resp && resp.message) || "unknown"),
                "bad",
            );
            return;
        }
        if (resp.path) {
            try { console.log("[tl] saved to", resp.path); } catch (_) {}
        }
        flashStatus(resp.message || "Saved", "ok");
    } catch (e) {
        flashStatus("Save failed: " + (e && e.message || e), "bad");
    } finally {
        _saveInProgress = false;
    }
}

async function saveStateToFileAction() {
    if (_exportInProgress) return;
    _exportInProgress = true;
    flashStatus("Preparing download\u2026", "");
    try {
        const resp = await exportState();
        if (!resp || !resp.success) {
            flashStatus(
                "Export failed: "
                + ((resp && resp.message) || "unknown"),
                "bad",
            );
            return;
        }
        const filename = resp.filename || "taggedloras_state.json";
        const blob = new Blob(
            [resp.json],
            { type: "application/json" },
        );
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        setTimeout(() => URL.revokeObjectURL(url), 1000);

        flashStatus(
            "Downloaded " + filename
            + " (" + resp.slot_count + " slot(s))",
            "ok",
        );
    } catch (e) {
        flashStatus("Export failed: " + (e && e.message || e), "bad");
    } finally {
        _exportInProgress = false;
    }
}

async function loadStateAction() {
    if (_loadInProgress) return;
    if (!confirm(
        "Load the saved state?\n\n"
        + "This replaces the current slots (including their text "
        + "and history) with what's in the default save file."
    )) {
        return;
    }
    _loadInProgress = true;
    flashStatus("Loading state\u2026", "");
    try {
        const resp = await loadState();
        if (!resp || !resp.success) {
            flashStatus(
                "Load failed: " + ((resp && resp.message) || "unknown"),
                "bad",
            );
            return;
        }
        if (resp.slots) {
            _applySlotsResponse(resp.slots);
        }
        if (resp.version) _version = resp.version;
        render();
        flashStatus(resp.message || "Loaded", "ok");
    } catch (e) {
        flashStatus("Load failed: " + (e && e.message || e), "bad");
    } finally {
        _loadInProgress = false;
    }
}

async function loadStateFromFileAction() {
    if (_loadInProgress) return;

    const fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.accept = ".json,application/json";
    fileInput.addEventListener("change", async () => {
        const file = fileInput.files && fileInput.files[0];
        if (!file) return;

        if (!confirm(
            "Load state from:\n\n" + file.name + "\n\n"
            + "This replaces the current slots (including their text "
            + "and history) with what's in that file."
        )) {
            return;
        }

        _loadInProgress = true;
        flashStatus("Loading state from " + file.name + "\u2026", "");
        try {
            const text = await file.text();
            const resp = await loadStateFromJson(text, file.name);
            if (!resp || !resp.success) {
                flashStatus(
                    "Load failed: "
                    + ((resp && resp.message) || "unknown"),
                    "bad",
                );
                return;
            }
            if (resp.slots) {
                _applySlotsResponse(resp.slots);
            }
            if (resp.version) _version = resp.version;
            render();
            flashStatus(resp.message || "Loaded from file", "ok");
        } catch (e) {
            flashStatus("Load failed: " + (e && e.message || e), "bad");
        } finally {
            _loadInProgress = false;
        }
    });
    fileInput.click();
}

/* ============================================================
   Local → server (debounced)
   ============================================================ */

function _snapshotJson() {
    return JSON.stringify(_slots.map(s => ({
        tag: s.tag,
        text: s.text,
        history: (s.history || []).map(h => ({ text: h.text })),
    })));
}

function scheduleSync() {
    if (_syncTimer) clearTimeout(_syncTimer);
    _syncTimer = setTimeout(_doSync, SYNC_DEBOUNCE_MS);
}

async function _doSync() {
    _syncTimer = null;
    const json = _snapshotJson();
    if (json === _lastSyncedJson) return;

    const payload = { slots: JSON.parse(json) };
    const resp = await setState(payload);
    if (!resp.success) {
        flashStatus("Sync failed: " + (resp.message || "?"), "bad");
        return;
    }
    _lastSyncedJson = json;
    if (resp.version) _version = resp.version;
}

/* ============================================================
   History helpers
   ============================================================ */

function _pushTextHistory(slot, text) {
    if (!text) return;
    slot.history = slot.history || [];
    slot.history = slot.history.filter(h => h.text !== text);
    slot.history.unshift({ text });
    if (slot.history.length > HISTORY_MAX) {
        slot.history.length = HISTORY_MAX;
    }
}

/* ============================================================
   Rendering
   ============================================================ */

function _renderWarn() {
    const warnEl = document.getElementById("tlWarn");
    if (!warnEl) return;
    if (_recentMissing.length > 0) {
        const names = _recentMissing.map(m => "\u201c" + m.tag + "\u201d");
        warnEl.hidden = false;
        warnEl.textContent = (
            "\u26a0 Node(s) requested tag(s) not registered: "
            + names.join(", ")
        );
    } else {
        warnEl.hidden = true;
        warnEl.textContent = "";
    }
}

function render() {
    const grid = document.getElementById("tlGrid");
    if (!grid) return;

    _renderWarn();

    const groups = _computeGroups();
    const buckets = new Map();
    for (const g of groups) buckets.set(g, []);
    const unwired = [];
    _slots.forEach((slot, idx) => {
        if (slot.tag) {
            if (!buckets.has(slot.tag)) buckets.set(slot.tag, []);
            buckets.get(slot.tag).push({ slot, idx });
        } else {
            unwired.push({ slot, idx });
        }
    });

    grid.innerHTML = "";

    for (const g of groups) {
        const items = buckets.get(g) || [];
        if (items.length === 0) continue;
        grid.appendChild(_makeGroupSection(g, items));
    }
    if (unwired.length > 0) {
        grid.appendChild(_makeUnwiredSection(unwired));
    }
}

function _makeGroupSection(name, items) {
    const section = document.createElement("div");
    section.className = "group-section";
    section.dataset.group = name;

    const header = document.createElement("div");
    header.className = "group-header";

    const nameBtn = document.createElement("button");
    nameBtn.type = "button";
    nameBtn.className = "group-name";
    nameBtn.textContent = name;
    nameBtn.title = "Click to rename \u2014 updates all " + items.length
        + " slot(s) in this group";
    nameBtn.addEventListener("click", () => {
        _beginGroupRename(name, nameBtn);
    });
    header.appendChild(nameBtn);

    const count = document.createElement("span");
    count.className = "group-count";
    count.textContent = items.length + " slot"
        + (items.length === 1 ? "" : "s");
    header.appendChild(count);

    const addBtn = document.createElement("button");
    addBtn.type = "button";
    addBtn.className = "group-add-btn";
    addBtn.textContent = "+ Add slot";
    addBtn.addEventListener("click", () => {
        _slots.push({
            tag:   name,
            text:  "",
            history: [],
            _lastCommitted: "",
        });
        scheduleSync();
        render();
    });
    header.appendChild(addBtn);

    section.appendChild(header);

    const body = document.createElement("div");
    body.className = "group-slots";
    for (const { slot, idx } of items) {
        body.appendChild(makeCell(slot, idx));
    }
    section.appendChild(body);

    return section;
}

function _makeUnwiredSection(items) {
    const section = document.createElement("div");
    section.className = "group-section group-unwired";

    const header = document.createElement("div");
    header.className = "group-header";

    const name = document.createElement("span");
    name.className = "group-name-static";
    name.textContent = "(unwired)";
    header.appendChild(name);

    const count = document.createElement("span");
    count.className = "group-count";
    count.textContent = items.length + " slot"
        + (items.length === 1 ? "" : "s");
    header.appendChild(count);

    const hint = document.createElement("span");
    hint.className = "group-hint";
    hint.textContent = "\u2014 no node pulls from these until wired";
    header.appendChild(hint);

    section.appendChild(header);

    const body = document.createElement("div");
    body.className = "group-slots";
    for (const { slot, idx } of items) {
        body.appendChild(makeCell(slot, idx));
    }
    section.appendChild(body);

    return section;
}

function makeCell(slot, index) {
    const cell = document.createElement("div");
    cell.className = "tag-cell";
    cell.dataset.index = String(index);

    /* ---- wire-to row ---- */
    const wireRow = document.createElement("div");
    wireRow.className = "wire-row";

    const grip = document.createElement("div");
    grip.className = "drag-grip";
    grip.textContent = "\u283f";
    grip.draggable = true;
    grip.title = "Drag to copy names to another slot";
    grip.addEventListener("dragstart", (ev) => {
        const payload = JSON.stringify({ src: index });
        ev.dataTransfer.setData(
            "application/x-tagged-lora-slot", payload,
        );
        ev.dataTransfer.effectAllowed = "copy";
        cell.classList.add("drag-source");
    });
    grip.addEventListener("dragend", () => {
        document.querySelectorAll(".tag-cell.drag-source")
            .forEach(c => c.classList.remove("drag-source"));
    });
    wireRow.appendChild(grip);

    const wireLabel = document.createElement("span");
    wireLabel.className = "wire-label";
    wireLabel.textContent = "wire to:";
    wireRow.appendChild(wireLabel);

    const select = document.createElement("select");
    select.className = "wire-select";
    select.dataset.action = "wire";

    const optEmpty = document.createElement("option");
    optEmpty.value = "";
    optEmpty.textContent = "(unwired)";
    select.appendChild(optEmpty);

    const groups = _computeGroups();
    for (const g of groups) {
        const opt = document.createElement("option");
        opt.value = g;
        opt.textContent = g;
        select.appendChild(opt);
    }
    select.value = slot.tag || "";

    wireRow.appendChild(select);
    cell.appendChild(wireRow);

    /* ---- textarea ---- */
    const ta = document.createElement("textarea");
    ta.className = "text-area";
    ta.placeholder = "one LoRA name per line";
    ta.value = slot.text;
    ta.spellcheck = false;
    ta.dataset.action = "edit";
    cell.appendChild(ta);

    /* ---- actions ---- */
    const actions = document.createElement("div");
    actions.className = "row-actions";

    const loadBtn = document.createElement("button");
    loadBtn.type = "button";
    loadBtn.textContent = "Load .txt";
    loadBtn.dataset.action = "load";
    actions.appendChild(loadBtn);

    const loraBtn = document.createElement("button");
    loraBtn.type = "button";
    loraBtn.className = "lora-btn";
    loraBtn.textContent = "+ LoRA";
    loraBtn.dataset.action = "add-lora";
    loraBtn.disabled = _loras.length === 0;
    loraBtn.title = _loras.length > 0
        ? "Pick a LoRA from the " + _loras.length
          + " available (replaces textarea content)"
        : (_loraFetchError
            ? "LoRAs not available \u2014 click the LoRAs status "
              + "above to retry"
            : "Loading LoRA list\u2026");
    actions.appendChild(loraBtn);

    const histBtn = document.createElement("button");
    histBtn.type = "button";
    histBtn.className = "hist-btn";
    histBtn.textContent = "history";
    const hasHist = (slot.history && slot.history.length > 0);
    histBtn.disabled = !hasHist;
    histBtn.title = hasHist
        ? "History \u2014 previous text for this slot"
        : "No history yet";
    histBtn.dataset.action = "history";
    actions.appendChild(histBtn);

    const clearBtn = document.createElement("button");
    clearBtn.type = "button";
    clearBtn.textContent = "Clear";
    clearBtn.dataset.action = "clear";
    clearBtn.disabled = !slot.text;
    actions.appendChild(clearBtn);

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "del";
    delBtn.textContent = "\u00d7";
    delBtn.dataset.action = "delete";
    actions.appendChild(delBtn);

    cell.appendChild(actions);
    return cell;
}

/* ============================================================
   Events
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
    } else if (action === "clear") {
        if (_slots[idx].text) {
            _pushTextHistory(_slots[idx], _slots[idx].text);
        }
        _slots[idx].text = "";
        _slots[idx]._lastCommitted = "";
        scheduleSync();
        render();
    } else if (action === "load") {
        _handleLoadTextFile(idx);
    } else if (action === "history") {
        _toggleHistoryPopover(cell, btn, idx);
    } else if (action === "add-lora") {
        _openLoraPicker(cell, idx);
    }
}

function onGridInput(ev) {
    const target = ev.target;
    const cell = target.closest(".tag-cell");
    if (!cell) return;
    const idx = parseInt(cell.dataset.index, 10);
    if (isNaN(idx) || idx < 0 || idx >= _slots.length) return;

    if (target.classList.contains("text-area")) {
        _slots[idx].text = target.value;
        scheduleSync();
    }
}

function onGridChange(ev) {
    const target = ev.target;
    if (!target.classList.contains("wire-select")) return;
    const cell = target.closest(".tag-cell");
    if (!cell) return;
    const idx = parseInt(cell.dataset.index, 10);
    if (isNaN(idx) || idx < 0 || idx >= _slots.length) return;

    const newTag = target.value;
    if (_slots[idx].tag === newTag) return;
    _slots[idx].tag = newTag;
    scheduleSync();
    render();
}

function onGridFocusOut(ev) {
    const target = ev.target;
    if (!target || !target.classList.contains("text-area")) return;
    const cell = target.closest(".tag-cell");
    if (!cell) return;
    const idx = parseInt(cell.dataset.index, 10);
    if (isNaN(idx) || idx < 0 || idx >= _slots.length) return;

    const slot = _slots[idx];
    if (slot.text !== slot._lastCommitted) {
        _pushTextHistory(slot, slot._lastCommitted);
        slot._lastCommitted = slot.text;
        scheduleSync();
        render();
    }
}

/* ============================================================
   LoRA picker
   ============================================================
   _replaceLoraInSlot takes the cell element directly rather than
   looking it up through an index array.  taggedloras' render() is a
   full innerHTML rebuild every time (no _cellEls diffing like
   taggedtexts has), so there is no cell cache to look up from —
   passing the cell around avoids the temptation and the bug class.

   Semantics: clicking a LoRA entry REPLACES the textarea content
   with that LoRA's name.
   ============================================================ */

function _replaceLoraInSlot(cell, index, name) {
    const slot = _slots[index];
    if (!slot) return;
    slot.text = name;
    scheduleSync();
    if (cell) {
        const ta = cell.querySelector(".text-area");
        if (ta) {
            ta.value = slot.text;
            ta.scrollTop = 0;
            ta.scrollLeft = 0;
        }
    }
    flashStatus("Set " + name, "ok");
}

function _openLoraPicker(cell, index) {
    /* Toggle: if a picker is already open on this cell, close it. */
    const existing = cell.querySelector(".tl-lora-popover");
    if (existing) {
        existing.remove();
        return;
    }
    document.querySelectorAll(".tl-lora-popover").forEach(p => p.remove());

    if (_loras.length === 0) {
        flashStatus(
            "No LoRAs available \u2014 click the LoRAs status above to retry",
            "warn",
        );
        return;
    }

    const pop = document.createElement("div");
    pop.className = "tl-lora-popover";

    const filterInput = document.createElement("input");
    filterInput.type = "text";
    filterInput.className = "tl-lora-filter";
    filterInput.placeholder = "filter\u2026";
    filterInput.autocomplete = "off";
    filterInput.spellcheck = false;
    pop.appendChild(filterInput);

    const listEl = document.createElement("div");
    listEl.className = "tl-lora-list";
    pop.appendChild(listEl);

    let visible = _loras.slice();

    function renderList() {
        listEl.innerHTML = "";
        if (visible.length === 0) {
            const empty = document.createElement("div");
            empty.className = "tl-lora-empty";
            empty.textContent = "no matches";
            listEl.appendChild(empty);
            return;
        }
        const toShow = visible.slice(0, LORA_LIST_LIMIT);
        for (const name of toShow) {
            const entry = document.createElement("button");
            entry.type = "button";
            entry.className = "tl-lora-entry";
            entry.textContent = name;
            entry.title = "Click to set textarea to this LoRA";
            entry.addEventListener("click", () => {
                _replaceLoraInSlot(cell, index, name);
                filterInput.focus();
            });
            listEl.appendChild(entry);
        }
        if (visible.length > LORA_LIST_LIMIT) {
            const more = document.createElement("div");
            more.className = "tl-lora-empty";
            more.textContent = "\u2026 " + (visible.length - LORA_LIST_LIMIT)
                + " more \u2014 refine the filter";
            listEl.appendChild(more);
        }
    }

    filterInput.addEventListener("input", () => {
        const q = filterInput.value.trim().toLowerCase();
        if (!q) visible = _loras.slice();
        else visible = _loras.filter(
            l => l.toLowerCase().indexOf(q) !== -1
        );
        renderList();
    });

    filterInput.addEventListener("keydown", (ev) => {
        if (ev.key === "Escape") {
            ev.preventDefault();
            closePopover();
        }
    });

    renderList();

    function closePopover() {
        pop.remove();
        document.removeEventListener("mousedown", onOutside, true);
        window.removeEventListener("scroll", onScroll, true);
        window.removeEventListener("resize", onScroll, true);
    }

    function onOutside(ev) {
        if (pop.contains(ev.target)) return;
        if (ev.target.closest
            && ev.target.closest('[data-action="add-lora"]')) {
            return;
        }
        closePopover();
    }

    function onScroll(ev) {
        const t = ev && ev.target;
        if (t && t.nodeType && pop.contains(t)) return;
        closePopover();
    }

    /* Measure BEFORE appendChild — the popover is a flex child of
       .tag-cell, so a static child would inflate the cell's height
       and skew cellRect.bottom.  Same fix as the history popover. */
    const cellRect = cell.getBoundingClientRect();

    cell.appendChild(pop);

    const maxPopH    = 340;
    const spaceBelow = window.innerHeight - cellRect.bottom - 8;
    const spaceAbove = cellRect.top - 8;
    const openBelow  = spaceBelow >= maxPopH
                       || spaceBelow >= spaceAbove;

    pop.style.position = "fixed";
    pop.style.width    = Math.max(cellRect.width, 280) + "px";
    pop.style.left     = cellRect.left  + "px";
    pop.style.zIndex   = "2147483000";

    if (openBelow) {
        pop.style.top       = (cellRect.bottom + 4) + "px";
        pop.style.bottom    = "auto";
        pop.style.maxHeight = Math.min(maxPopH, spaceBelow) + "px";
    } else {
        pop.style.top       = "auto";
        pop.style.bottom    = (window.innerHeight - cellRect.top + 4) + "px";
        pop.style.maxHeight = Math.min(maxPopH, spaceAbove) + "px";
    }

    setTimeout(() => filterInput.focus(), 0);

    setTimeout(() => {
        document.addEventListener("mousedown", onOutside, true);
        window.addEventListener("scroll", onScroll, true);
        window.addEventListener("resize", onScroll, true);
    }, 0);
}

/* ============================================================
   History popover (unchanged)
   ============================================================ */

function _toggleHistoryPopover(cell, histBtn, index) {
    const existing = cell.querySelector(".tl-hist-popover");
    if (existing) {
        existing.remove();
        cell.classList.remove("has-popover");
        return;
    }
    document.querySelectorAll(".tl-hist-popover").forEach(p => p.remove());
    document.querySelectorAll(".tag-cell.has-popover")
        .forEach(c => c.classList.remove("has-popover"));

    const slot = _slots[index];
    if (!slot.history || slot.history.length === 0) return;

    const pop = document.createElement("div");
    pop.className = "tl-hist-popover";

    function closePopover() {
        pop.remove();
        cell.classList.remove("has-popover");
        document.removeEventListener("mousedown", onOutside, true);
        window.removeEventListener("scroll", onScroll, true);
        window.removeEventListener("resize", onScroll, true);
    }

    function onOutside(ev) {
        if (pop.contains(ev.target)) return;
        if (ev.target.closest
            && ev.target.closest(".hist-btn") === histBtn) {
            return;
        }
        closePopover();
    }

    function onScroll(ev) {
        const t = ev && ev.target;
        if (t && t.nodeType && pop.contains(t)) return;
        closePopover();
    }

    slot.history.forEach((item, i) => {
        const entry = document.createElement("button");
        entry.type = "button";
        entry.className = "tl-hist-entry";

        const preview = document.createElement("div");
        preview.className = "tl-hist-preview";
        const text = item.text || "";
        const truncated = text.length > 200
            ? text.slice(0, 200) + "\u2026"
            : text;
        preview.textContent = truncated;
        entry.appendChild(preview);

        entry.title = "Click to restore";

        entry.addEventListener("click", () => {
            closePopover();
            _restoreFromHistory(index, i);
        });
        pop.appendChild(entry);
    });

    const cellRect = cell.getBoundingClientRect();

    cell.appendChild(pop);
    cell.classList.add("has-popover");

    const maxPopH    = 340;
    const spaceBelow = window.innerHeight - cellRect.bottom - 8;
    const spaceAbove = cellRect.top - 8;
    const openBelow  = spaceBelow >= maxPopH
                       || spaceBelow >= spaceAbove;

    pop.style.position = "fixed";
    pop.style.width    = Math.max(cellRect.width, 320) + "px";
    pop.style.left     = cellRect.left  + "px";
    pop.style.zIndex   = "2147483000";

    if (openBelow) {
        pop.style.top       = (cellRect.bottom + 4) + "px";
        pop.style.bottom    = "auto";
        pop.style.maxHeight = Math.min(maxPopH, spaceBelow) + "px";
    } else {
        pop.style.top       = "auto";
        pop.style.bottom    = (window.innerHeight - cellRect.top + 4) + "px";
        pop.style.maxHeight = Math.min(maxPopH, spaceAbove) + "px";
    }

    setTimeout(() => {
        document.addEventListener("mousedown", onOutside, true);
        window.addEventListener("scroll", onScroll, true);
        window.addEventListener("resize", onScroll, true);
    }, 0);
}

async function _restoreFromHistory(index, histIdx) {
    const slot = _slots[index];
    if (!slot || !slot.history || histIdx < 0
        || histIdx >= slot.history.length) return;
    const entry = slot.history[histIdx];

    slot.history.splice(histIdx, 1);
    if (slot.text) _pushTextHistory(slot, slot.text);
    slot.text = entry.text || "";
    slot._lastCommitted = slot.text;
    scheduleSync();
    render();
    flashStatus("Restored from history", "ok");
}

/* ============================================================
   Upload — file picker, file drop, copy from slot
   ============================================================ */

function _loadTextIntoSlot(index, text, source) {
    const slot = _slots[index];
    if (!slot) return;
    if (slot.text) {
        _pushTextHistory(slot, slot.text);
    }
    slot.text = text;
    slot._lastCommitted = text;
    scheduleSync();
    render();
    flashStatus(
        "Loaded text from " + (source || "unknown")
        + " (" + text.length + " chars)",
        "ok",
    );
}

function _handleLoadTextFile(index) {
    const fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.accept = ".txt,text/plain";
    fileInput.addEventListener("change", async () => {
        const file = fileInput.files && fileInput.files[0];
        if (!file) return;
        try {
            const text = await file.text();
            _loadTextIntoSlot(index, text, file.name);
        } catch (e) {
            flashStatus(
                "Load failed: " + (e && e.message || e), "bad",
            );
        }
    });
    fileInput.click();
}

function _copyTextToSlot(srcIdx, dstIdx) {
    const src = _slots[srcIdx];
    const dst = _slots[dstIdx];
    if (!src || !dst) return;
    if (dst.text) _pushTextHistory(dst, dst.text);
    dst.text = src.text || "";
    dst._lastCommitted = dst.text;
    scheduleSync();
    render();
    flashStatus(
        "Copied text from slot " + (srcIdx + 1) + " to slot "
        + (dstIdx + 1),
        "ok",
    );
}

/* ============================================================
   Drag-and-drop
   ============================================================ */

function _installDropTargets() {
    document.addEventListener("dragover", _onDragOver, false);
    document.addEventListener("drop",     _onDrop,     false);
}

function _setDragHighlight(cell) {
    if (_dragHighlightedCell === cell) return;
    if (_dragHighlightedCell) {
        _dragHighlightedCell.classList.remove("drag-over");
    }
    _dragHighlightedCell = cell;
    if (cell) cell.classList.add("drag-over");
}

function _dragKind(ev) {
    const dt = ev.dataTransfer;
    if (!dt) return "none";
    const types = dt.types;
    if (!types || types.length === 0) return "none";
    for (let i = 0; i < types.length; i++) {
        const t = types[i];
        if (t === "application/x-tagged-lora-slot") return "internal";
        if (t === "Files") return "file";
        if (t === "text/plain") return "text";
    }
    return "none";
}

function _onDragOver(ev) {
    const kind = _dragKind(ev);
    if (kind === "none") {
        _setDragHighlight(null);
        return;
    }

    const cell = ev.target && ev.target.closest
        ? ev.target.closest(".tag-cell")
        : null;

    if (!cell) {
        _setDragHighlight(null);
        return;
    }

    ev.preventDefault();
    if (ev.dataTransfer) ev.dataTransfer.dropEffect = "copy";
    _setDragHighlight(cell);
}

async function _onDrop(ev) {
    const kind = _dragKind(ev);
    if (kind === "none") return;

    ev.preventDefault();
    const cell = ev.target && ev.target.closest
        ? ev.target.closest(".tag-cell")
        : null;
    _setDragHighlight(null);
    if (!cell) return;

    const idx = parseInt(cell.dataset.index, 10);
    if (isNaN(idx) || idx < 0 || idx >= _slots.length) return;

    if (kind === "internal") {
        const raw = ev.dataTransfer.getData(
            "application/x-tagged-lora-slot",
        );
        let payload;
        try { payload = JSON.parse(raw); } catch (_) { return; }
        const srcIdx = payload.src;
        if (srcIdx === idx) return;
        if (srcIdx < 0 || srcIdx >= _slots.length) return;
        _copyTextToSlot(srcIdx, idx);
        return;
    }

    if (kind === "file") {
        const file = ev.dataTransfer.files && ev.dataTransfer.files[0];
        if (!file) return;
        const isText = file.type.startsWith("text/")
            || file.name.toLowerCase().endsWith(".txt");
        if (!isText) {
            flashStatus(
                "Not a text file: " + file.name
                + " (" + (file.type || "unknown") + ")",
                "warn",
            );
            return;
        }
        try {
            const text = await file.text();
            _loadTextIntoSlot(idx, text, file.name);
        } catch (e) {
            flashStatus(
                "Drop read failed: " + (e && e.message || e), "bad",
            );
        }
        return;
    }

    if (kind === "text") {
        const text = ev.dataTransfer.getData("text/plain");
        if (text) {
            _loadTextIntoSlot(idx, text, "dropped text");
        }
        return;
    }
}
"""