"""Grid rendering, event handling, and state sync."""

TG_PANEL_JS = r"""
import {
    fetchState, setState, uploadImage, fetchImageByHash,
} from "./tg_client.js";
import { flashStatus } from "./pgkit/panel_core.js";

const SYNC_DEBOUNCE_MS   = 250;
const DEFAULT_TAG_PREFIX = "slot_";
const HISTORY_MAX        = 12;

let _slots               = [];
let _recentMissing       = [];
let _version             = "";
let _syncTimer           = null;
let _lastSyncedJson      = "";
let _dragHighlightedCell = null;

/* History thumbnail cache: hash -> dataUrl string, or null for
   "server no longer has these bytes".  Populated on first view. */
let _historyCache = {};

/* ============================================================
   Install
   ============================================================ */

export async function installPanel() {
    document.getElementById("tgRefreshBtn")
        .addEventListener("click", refreshFromServer);

    const grid = document.getElementById("tgGrid");
    grid.addEventListener("click",  onGridClick);
    grid.addEventListener("input",  onGridInput);

    _installDropTargets();

    await refreshFromServer();
}

/* ============================================================
   Server → local
   ============================================================ */

async function refreshFromServer() {
    flashStatus("Refreshing\u2026", "");
    const data = await fetchState();
    if (!data || !data.success) {
        flashStatus(
            "Refresh failed: " + ((data && data.message) || "unknown"),
            "bad",
        );
        return;
    }

    _slots = (data.slots || []).map(s => ({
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
    _recentMissing = data.recent_missing || [];
    _version       = data.version || "";
    _lastSyncedJson = _snapshotJson();

    render();
    flashStatus("Loaded " + _slots.length + " slot(s)", "ok");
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
   Rendering
   ============================================================ */

function render() {
    const grid = document.getElementById("tgGrid");
    if (!grid) return;
    grid.innerHTML = "";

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

    _slots.forEach((slot, i) => grid.appendChild(makeCell(slot, i)));

    const add = document.createElement("button");
    add.type = "button";
    add.className = "tag-add";
    add.textContent = "+ Add slot";
    add.addEventListener("click", () => {
        _slots.push({
            tag: DEFAULT_TAG_PREFIX + (_slots.length + 1),
            image: null,
            history: [],
        });
        scheduleSync();
        render();
    });
    grid.appendChild(add);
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
   ============================================================
   The popover is position:fixed so it escapes the panel-body's
   overflow:auto clipping.  Position, size, and visibility are all
   computed at open time from the CELL's own bounding rect.

   CRITICAL ORDERING: the cell's rect must be measured BEFORE the
   popover is appended.  `.tag-cell` is display:flex (column), so a
   `position: static` child inflates the cell's height by its own
   size — including the popover we just created.  If we appended
   first and measured second, `cellRect.bottom` would point at the
   POPOVER's bottom, not the cell's, and `top = cellRect.bottom + 4`
   would park the popover far below where it belongs — with the gap
   growing as the popover's content grows.  Measuring first, then
   appending + applying `position: fixed` (which takes the popover
   out of the cell's flex flow), keeps the position correct.

   Preference is to open below the cell; if there is not enough
   viewport space below (or more above), the popover flips to open
   above.  max-height is capped to the available space on whichever
   side it opens.

   Fixed coordinates go stale on scroll or resize, so the popover
   closes on either.  Clicking outside also closes it.  Clicking the
   hist-btn itself is treated as a toggle: the outside-mousedown
   handler ignores hist-btn clicks, and the grid-click handler then
   toggles the popover off.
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

    function onScroll() {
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

    // ---- position: fixed, viewport-relative ----
    // See the docstring above: the cell's rect MUST be captured
    // BEFORE the popover is appended, or the popover's own height
    // inflates the cell and pushes cellRect.bottom far down.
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
   ============================================================
   Two drags land on the same cells:

     · External file drag (OS file manager): dataTransfer.types
       contains "Files".  On drop we read dataTransfer.files[0]
       and upload it via /upload_image.

     · Internal image drag: click-and-drag the <img> in a filled
       cell.  dragstart sets a custom MIME
       "application/x-tagged-image" carrying the source slot index.
       On drop we copy that image (hash + dims) into the target
       slot, pushing the target's previous image into its history.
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
    const types = Array.from(dt.types || []);
    if (types.includes("application/x-tagged-image")) return "internal";
    if (types.includes("Files")) return "file";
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