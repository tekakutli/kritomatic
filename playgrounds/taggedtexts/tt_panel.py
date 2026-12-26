"""Panel logic for the taggedtexts playground."""

TT_PANEL_JS = r"""
import {
    fetchState, setState, saveState, exportState, loadState,
    loadStateFromJson, version, newState,
} from "./tt_client.js";
import { flashStatus } from "./pgkit/panel_core.js";

const SYNC_DEBOUNCE_MS   = 250;
const VERSION_POLL_MS    = 2000;
const DEFAULT_TAG_PREFIX = "slot_";
const HISTORY_MAX        = 12;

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

/* Cells already in the grid, parallel to `_slots`. */
let _cellEls = [];

/* ============================================================
   Install
   ============================================================ */

export async function installPanel() {
    document.getElementById("ttRefreshBtn")
        .addEventListener("click", refreshFromServer);
    document.getElementById("ttNewStateBtn")
        .addEventListener("click", newStateAction);
    document.getElementById("ttSaveBtn")
        .addEventListener("click", saveStateAction);
    document.getElementById("ttLoadBtn")
        .addEventListener("click", loadStateAction);
    document.getElementById("ttSaveFileBtn")
        .addEventListener("click", saveStateToFileAction);
    document.getElementById("ttLoadFileBtn")
        .addEventListener("click", loadStateFromFileAction);

    const grid = document.getElementById("ttGrid");
    grid.addEventListener("click",  onGridClick);
    grid.addEventListener("input",  onGridInput);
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
        const data = await fetchState();
        if (!data || !data.success) {
            flashStatus(
                "Refresh failed: "
                + ((data && data.message) || "unknown"),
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
        flashStatus(
            "Refresh failed: " + (e && e.message || e),
            "bad",
        );
    } finally {
        _refreshInProgress = false;
    }
}

/* ============================================================
   Version polling — auto-refresh on external state changes
   ============================================================
   Same guard rail as taggedimages: skip the poll when a sync is
   pending, a save/load/new-state is in flight, or the user is
   mid-edit in a textarea.  The mid-edit guard is essential for
   text — a refresh arriving while the user is typing would
   silently discard their unsaved keystrokes.
   ============================================================ */

function _isEditingTextarea() {
    const el = document.activeElement;
    if (!el) return false;
    if (el.tagName !== "TEXTAREA") return false;
    return el.closest(".tag-cell") !== null;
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
    if (_isEditingTextarea()) return;
    if (_snapshotJson() !== _lastSyncedJson) return;
    if (document.querySelector(".tt-hist-popover")) return;

    try {
        const resp = await version();
        if (!resp || !resp.success) return;
        if (resp.version && resp.version !== _version) {
            await refreshFromServer();
        }
    } catch (_) {}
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
            try { console.log("[tt] saved to", resp.path); } catch (_) {}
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
        const filename = resp.filename || "taggedtexts_state.json";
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
   ============================================================
   `_pushTextHistory(slot, text)` — dedupe by content, prepend,
   cap at HISTORY_MAX.  Skips empty strings (an empty text is not a
   meaningful history entry).

   `_slotSig(slot)` — for render diffing.  A slot's signature
   captures everything about it that affects its cell's DOM:
     · tag
     · text (full content)
     · history length
     · first history entry (defensive — could change without length
       changing if we ever add reordering)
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

function _slotSig(slot) {
    const hist = slot.history || [];
    return [
        slot.tag || "",
        slot.text || "",
        hist.length,
        hist.length > 0 ? hist[0].text : "",
    ].join("\u0001");
}

/* ============================================================
   Rendering — diff-based
   ============================================================ */

function render() {
    const grid = document.getElementById("ttGrid");
    if (!grid) return;

    const warnEl = document.getElementById("ttWarn");
    if (warnEl) {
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

    while (_cellEls.length > _slots.length) {
        const old = _cellEls.pop();
        if (old && old.parentNode) old.parentNode.removeChild(old);
    }
    while (_cellEls.length < _slots.length) {
        _cellEls.push(null);
    }

    let addBtn = grid.querySelector(".tag-add");
    if (!addBtn) {
        addBtn = document.createElement("button");
        addBtn.type = "button";
        addBtn.className = "tag-add";
        addBtn.textContent = "+ Add slot";
        addBtn.addEventListener("click", () => {
            _slots.push({
                tag: DEFAULT_TAG_PREFIX + (_slots.length + 1),
                text: "",
                history: [],
                _lastCommitted: "",
            });
            scheduleSync();
            render();
        });
        grid.appendChild(addBtn);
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
            grid.insertBefore(fresh, addBtn);
        }
        _cellEls[i] = fresh;
    });

    if (addBtn !== grid.lastElementChild) {
        grid.appendChild(addBtn);
    }
}

function makeCell(slot, index) {
    const cell = document.createElement("div");
    cell.className = "tag-cell";
    cell.dataset.index = String(index);

    const tagRow = document.createElement("div");
    tagRow.className = "tag-row";

    const grip = document.createElement("div");
    grip.className = "drag-grip";
    grip.textContent = "\u283f";
    grip.draggable = true;
    grip.title = "Drag to copy text to another slot";
    grip.addEventListener("dragstart", (ev) => {
        const payload = JSON.stringify({ src: index });
        ev.dataTransfer.setData(
            "application/x-tagged-text-slot", payload,
        );
        ev.dataTransfer.effectAllowed = "copy";
        cell.classList.add("drag-source");
    });
    grip.addEventListener("dragend", () => {
        document.querySelectorAll(".tag-cell.drag-source")
            .forEach(c => c.classList.remove("drag-source"));
    });
    tagRow.appendChild(grip);

    const input = document.createElement("input");
    input.type = "text";
    input.className = "tag-input";
    input.placeholder = "tag";
    input.value = slot.tag;
    input.dataset.action = "rename";
    tagRow.appendChild(input);
    cell.appendChild(tagRow);

    const ta = document.createElement("textarea");
    ta.className = "text-area";
    ta.placeholder = "type or drop text";
    ta.value = slot.text;
    ta.spellcheck = false;
    ta.dataset.action = "edit";
    cell.appendChild(ta);

    const actions = document.createElement("div");
    actions.className = "row-actions";

    const loadBtn = document.createElement("button");
    loadBtn.type = "button";
    loadBtn.textContent = "Load .txt";
    loadBtn.dataset.action = "load";
    actions.appendChild(loadBtn);

    const histBtn = document.createElement("button");
    histBtn.type = "button";
    histBtn.className = "hist-btn";
    histBtn.textContent = "history";
    const hasHist = (slot.history && slot.history.length > 0);
    histBtn.disabled = !hasHist;
    histBtn.title = hasHist
        ? "History \u2014 previous texts for this slot"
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
   Clicks / text edits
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
    }
}

function onGridInput(ev) {
    const target = ev.target;
    const cell = target.closest(".tag-cell");
    if (!cell) return;
    const idx = parseInt(cell.dataset.index, 10);
    if (isNaN(idx) || idx < 0 || idx >= _slots.length) return;

    if (target.classList.contains("tag-input")) {
        _slots[idx].tag = target.value;
        scheduleSync();
    } else if (target.classList.contains("text-area")) {
        _slots[idx].text = target.value;
        scheduleSync();
    }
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
        // Rebuild just this cell so the history button's enabled
        // state and title reflect the newly-added entry.  The
        // textarea's value is already in slot.text — the rebuilt
        // textarea will carry it as its default value.
        render();
    }
}

/* ============================================================
   History popover
   ============================================================ */

function _toggleHistoryPopover(cell, histBtn, index) {
    const existing = cell.querySelector(".tt-hist-popover");
    if (existing) {
        existing.remove();
        cell.classList.remove("has-popover");
        return;
    }
    document.querySelectorAll(".tt-hist-popover").forEach(p => p.remove());
    document.querySelectorAll(".tag-cell.has-popover")
        .forEach(c => c.classList.remove("has-popover"));

    const slot = _slots[index];
    if (!slot.history || slot.history.length === 0) return;

    const pop = document.createElement("div");
    pop.className = "tt-hist-popover";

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
        // Ignore scroll events that originate inside the popover
        // itself.  Without this guard, dragging the popover's own
        // scrollbar (or wheeling over the entries) fires a scroll
        // event which this capture-phase listener sees first, and
        // closes the popover instantly.
        //
        // The guard also has to be safe for the shared `resize`
        // listener below: on resize, ev.target is `window`, which
        // is not a Node, so `pop.contains(window)` would throw.
        // Checking `t.nodeType` filters that out.
        const t = ev && ev.target;
        if (t && t.nodeType && pop.contains(t)) return;
        closePopover();
    }

    slot.history.forEach((item, i) => {
        const entry = document.createElement("button");
        entry.type = "button";
        entry.className = "tt-hist-entry";

        const preview = document.createElement("div");
        preview.className = "tt-hist-preview";
        const text = item.text || "";
        const truncated = text.length > 200
            ? text.slice(0, 200) + "\u2026"
            : text;
        preview.textContent = truncated;
        entry.appendChild(preview);

        if (text.length > 200) {
            entry.title = "Click to restore full text";
        } else {
            entry.title = "Click to restore";
        }

        entry.addEventListener("click", () => {
            closePopover();
            _restoreFromHistory(index, i);
        });
        pop.appendChild(entry);
    });

    // Measure BEFORE appendChild — the popover is a flex child of
    // .tag-cell, so a static child inflates the cell's height.  See
    // taggedimages' _toggleHistoryPopover for the same fix.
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
        if (t === "application/x-tagged-text-slot") return "internal";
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
            "application/x-tagged-text-slot",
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