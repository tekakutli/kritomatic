"""Grid rendering, event handling, and state sync."""

TG_PANEL_JS = r"""
import {
    fetchState, setState, uploadImage, fetchImageByHash,
    saveState, exportState, loadState, loadStateFromJson, newState,
} from "./tg_client.js";
import { flashStatus } from "./pgkit/panel_core.js";

const SYNC_DEBOUNCE_MS   = 250;
const DEFAULT_TAG_PREFIX = "slot_";
const HISTORY_MAX        = 12;

/* Version-poll interval.  A ComfyUI sink push (TaggedImageSink) can
   land any time; without polling, the browser stays stale until the
   user clicks Refresh state — looks like "the push failed" even
   though the server has the new slot.  2 s is the sweet spot: low
   enough to feel responsive when a workflow finishes, high enough
   not to hammer the server with a request per animation frame. */
const VERSION_POLL_MS    = 2000;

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

/* History thumbnail cache: hash -> dataUrl string, or null for
   "server no longer has these bytes".  Populated on first view. */
let _historyCache = {};

/* Cells already in the grid, parallel to `_slots`.  Used by render()
   to avoid rebuilding DOM that hasn't changed. */
let _cellEls = [];

/* ============================================================
   Install
   ============================================================ */

export async function installPanel() {
    document.getElementById("tgRefreshBtn")
        .addEventListener("click", refreshFromServer);
    document.getElementById("tgNewStateBtn")
        .addEventListener("click", newStateAction);
    document.getElementById("tgSaveBtn")
        .addEventListener("click", saveStateAction);
    document.getElementById("tgLoadBtn")
        .addEventListener("click", loadStateAction);
    document.getElementById("tgSaveFileBtn")
        .addEventListener("click", saveStateToFileAction);
    document.getElementById("tgLoadFileBtn")
        .addEventListener("click", loadStateFromFileAction);

    const grid = document.getElementById("tgGrid");
    grid.addEventListener("click",  onGridClick);
    grid.addEventListener("input",  onGridInput);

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
        image: s.image ? {
            hash:    s.image.hash,
            width:   s.image.width   || 0,
            height:  s.image.height  || 0,
            dataUrl: s.image.dataUrl || null,
        } : null,
        history: (s.history || []).map(h => ({
            hash:   h.hash,
            width:  h.width  || 0,
            height: h.height || 0,
        })),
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
   The ComfyUI TaggedImageSink node pushes to the playground from
   outside this browser tab.  Without polling, the browser doesn't
   know about those pushes until the user clicks Refresh state —
   the server has the new slot but the grid never shows it, which
   looks exactly like "the push failed".

   Every VERSION_POLL_MS we POST /version (cheap — one locked read
   on the server, returns the same SHA the browser already stores
   in `_version`).  A mismatch means something changed externally;
   we call refreshFromServer() to fetch the full state.

   Safety guards — skip the poll when:

     · A save / export / load / new-state is in progress.  Those
       operations own the state mutation; polling mid-flight would
       compete.

     · A refresh is already in progress.  No point stacking a
       second fetch on top of one that's about to complete.

     · A sync is pending (_syncTimer set).  The user's debounced
       local edit hasn't committed yet; the server still has the
       old value.  Refreshing now would clobber the edit with
       the stale server state.

     · Unsaved local edits (_snapshotJson() !== _lastSyncedJson).
       Same reason, more generally.  This is THE guard that keeps
       typing in a tag field from being overwritten.  Once the
       debounced sync completes, this guard clears and polling
       resumes on the next tick.

     · A history popover is open.  A refresh would tear down the
       open popover (grid rebuild) — harmless but jarring.  Wait
       for the next tick; user typically closes popovers quickly.

     · The tab is hidden.  Nothing to update — resume on the next
       visible tick.

   The tradeoff: an external push arriving during a typing session
   won't be seen until the typing+sync finishes.  That's the right
   call — the user's in-flight edit is worth more than showing the
   push 200ms earlier.
   ============================================================ */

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
    if (_snapshotJson() !== _lastSyncedJson) return;
    if (document.querySelector(".hist-popover")) return;

    try {
        const res = await fetch("/version", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: "{}",
        });
        if (!res.ok) return;
        const data = await res.json();
        if (!data || !data.success) return;
        if (data.version && data.version !== _version) {
            await refreshFromServer();
        }
    } catch (_) {
        /* network hiccup — poll again next tick */
    }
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
        _historyCache = {};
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
            try { console.log("[tg] saved to", resp.path); } catch (_) {}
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
        const filename = resp.filename || "taggedimages_state.json";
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
            + " (" + resp.slot_count + " slot(s), "
            + resp.image_count + " image(s))",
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
        + "This replaces the current slots (including their images "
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
            + "This replaces the current slots (including their images "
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
        image: s.image ? {
            hash:   s.image.hash,
            width:  s.image.width,
            height: s.image.height,
        } : null,
        history: (s.history || []).map(h => ({
            hash:   h.hash,
            width:  h.width,
            height: h.height,
        })),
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

function _pushHistory(slot, img) {
    if (!img || !img.hash) return;

    if (img.dataUrl && !(img.hash in _historyCache)) {
        _historyCache[img.hash] = img.dataUrl;
    }

    slot.history = slot.history || [];
    slot.history = slot.history.filter(h => h.hash !== img.hash);
    slot.history.unshift({
        hash:   img.hash,
        width:  img.width,
        height: img.height,
    });
    if (slot.history.length > HISTORY_MAX) {
        slot.history.length = HISTORY_MAX;
    }
}

async function _ensureHistoryThumb(hash) {
    if (hash in _historyCache) return _historyCache[hash];
    try {
        const resp = await fetchImageByHash(hash);
        if (!resp || !resp.success) {
            _historyCache[hash] = null;
            return null;
        }
        const url = "data:image/png;base64," + resp.b64;
        _historyCache[hash] = url;
        return url;
    } catch (_) {
        _historyCache[hash] = null;
        return null;
    }
}

async function _restoreFromHistory(index, histIdx) {
    const slot = _slots[index];
    if (!slot || !slot.history || histIdx < 0
        || histIdx >= slot.history.length) return;
    const entry = slot.history[histIdx];

    const dataUrl = await _ensureHistoryThumb(entry.hash);
    if (!dataUrl) {
        flashStatus(
            "This image is no longer cached (server restarted?).  "
            + "Re-upload it.",
            "warn",
        );
        return;
    }

    slot.history.splice(histIdx, 1);
    if (slot.image) _pushHistory(slot, slot.image);
    slot.image = {
        hash:    entry.hash,
        width:   entry.width,
        height:  entry.height,
        dataUrl: dataUrl,
    };
    scheduleSync();
    render();
    flashStatus("Restored from history", "ok");
}

/* ============================================================
   Slot signature for render diffing
   ============================================================ */

function _slotSig(slot) {
    const img  = slot.image;
    const hist = slot.history || [];
    return [
        slot.tag || "",
        img ? img.hash : "",
        img ? (img.dataUrl ? "u" : "n") : "-",
        hist.length,
        hist.length > 0 ? hist[0].hash : "",
    ].join("|");
}

/* ============================================================
   Rendering — diff-based
   ============================================================ */

function render() {
    const grid = document.getElementById("tgGrid");
    if (!grid) return;

    const warnEl = document.getElementById("tgWarn");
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
                image: null,
                history: [],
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

    const wrap = document.createElement("div");
    wrap.className = "thumb-wrap";
    if (slot.image && slot.image.dataUrl) {
        const img = document.createElement("img");
        img.src = slot.image.dataUrl;
        img.alt = slot.tag || "(untagged)";
        img.draggable = true;
        img.addEventListener("dragstart", (ev) => {
            const payload = JSON.stringify({ src: index });
            ev.dataTransfer.setData("application/x-tagged-image", payload);
            ev.dataTransfer.effectAllowed = "copy";
            cell.classList.add("drag-source");
        });
        img.addEventListener("dragend", () => {
            document.querySelectorAll(".tag-cell.drag-source")
                .forEach(c => c.classList.remove("drag-source"));
        });
        wrap.appendChild(img);
    } else if (slot.image) {
        const ph = document.createElement("div");
        ph.className = "placeholder";
        ph.textContent = "(image lost on restart \u2014 re-upload)";
        wrap.appendChild(ph);
    } else {
        const ph = document.createElement("div");
        ph.className = "placeholder";
        ph.textContent = "drop an image here";
        wrap.appendChild(ph);
    }
    cell.appendChild(wrap);

    const input = document.createElement("input");
    input.type = "text";
    input.className = "tag-input";
    input.placeholder = "tag";
    input.value = slot.tag;
    input.dataset.action = "rename";
    cell.appendChild(input);

    const actions = document.createElement("div");
    actions.className = "row-actions";

    const loadBtn = document.createElement("button");
    loadBtn.type = "button";
    loadBtn.textContent = "Load image";
    loadBtn.dataset.action = "load";
    actions.appendChild(loadBtn);

    const histBtn = document.createElement("button");
    histBtn.type = "button";
    histBtn.className = "hist-btn";
    histBtn.textContent = "history";
    const hasHist = (slot.history && slot.history.length > 0);
    histBtn.disabled = !hasHist;
    histBtn.title = hasHist
        ? "History \u2014 previous images for this slot"
        : "No history yet";
    histBtn.dataset.action = "history";
    actions.appendChild(histBtn);

    const clearBtn = document.createElement("button");
    clearBtn.type = "button";
    clearBtn.textContent = "Clear";
    clearBtn.dataset.action = "clear";
    clearBtn.disabled = !slot.image;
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
        if (_slots[idx].image) {
            _pushHistory(_slots[idx], _slots[idx].image);
        }
        _slots[idx].image = null;
        scheduleSync();
        render();
    } else if (action === "load") {
        _handleLoadImage(idx);
    } else if (action === "history") {
        _toggleHistoryPopover(cell, btn, idx);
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

/* ============================================================
   History popover
   ============================================================ */

function _toggleHistoryPopover(cell, histBtn, index) {
    const existing = cell.querySelector(".hist-popover");
    if (existing) {
        existing.remove();
        cell.classList.remove("has-popover");
        return;
    }
    document.querySelectorAll(".hist-popover").forEach(p => p.remove());
    document.querySelectorAll(".tag-cell.has-popover")
        .forEach(c => c.classList.remove("has-popover"));

    const slot = _slots[index];
    if (!slot.history || slot.history.length === 0) return;

    const pop = document.createElement("div");
    pop.className = "hist-popover";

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
        // scrollbar (or wheeling over the thumbnails) fires a scroll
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
        const thumb = document.createElement("button");
        thumb.type = "button";
        thumb.className = "hist-thumb";
        thumb.title = "Restore this image";

        const cached = _historyCache[item.hash];
        if (cached === undefined) {
            const ph = document.createElement("div");
            ph.className = "placeholder";
            ph.textContent = "\u2026";
            thumb.appendChild(ph);
            _ensureHistoryThumb(item.hash).then(url => {
                thumb.innerHTML = "";
                if (url) {
                    const im = document.createElement("img");
                    im.src = url;
                    im.alt = "";
                    thumb.appendChild(im);
                } else {
                    thumb.classList.add("missing");
                    const p = document.createElement("div");
                    p.className = "placeholder";
                    p.textContent = "lost";
                    thumb.appendChild(p);
                }
            });
        } else if (cached) {
            const im = document.createElement("img");
            im.src = cached;
            im.alt = "";
            thumb.appendChild(im);
        } else {
            thumb.classList.add("missing");
            const p = document.createElement("div");
            p.className = "placeholder";
            p.textContent = "lost";
            thumb.appendChild(p);
        }

        thumb.addEventListener("click", () => {
            closePopover();
            _restoreFromHistory(index, i);
        });
        pop.appendChild(thumb);
    });

    const cellRect = cell.getBoundingClientRect();

    cell.appendChild(pop);
    cell.classList.add("has-popover");

    const maxPopH    = 220;
    const spaceBelow = window.innerHeight - cellRect.bottom - 8;
    const spaceAbove = cellRect.top - 8;
    const openBelow  = spaceBelow >= maxPopH
                       || spaceBelow >= spaceAbove;

    pop.style.position = "fixed";
    pop.style.width    = cellRect.width + "px";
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

/* ============================================================
   Upload — shared by button, file drop, and copy-from-slot
   ============================================================ */

function _readFileAsDataURL(file) {
    return new Promise((resolve, reject) => {
        const r = new FileReader();
        r.onload  = () => resolve(r.result);
        r.onerror = () => reject(r.error || new Error("read failed"));
        r.readAsDataURL(file);
    });
}

async function _uploadFileToSlot(index, file) {
    flashStatus("Uploading " + file.name + "\u2026", "");
    try {
        const dataUrl = await _readFileAsDataURL(file);
        const b64 = String(dataUrl).replace(
            /^data:image\/[a-zA-Z0-9.+-]+;base64,/, ""
        );
        const resp = await uploadImage(b64);
        if (!resp.success) {
            flashStatus(
                "Upload failed: " + (resp.message || "?"), "bad",
            );
            return;
        }
        const slot = _slots[index];
        if (slot.image) _pushHistory(slot, slot.image);
        slot.image = {
            hash:    resp.hash,
            width:   resp.width,
            height:  resp.height,
            dataUrl: dataUrl,
        };
        scheduleSync();
        render();
        flashStatus(
            "Uploaded " + file.name
            + " (" + resp.width + "\u00d7" + resp.height + ")",
            "ok",
        );
    } catch (e) {
        flashStatus("Upload failed: " + (e && e.message || e), "bad");
    }
}

function _handleLoadImage(index) {
    const fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.accept = "image/*";
    fileInput.addEventListener("change", async () => {
        const file = fileInput.files && fileInput.files[0];
        if (!file) return;
        await _uploadFileToSlot(index, file);
    });
    fileInput.click();
}

function _copyImageToSlot(srcIdx, dstIdx) {
    const src = _slots[srcIdx];
    const dst = _slots[dstIdx];
    if (!src || !dst || !src.image) return;
    if (dst.image) _pushHistory(dst, dst.image);
    dst.image = {
        hash:    src.image.hash,
        width:   src.image.width,
        height:  src.image.height,
        dataUrl: src.image.dataUrl,
    };
    scheduleSync();
    render();
    flashStatus(
        "Copied image from slot " + (srcIdx + 1) + " to slot "
        + (dstIdx + 1),
        "ok",
    );
}

/* ============================================================
   Drag-and-drop — two kinds of drag, one set of listeners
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
        if (t === "application/x-tagged-image") return "internal";
        if (t === "Files") return "file";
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

    if (kind === "internal") {
        const raw = ev.dataTransfer.getData("application/x-tagged-image");
        let payload;
        try { payload = JSON.parse(raw); } catch (_) { return; }
        const srcIdx = payload.src;
        const dstIdx = parseInt(cell.dataset.index, 10);
        if (isNaN(dstIdx)) return;
        if (srcIdx === dstIdx) return;
        if (srcIdx < 0 || srcIdx >= _slots.length) return;
        if (dstIdx < 0 || dstIdx >= _slots.length) return;
        _copyImageToSlot(srcIdx, dstIdx);
        return;
    }

    const file = ev.dataTransfer.files && ev.dataTransfer.files[0];
    if (!file) return;
    if (file.type && !file.type.startsWith("image/")) {
        flashStatus(
            "Not an image: " + file.name + " (" + file.type + ")",
            "warn",
        );
        return;
    }
    const idx = parseInt(cell.dataset.index, 10);
    if (isNaN(idx) || idx < 0 || idx >= _slots.length) return;
    await _uploadFileToSlot(idx, file);
}
"""