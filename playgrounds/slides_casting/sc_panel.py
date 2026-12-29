"""
sc_panel.py — grid rendering, filter, event handling, boot-from-cache,
and slide selection.
"""

SC_PANEL_JS = r"""
import { scanDirectory, scanDirectoryCacheOnly } from "./sc_client.js";
import { renderSlotCanvas } from "./sc_view.js";
import { selectSlot, clearSelectedSlot, getSelectedSlot } from "./sc_canvas.js";
import { sourceState } from "./sc_source.js";
import { flashStatus } from "./pgkit/panel_core.js";

let _slots          = [];
let _filterText     = "";
let _scanInProgress = false;
let _genInProgress  = false;
let _cellEls        = [];
let _selectedPath   = "";

export async function installPanel() {
    const scanBtn = document.getElementById("scScanBtn");
    if (scanBtn) scanBtn.addEventListener("click", _scanDirectoryAction);

    const genBtn = document.getElementById("scGenBtn");
    if (genBtn) genBtn.addEventListener("click", _generateKraAction);

    const dirInput = document.getElementById("scDirInput");
    const lastDir = _loadLastDir();
    if (dirInput) dirInput.value = lastDir;

    const outInput = document.getElementById("scOutInput");
    const lastOut = _loadLastOut();
    if (outInput) {
        outInput.value = lastOut;
        outInput.addEventListener("input", () => {
            _saveLastOut(outInput.value || "");
        });
    }

    const filterInput = document.getElementById("scFilterInput");
    if (filterInput) {
        filterInput.addEventListener("input", () => {
            _filterText = filterInput.value || "";
            render();
        });
    }

    const grid = document.getElementById("scGrid");
    if (grid) {
        grid.addEventListener("click", _onGridClick);
    }

    await _bootLoadFromCache(lastDir);
}

function _onGridClick(ev) {
    const cell = ev.target.closest(".tag-cell");
    if (!cell || !cell._slot) return;
    const slot = cell._slot;

    if (_selectedPath && slot.path === _selectedPath) {
        _selectedPath = "";
        clearSelectedSlot();
        cell.classList.remove("selected");
        return;
    }

    const prev = document.querySelector("#scGrid .tag-cell.selected");
    if (prev) prev.classList.remove("selected");

    _selectedPath = slot.path || "";
    selectSlot(slot);
    cell.classList.add("selected");
}

const LAST_DIR_KEY = "slides_casting.lastDirectory";
const LAST_OUT_KEY = "slides_casting.lastOutput";

function _loadLastDir() {
    try { return localStorage.getItem(LAST_DIR_KEY) || ""; }
    catch (_) { return ""; }
}

function _saveLastDir(path) {
    try { localStorage.setItem(LAST_DIR_KEY, path); }
    catch (_) {}
}

function _loadLastOut() {
    try { return localStorage.getItem(LAST_OUT_KEY) || ""; }
    catch (_) { return ""; }
}

function _saveLastOut(path) {
    try { localStorage.setItem(LAST_OUT_KEY, path); }
    catch (_) {}
}

async function _bootLoadFromCache(path) {
    if (!path) return;
    try {
        const resp = await scanDirectoryCacheOnly(path);
        if (!resp || !resp.success) return;
        const slots = resp.slots || [];
        if (slots.length === 0) return;
        _applySlotsResponse(slots);
        render();
    } catch (_) {}
}

function _applySlotsResponse(slotsRaw) {
    _slots = (slotsRaw || []).map(s => ({
        tag:    String(s.tag || ""),
        path:   String(s.path || ""),
        width:  s.width  || 0,
        height: s.height || 0,
        shapes: Array.isArray(s.shapes) ? s.shapes.map(sh => ({
            text:            String(sh.text || ""),
            x:               Number(sh.x) || 0,
            y:               Number(sh.y) || 0,
            w:               Number(sh.w) || 1,
            h:               Number(sh.h) || 1,
            fontSize:        Number(sh.fontSize) || 12,
            fontFamily:      String(sh.fontFamily || "sans-serif"),
            color:           String(sh.color || "#000000"),
            inlineSize:      sh.inlineSize != null ? Number(sh.inlineSize) : null,
            linearTransform: Array.isArray(sh.linearTransform) && sh.linearTransform.length === 6
                ? sh.linearTransform.map(v => Number(v) || 0)
                : [1, 0, 0, 1, 0, 0],
        })) : [],
        error: s.error || null,
    }));

    if (_selectedPath) {
        const found = _slots.find(s => s.path === _selectedPath);
        if (found) {
            selectSlot(found);
        } else {
            _selectedPath = "";
            clearSelectedSlot();
        }
    }
}

function _matchesFilter(slot, needle) {
    if (!needle) return true;
    const n = needle.toLowerCase();
    if ((slot.tag  || "").toLowerCase().includes(n)) return true;
    if ((slot.path || "").toLowerCase().includes(n)) return true;
    for (const sh of (slot.shapes || [])) {
        if ((sh.text || "").toLowerCase().includes(n)) return true;
    }
    return false;
}

function _filterSlots(slots, needle) {
    if (!needle) return slots;
    return slots.filter(s => _matchesFilter(s, needle));
}

function _setScanButtonBusy(busy) {
    const btn = document.getElementById("scScanBtn");
    if (!btn) return;
    btn.disabled = !!busy;
    btn.textContent = busy ? "Scanning\u2026" : "Scan";
    btn.classList.toggle("scanning", !!busy);
}

async function _scanDirectoryAction() {
    if (_scanInProgress) return;
    const dirInput = document.getElementById("scDirInput");
    const path = (dirInput && dirInput.value || "").trim();
    if (!path) {
        flashStatus("Enter a directory path first", "warn");
        return;
    }

    _scanInProgress = true;
    _setScanButtonBusy(true);
    _saveLastDir(path);
    flashStatus("Scanning " + path + "\u2026", "");

    try {
        const resp = await scanDirectory(path);
        if (!resp || !resp.success) {
            flashStatus("Scan failed: " + ((resp && resp.message) || "?"), "bad");
            return;
        }
        _applySlotsResponse(resp.slots);
        render();
        const totalShapes = _slots.reduce((sum, s) => sum + (s.shapes || []).length, 0);
        flashStatus("Scanned " + _slots.length + " file(s), " + totalShapes + " shape(s)", "ok");
    } catch (e) {
        flashStatus("Scan failed: " + (e && e.message || e), "bad");
    } finally {
        _scanInProgress = false;
        _setScanButtonBusy(false);
    }
}

function _slotSig(slot) {
    const shapesKey = (slot.shapes || []).map(sh =>
        (sh.text || "") + "@" +
        ((sh.x | 0) + "," + (sh.y | 0) + "," + (sh.w | 0) + "," + (sh.h | 0))
    ).join("\u0001");
    return [
        slot.tag || "", slot.path || "", slot.width || 0, slot.height || 0,
        shapesKey, slot.error || "",
    ].join("\u0001");
}

function render() {
    const grid = document.getElementById("scGrid");
    if (!grid) return;

    const visible = _filterSlots(_slots, _filterText);
    while (_cellEls.length > visible.length) {
        const old = _cellEls.pop();
        if (old && old.parentNode) old.parentNode.removeChild(old);
    }
    while (_cellEls.length < visible.length) {
        _cellEls.push(null);
    }

    visible.forEach((slot, i) => {
        const sig  = _slotSig(slot);
        const cell = _cellEls[i];
        if (cell && cell.dataset.sig === sig && cell.parentNode === grid) {
            cell._slot = slot;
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
    if (_selectedPath && slot.path === _selectedPath) {
        cell.classList.add("selected");
    }
    cell.dataset.index = String(index);
    cell._slot = slot;

    const header = document.createElement("div");
    header.className = "slot-header";

    const label = document.createElement("span");
    label.className = "tag-label";
    label.textContent = slot.tag || "(no name)";
    label.title = slot.path || "";
    header.appendChild(label);

    const info = document.createElement("span");
    info.className = "slot-info";
    if (slot.error) {
        info.textContent = "error";
        info.title = slot.error;
    } else {
        const n = (slot.shapes || []).length;
        info.textContent = n === 0 ? "no text" : n + " text";
    }
    header.appendChild(info);
    cell.appendChild(header);

    const wrap = document.createElement("div");
    wrap.className = "thumb-wrap";
    const canvas = document.createElement("canvas");
    canvas.className = "slot-canvas";
    wrap.appendChild(canvas);
    cell.appendChild(wrap);

    requestAnimationFrame(() => renderSlotCanvas(canvas, slot));
    return cell;
}

function _setGenButtonBusy(busy) {
    const btn = document.getElementById("scGenBtn");
    if (!btn) return;
    btn.disabled = !!busy;
    btn.textContent = busy ? "Generating\u2026" : "Generate .kra";
}

async function _generateKraAction() {
    if (_genInProgress) return;

    const outInput = document.getElementById("scOutInput");
    const outPath = (outInput && outInput.value || "").trim();
    if (!outPath) {
        flashStatus("Enter an output path first", "warn");
        return;
    }
    _saveLastOut(outPath);

    const slot = getSelectedSlot();
    if (!slot) {
        flashStatus("Click a slide first to select it", "warn");
        return;
    }

    const slotW = slot.width || 0;
    const slotH = slot.height || 0;
    if (slotW <= 0 || slotH <= 0) {
        flashStatus("Selected slide has no dimensions", "warn");
        return;
    }

    const hasSource = sourceState.width > 0 && sourceState.height > 0;
    const canvasW = hasSource ? sourceState.width  : slotW;
    const canvasH = hasSource ? sourceState.height : slotH;
    const scaleX  = canvasW / slotW;
    const scaleY  = canvasH / slotH;

    const DEST_DPI      = 300;
    const PX_TO_DEST_PT = 72 / DEST_DPI; // 0.24

    const transformedShapes = (slot.shapes || []).map(sh => {
        const x  = (sh.x || 0) * scaleX * PX_TO_DEST_PT;
        const y  = (sh.y || 0) * scaleY * PX_TO_DEST_PT;
        // Keep font_size in SVG pt space (12 at 300dpi) unless canvas is scaled.
        const rawFs = sh.fontSize || 12;
        const fs = Math.max(1, (rawFs * PX_TO_DEST_PT) * scaleY);
        const inlineSize = sh.inlineSize
            ? (sh.inlineSize * PX_TO_DEST_PT) * scaleX
            : null;
        const lt = Array.isArray(sh.linearTransform) && sh.linearTransform.length === 6
            ? sh.linearTransform
            : [1, 0, 0, 1, 0, 0];
        const m11 = Number.isFinite(lt[0]) && lt[0] !== 0 ? lt[0] : 1;
        const m12 = Number.isFinite(lt[1]) ? lt[1] : 0;
        const m21 = Number.isFinite(lt[2]) ? lt[2] : 0;
        const m22 = Number.isFinite(lt[3]) && lt[3] !== 0 ? lt[3] : 1;
        return {
            text:       sh.text || "",
            x:          x,
            y:          y,
            fontSize:   fs,
            fontFamily: sh.fontFamily || "sans-serif",
            color:      sh.color || "#000000",
            inlineSize: inlineSize,
            transform:  [m11, m12, m21, m22, 0, 0],
        };
    });

    _genInProgress = true;
    _setGenButtonBusy(true);
    flashStatus("Generating .kra\u2026", "");

    try {
        const resp = await fetch("/generate_kra", {
            method:  "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                shapes:        transformedShapes,
                canvas_width:  canvasW,
                canvas_height: canvasH,
                output_path:   outPath,
                source_kind:   "",
                source_b64:    "",
            }),
        });
        const data = await resp.json();
        if (data && data.success) {
            flashStatus(data.message || "saved", "ok");
        } else {
            flashStatus("Generate failed: " + ((data && data.message) || "?"), "bad");
        }
    } catch (e) {
        flashStatus("Request failed: " + e.message, "bad");
    } finally {
        _genInProgress = false;
        _setGenButtonBusy(false);
    }
}
"""
