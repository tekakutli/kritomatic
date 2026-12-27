"""
pgen_panel.py — DOM bindings for the panel.

Includes:
  · numeric config scrubs (global)
  · per-image rotation and scale scrubs
  · background-color handling with hex normalization + native picker
  · drag-and-drop image loading (imgSlot + dimSlot dropzones)
  · Export PNG
  · Canvas Fit — search (repeatX, repeatY, scale) to fill a target W×H
    with best resolution / tightest fit, subject to a minimum-repeats
    floor (cfg.minRepeat)
  · Dimension probe — drop an image OR a .kra file on the dimSlot.
    For images: decode naturalWidth/naturalHeight.
    For .kra: delegate to pgen_kra.js's readKraDimensions.
    Nothing stored, cached, or persisted.

CANVAS FIT ALGORITHM
====================
For every (nX, nY) in [minRepeat..256]²:
    factorW = gStep·(nX−1) + 1
    factorH = vStep·(nY−1) + 1
    f_W = targetW / (baseW·factorW)
    f_H = targetH / (baseH·factorH)
    f   = max(f_W, f_H)
    if f outside [0.01, 5.0] → skip
    finalW = baseW·f·factorW
    finalH = baseH·f·factorH
    waste  = ((finalW−targetW)/targetW + (finalH−targetH)/targetH) / 2
    score  = f / (1 + waste·20)
Pick highest score.

The `minRepeat` filter (nX ≥ minRepeat AND nY ≥ minRepeat) is what
stops the algorithm from picking 1×1 at huge scale.  Default 4 →
minimum 16 tiles.  Set to 1 → restores old best-fit behaviour.

`minRepeat` is `state.cfg.minRepeat` (persists across sessions).

Exports used by pgen_state.js:
    _updateSlotVisibility
    _updateSectionVisibility
    _updateFieldVisibility
    _updateImageSlotUI
    _refreshAllConfigInputs
"""

PANEL_JS = r"""
import {
  state, view, requestDraw,
  loadImageToSlot, neededImageIndices,
} from "./pgen_core.js";
import {
  invalidateLayout, fitPatternToViewport, getExportLayout,
  getExportBaseTileDims,
} from "./pgen_layout.js";
import { readKraDimensions } from "./pgen_kra.js";
import { flashStatus, _installScrubInput } from "./pgkit/panel_core.js";
import { scheduleSync } from "./pgen_state.js";

/* ==========================================================================
   VISIBILITY HELPERS (also used by pgen_state.js)
   ========================================================================== */

export function _updateSlotVisibility() {
  const needed = new Set(neededImageIndices());
  for (let i = 0; i < 3; i++) {
    const el = document.getElementById("imgSlot" + i);
    if (el) el.classList.toggle("disabled", !needed.has(i));
  }
}

export function _updateSectionVisibility() {
  const vSec = document.getElementById("variationsSection");
  if (vSec) vSec.classList.toggle("hidden", state.mode !== "variations");
}

export function _updateFieldVisibility() {
  const numImages = neededImageIndices().length;
  for (let i = 0; i < 3; i++) {
    for (const prefix of ["perImageScale", "rotation"]) {
      const el = document.getElementById(prefix + i);
      if (!el) continue;
      const field = el.closest(".field");
      if (field) field.style.display = (i < numImages) ? "" : "none";
    }
  }
}

/* ==========================================================================
   IMAGE SLOT UI
   ========================================================================== */

const THUMB_MAX_DIM = 96;

function _renderThumb(slot) {
  const thumbEl = document.getElementById("imgThumb" + slot);
  const slotEl  = document.getElementById("imgSlot"  + slot);
  if (!thumbEl) return;

  thumbEl.innerHTML = "";

  const img = state.images[slot];
  if (!img) {
    const ph = document.createElement("span");
    ph.className = "slot-placeholder";
    ph.textContent = "drop";
    thumbEl.appendChild(ph);
    return;
  }

  const w = img.width  || img.naturalWidth  || 0;
  const h = img.height || img.naturalHeight || 0;
  if (w === 0 || h === 0) {
    const ph = document.createElement("span");
    ph.className = "slot-placeholder";
    ph.textContent = "?";
    thumbEl.appendChild(ph);
    return;
  }

  const scale = Math.min(1, THUMB_MAX_DIM / Math.max(w, h));
  const tc = document.createElement("canvas");
  tc.width  = Math.max(1, Math.round(w * scale));
  tc.height = Math.max(1, Math.round(h * scale));
  tc.getContext("2d").drawImage(img, 0, 0, tc.width, tc.height);

  tc.draggable = true;
  tc.addEventListener("dragstart", (ev) => {
    ev.dataTransfer.setData("application/x-pattern-image",
                            JSON.stringify({ slot: slot }));
    ev.dataTransfer.effectAllowed = "copy";
    if (slotEl) slotEl.classList.add("drag-source");
  });
  tc.addEventListener("dragend", () => {
    document.querySelectorAll(".imgSlot.drag-source")
      .forEach(el => el.classList.remove("drag-source"));
  });

  thumbEl.appendChild(tc);
}

export function _updateImageSlotUI(slot) {
  const slotEl  = document.getElementById("imgSlot"  + slot);
  const nameEl  = document.getElementById("imgName"  + slot);
  const clearEl = document.getElementById("imgClear" + slot);
  const has = !!state.images[slot];

  if (slotEl)  slotEl.classList.toggle("has-image", has);
  if (nameEl)  nameEl.textContent = has ? state.imageNames[slot] : "none";
  if (clearEl) clearEl.disabled = !has;

  _renderThumb(slot);
}

/* ==========================================================================
   UPLOAD + INTERNAL COPY
   ========================================================================== */

async function _uploadFileToSlot(slot, file) {
  if (!file) return;
  if (file.type && !file.type.startsWith("image/")) {
    flashStatus("Not an image: " + file.name + " (" + file.type + ")", "warn");
    return;
  }
  try {
    await loadImageToSlot(slot, file);
    _updateImageSlotUI(slot);
    invalidateLayout();
    if (neededImageIndices().includes(slot)) fitPatternToViewport();
    requestDraw();
    scheduleSync();
    flashStatus("Loaded " + file.name + " into #" + (slot + 1), "ok");
  } catch (err) {
    flashStatus("image load failed: " + err.message, "bad");
  }
}

function _copyImageToSlot(srcSlot, dstSlot) {
  if (srcSlot === dstSlot) return;
  if (!state.images[srcSlot]) return;
  state.images[dstSlot]        = state.images[srcSlot];
  state.imageNames[dstSlot]    = state.imageNames[srcSlot];
  state.imageDataUrls[dstSlot] = state.imageDataUrls[srcSlot];
  _updateImageSlotUI(dstSlot);
  invalidateLayout();
  if (neededImageIndices().includes(dstSlot)) fitPatternToViewport();
  requestDraw();
  scheduleSync();
  flashStatus("Copied image from #" + (srcSlot + 1) + " to #" + (dstSlot + 1), "ok");
}

/* ==========================================================================
   DRAG-AND-DROP
   ==========================================================================
   Targets:
     .imgSlot  → loads/copies image into that slot (existing behaviour)
     .dimSlot  → reads dimensions only (no storage) into canvasFitW/H
                 accepts both images and .kra files
   ========================================================================== */

let _dropTargetsInstalled = false;

function _installDropTargets() {
  if (_dropTargetsInstalled) return;
  _dropTargetsInstalled = true;
  document.addEventListener("dragover",  _onDragOver,  false);
  document.addEventListener("drop",      _onDrop,      false);
  document.addEventListener("dragleave", _onDragLeave, false);
}

function _dragKind(ev) {
  const dt = ev.dataTransfer;
  if (!dt) return "none";
  const types = dt.types;
  if (!types || types.length === 0) return "none";
  for (let i = 0; i < types.length; i++) {
    const t = types[i];
    if (t === "application/x-pattern-image") return "internal";
    if (t === "Files")                       return "file";
  }
  return "none";
}

let _dragHighlightedSlot = null;
function _setDragHighlight(slotEl) {
  if (_dragHighlightedSlot === slotEl) return;
  if (_dragHighlightedSlot) _dragHighlightedSlot.classList.remove("drag-over");
  _dragHighlightedSlot = slotEl;
  if (slotEl) slotEl.classList.add("drag-over");
}

function _onDragOver(ev) {
  const kind = _dragKind(ev);
  if (kind === "none") { _setDragHighlight(null); return; }
  ev.preventDefault();
  if (ev.dataTransfer) ev.dataTransfer.dropEffect = "copy";
  const slotEl = ev.target && ev.target.closest
    ? ev.target.closest(".imgSlot, .dimSlot") : null;
  _setDragHighlight(slotEl);
}

function _onDragLeave(ev) {
  if (!ev.relatedTarget) _setDragHighlight(null);
}

async function _onDrop(ev) {
  const kind = _dragKind(ev);
  if (kind === "none") return;

  ev.preventDefault();
  ev.stopPropagation();

  const slotEl = ev.target && ev.target.closest
    ? ev.target.closest(".imgSlot, .dimSlot") : null;
  _setDragHighlight(null);
  if (!slotEl) return;

  // ---- dimension probe path (no storage) ----
  if (slotEl.classList.contains("dimSlot")) {
    await _handleDimProbeDrop(kind, ev.dataTransfer);
    return;
  }

  // ---- regular image slot path ----
  const slot = parseInt(slotEl.dataset.slot, 10);
  if (isNaN(slot) || slot < 0 || slot > 2) return;

  if (kind === "internal") {
    const raw = ev.dataTransfer.getData("application/x-pattern-image");
    let payload;
    try { payload = JSON.parse(raw); } catch (_) { return; }
    const srcSlot = payload && payload.slot;
    if (typeof srcSlot !== "number" || srcSlot < 0 || srcSlot > 2) return;
    if (srcSlot === slot) return;
    _copyImageToSlot(srcSlot, slot);
    return;
  }

  const file = ev.dataTransfer.files && ev.dataTransfer.files[0];
  if (!file) return;
  await _uploadFileToSlot(slot, file);
}

/* ==========================================================================
   DIMENSION PROBE — reads an image's or .kra's W/H into canvasFitW/H
   ==========================================================================
   No persistence: the file is decoded transiently and discarded.  Works
   from an internal slot drag (always an image), a file drop of an
   image, or a file drop of a .kra. */

async function _handleDimProbeDrop(kind, dataTransfer) {
  if (kind === "internal") {
    const raw = dataTransfer.getData("application/x-pattern-image");
    let payload;
    try { payload = JSON.parse(raw); } catch (_) { return; }
    const srcSlot = payload && payload.slot;
    if (typeof srcSlot !== "number" || srcSlot < 0 || srcSlot > 2) return;
    const img = state.images[srcSlot];
    if (!img) return;
    const w = img.naturalWidth  || img.width  || 0;
    const h = img.naturalHeight || img.height || 0;
    _applyProbedDims(w, h, "image");
    return;
  }

  const file = dataTransfer.files && dataTransfer.files[0];
  if (!file) return;

  const nameLower = (file.name || "").toLowerCase();
  const isKraName = nameLower.endsWith(".kra") || nameLower.endsWith(".krz");

  if (isKraName) {
    const extTag = nameLower.endsWith(".krz") ? ".krz" : ".kra";
    try {
      const dims = await readKraDimensions(file);
      _applyProbedDims(dims.width, dims.height, extTag, dims.dpi);
    } catch (err) {
      flashStatus("Could not read " + extTag + ": " + err.message, "bad");
    }
    return;
  }

  const isImageType = file.type && file.type.startsWith("image/");
  if (isImageType || !file.type) {
    try {
      const dims = await _readImageDims(file);
      _applyProbedDims(dims.w, dims.h, "image");
      return;
    } catch (imgErr) {
      // Fall through
    }
  }

  try {
    const dims = await readKraDimensions(file);
    _applyProbedDims(dims.width, dims.height, ".kra", dims.dpi);
    return;
  } catch (kraErr) {
    flashStatus(
      isImageType
        ? "Could not read image: " + file.name
        : "Not a valid image or .kra: " + file.name,
      "bad"
    );
  }
}

async function _readImageDims(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const im = new Image();
    im.onload  = () => {
      URL.revokeObjectURL(url);
      resolve({ w: im.naturalWidth, h: im.naturalHeight });
    };
    im.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("image decode failed"));
    };
    im.src = url;
  });
}

function _applyProbedDims(w, h, label, dpi) {
  if (!(w > 0) || !(h > 0)) {
    flashStatus("Invalid dimensions", "bad");
    return;
  }
  _canvasFitW = w;
  _canvasFitH = h;
  const wEl = document.getElementById("canvasFitW");
  const hEl = document.getElementById("canvasFitH");
  if (wEl) wEl.value = String(w);
  if (hEl) hEl.value = String(h);

  const slotEl = document.getElementById("dimSlot");
  const infoEl = document.getElementById("dimInfo");
  if (slotEl) slotEl.classList.add("has-result");
  if (infoEl) {
    let text = w + " \u00d7 " + h;
    if (dpi)  text += " @ " + dpi + " dpi";
    if (label) text += " \u00b7 " + label;
    infoEl.textContent = text;
  }

  let statusMsg = "Read dimensions: " + w + "\u00d7" + h;
  if (dpi)   statusMsg += " @ " + dpi + " dpi";
  if (label) statusMsg += " (" + label + ")";
  flashStatus(statusMsg, "ok");
}

/* ==========================================================================
   IMAGE INPUTS + CLEAR
   ========================================================================== */

function _installImageInputs() {
  for (let i = 0; i < 3; i++) {
    const inp = document.getElementById("imgFile" + i);
    if (!inp) continue;
    inp.addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      await _uploadFileToSlot(i, file);
      inp.value = "";
    });
  }
}

function _installClearButtons() {
  for (let i = 0; i < 3; i++) {
    const btn = document.getElementById("imgClear" + i);
    if (!btn) continue;
    btn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (!state.images[i]) return;
      state.images[i]        = null;
      state.imageNames[i]    = "";
      state.imageDataUrls[i] = null;
      _updateImageSlotUI(i);
      invalidateLayout();
      requestDraw();
      scheduleSync();
      flashStatus("Cleared slot #" + (i + 1), "ok");
    });
  }
}

/* ==========================================================================
   SCRUB INPUTS — global scalar config fields
   ==========================================================================
   Includes `canvasFitMinRepeat` — the Canvas Fit minimum-tiles-per-axis
   floor.  It's part of cfg so it persists across sessions. */

const CFG_SCRUB = [
  ["repeatX",           "repeatX",       "int",   0.05,  1,    1,    32],
  ["repeatY",           "repeatY",       "int",   0.05,  1,    1,    32],
  ["offset",            "offset",        "float", 1.0,   1,    null, null],
  ["scale",             "scale",         "float", 0.5,   1,    -99,  400],
  ["vGap",              "verticalGap",   "float", 0.5,   1,    -100, 100],
  ["hGap",              "horizontalGap", "float", 0.5,   1,    -100, 100],
  ["numVariations",     "numVariations", "int",   0.05,  1,    1,    32],
  ["canvasFitMinRepeat","minRepeat",     "int",   0.05,  1,    1,    32],
  ["exportScale",       "exportScale",   "float", 0.005, 0.05, 0.1,  4],
];

function _formatNum(v, kind) {
  if (kind === "int") return String(Math.round(v));
  return String(v);
}

function _installConfigScrubs() {
  for (const [domId, cfgKey, kind, rate, snapStep, min, max] of CFG_SCRUB) {
    const el = document.getElementById(domId);
    if (!el) continue;

    el.value = _formatNum(state.cfg[cfgKey], kind);

    const scrubCfg = {
      rate,
      read: () => state.cfg[cfgKey],
      write: (raw) => {
        let v = kind === "int" ? Math.round(raw) : raw;
        if (min !== null && v < min) v = min;
        if (max !== null && v > max) v = max;
        state.cfg[cfgKey] = v;
        const display = _formatNum(v, kind);
        if (el.value !== display) el.value = display;
        invalidateLayout();
        requestDraw();
        scheduleSync();
      },
    };
    if (snapStep !== null) scrubCfg.snapStep = snapStep;

    _installScrubInput(el, scrubCfg);
  }
}

/* ==========================================================================
   SCRUB INPUTS — per-image arrays (scale, rotation) + globalRotation
   ========================================================================== */

function _installPerImageScrubs() {
  for (let i = 0; i < 3; i++) {
    const sEl = document.getElementById("perImageScale" + i);
    if (sEl) {
      sEl.value = _formatNum(state.cfg.perImageScale[i], "float");
      _installScrubInput(sEl, {
        rate: 0.5, snapStep: 1,
        read: () => state.cfg.perImageScale[i],
        write: (raw) => {
          let v = raw;
          if (v < -99) v = -99;
          if (v > 400) v = 400;
          state.cfg.perImageScale[i] = v;
          const display = String(Math.round(v));
          if (sEl.value !== display) sEl.value = display;
          invalidateLayout();
          requestDraw();
          scheduleSync();
        },
      });
    }

    const rEl = document.getElementById("rotation" + i);
    if (rEl) {
      rEl.value = _formatNum(state.cfg.rotations[i], "float");
      _installScrubInput(rEl, {
        rate: 1.0, snapStep: 1,
        read: () => state.cfg.rotations[i],
        write: (raw) => {
          let v = raw;
          if (v < -360) v = -360;
          if (v > 360) v = 360;
          state.cfg.rotations[i] = v;
          const display = String(Math.round(v));
          if (rEl.value !== display) rEl.value = display;
          invalidateLayout();
          requestDraw();
          scheduleSync();
        },
      });
    }
  }

  const grEl = document.getElementById("globalRotation");
  if (grEl) {
    grEl.value = _formatNum(state.cfg.globalRotation, "float");
    _installScrubInput(grEl, {
      rate: 1.0, snapStep: 1,
      read: () => state.cfg.globalRotation,
      write: (raw) => {
        let v = raw;
        if (v < -360) v = -360;
        if (v > 360) v = 360;
        state.cfg.globalRotation = v;
        const display = String(Math.round(v));
        if (grEl.value !== display) grEl.value = display;
        invalidateLayout();
        requestDraw();
        scheduleSync();
      },
    });
  }
}

/* ==========================================================================
   BACKGROUND COLOR — helpers
   ========================================================================== */

let _bgProbeCtx = null;

function _bgProbeFillStyle(cssColor) {
  if (!_bgProbeCtx) {
    _bgProbeCtx = document.createElement("canvas").getContext("2d");
  }
  _bgProbeCtx.fillStyle = "#010203";
  _bgProbeCtx.fillStyle = cssColor;
  return _bgProbeCtx.fillStyle;
}

function _normalizeBgInput(raw) {
  let s = String(raw || "").trim();
  if (!s) return "";
  if (/^[0-9a-fA-F]{6}$/.test(s) || /^[0-9a-fA-F]{3}$/.test(s)) {
    s = "#" + s;
  }
  const result = _bgProbeFillStyle(s);
  if (result === "#010203" && s !== "#010203") return null;
  return s;
}

function _syncBgPicker(pickerEl, cssColor) {
  if (!pickerEl) return;
  if (!cssColor) { pickerEl.value = "#000000"; return; }
  const result = _bgProbeFillStyle(cssColor);
  if (result.startsWith("#")) pickerEl.value = result;
}

/* ==========================================================================
   NON-SCRUB CONFIG FIELDS
   ========================================================================== */

function _installOtherConfigFields() {
  const bgEl     = document.getElementById("background");
  const bgPicker = document.getElementById("backgroundPicker");

  if (bgEl) {
    bgEl.value = state.cfg.background || "";
    bgEl.addEventListener("input", () => {
      const normalized = _normalizeBgInput(bgEl.value);
      if (normalized === null) return;
      state.cfg.background = normalized;
      _syncBgPicker(bgPicker, normalized);
      requestDraw();
      scheduleSync();
    });
  }

  if (bgPicker) {
    bgPicker.addEventListener("input", () => {
      state.cfg.background = bgPicker.value;
      if (bgEl) bgEl.value = bgPicker.value;
      requestDraw();
      scheduleSync();
    });
    _syncBgPicker(bgPicker, state.cfg.background || "");
  }

  const imEl = document.getElementById("imageMode");
  if (imEl) {
    imEl.value = state.cfg.imageMode;
    imEl.addEventListener("change", () => {
      state.cfg.imageMode = imEl.value;
      invalidateLayout();
      requestDraw();
      scheduleSync();
    });
  }

  const seedEl = document.getElementById("seed");
  if (seedEl) {
    if (state.cfg.seed !== null && state.cfg.seed !== undefined) {
      seedEl.value = String(state.cfg.seed);
    }
    seedEl.addEventListener("input", () => {
      const v = parseInt(seedEl.value, 10);
      state.cfg.seed = isFinite(v) ? v : null;
      invalidateLayout();
      requestDraw();
      scheduleSync();
    });
  }
}

/* ==========================================================================
   MODE SELECTOR
   ========================================================================== */

function _installModeSelector() {
  const el = document.getElementById("modeSel");
  if (!el) return;
  el.value = state.mode;
  el.addEventListener("change", () => {
    state.mode = el.value;
    _updateSlotVisibility();
    _updateSectionVisibility();
    _updateFieldVisibility();
    invalidateLayout();
    fitPatternToViewport();
    requestDraw();
    scheduleSync();
  });
}

/* ==========================================================================
   BUTTONS (fit / export)
   ========================================================================== */

function _installButtons() {
  const fitBtn    = document.getElementById("fitBtn");
  const exportBtn = document.getElementById("exportBtn");

  if (fitBtn) fitBtn.addEventListener("click", () => {
    fitPatternToViewport();
    requestDraw();
  });
  if (exportBtn) exportBtn.addEventListener("click", _exportPattern);
}

async function _exportPattern() {
  const layout = getExportLayout();
  if (!layout) {
    flashStatus("Load the required images first", "warn");
    return;
  }

  const scale = Math.max(0.1, Math.min(4, state.cfg.exportScale || 1));
  const ec  = document.createElement("canvas");
  ec.width  = Math.round(layout.width  * scale);
  ec.height = Math.round(layout.height * scale);
  const ectx = ec.getContext("2d");

  ectx.scale(scale, scale);
  if (state.cfg.background) {
    ectx.fillStyle = state.cfg.background;
    ectx.fillRect(0, 0, layout.width, layout.height);
  }
  for (const p of layout.placements) ectx.drawImage(p.img, p.x, p.y);

  return new Promise((resolve) => {
    ec.toBlob((blob) => {
      if (!blob) { flashStatus("Export failed", "bad"); resolve(); return; }
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "pattern.png";
      a.style.display = "none";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      flashStatus("Exported " + ec.width + "×" + ec.height, "ok");
      resolve();
    }, "image/png");
  });
}

/* ==========================================================================
   CANVAS FIT
   ========================================================================== */

let _canvasFitW = 1920;
let _canvasFitH = 1080;

function _installCanvasFit() {
  const wEl  = document.getElementById("canvasFitW");
  const hEl  = document.getElementById("canvasFitH");
  const btn  = document.getElementById("canvasFitBtn");

  if (wEl) {
    wEl.value = String(_canvasFitW);
    wEl.addEventListener("input", () => {
      const v = parseInt(wEl.value, 10);
      if (isFinite(v) && v > 0 && v <= 100000) _canvasFitW = v;
    });
  }
  if (hEl) {
    hEl.value = String(_canvasFitH);
    hEl.addEventListener("input", () => {
      const v = parseInt(hEl.value, 10);
      if (isFinite(v) && v > 0 && v <= 100000) _canvasFitH = v;
    });
  }
  if (btn) btn.addEventListener("click", () => _runCanvasFit());
}

function _setCanvasFitInfo(html) {
  const el = document.getElementById("canvasFitInfo");
  if (!el) return;
  if (!html) {
    el.hidden = true;
    el.innerHTML = "";
    return;
  }
  el.hidden = false;
  el.innerHTML = html;
}

function _runCanvasFit() {
  const targetW = _canvasFitW;
  const targetH = _canvasFitH;
  if (!(targetW > 0) || !(targetH > 0)) {
    flashStatus("Canvas dimensions must be positive", "warn");
    return;
  }

  const dims = getExportBaseTileDims();
  if (!dims) {
    flashStatus("Load the required images first", "warn");
    _setCanvasFitInfo(
      '<span class="warn">Load the images this mode needs first.</span>'
    );
    return;
  }

  const baseW = dims.baseW;
  const baseH = dims.baseH;
  if (baseW <= 0 || baseH <= 0) {
    flashStatus("Base tile dims are zero", "warn");
    return;
  }

  const minRepeat = Math.max(1, state.cfg.minRepeat || 1);
  const gStep = 1 + (state.cfg.horizontalGap || 0) / 100;
  const vStep = 1 + (state.cfg.verticalGap   || 0) / 100;
  const MIN_F = 0.01;
  const MAX_F = 5.0;

  const maxNX = Math.min(256,
    Math.max(minRepeat,
      Math.ceil(targetW / (baseW * MAX_F * Math.max(gStep, 0.01))) + 2));
  const maxNY = Math.min(256,
    Math.max(minRepeat,
      Math.ceil(targetH / (baseH * MAX_F * Math.max(vStep, 0.01))) + 2));

  let best = null;

  for (let nX = minRepeat; nX <= maxNX; nX++) {
    const factorW = gStep * (nX - 1) + 1;
    const f_W = targetW / (baseW * factorW);
    for (let nY = minRepeat; nY <= maxNY; nY++) {
      const factorH = vStep * (nY - 1) + 1;
      const f_H = targetH / (baseH * factorH);
      const f = Math.max(f_W, f_H);

      if (f < MIN_F || f > MAX_F) continue;

      const finalW = baseW * f * factorW;
      const finalH = baseH * f * factorH;

      const wasteW = Math.max(0, (finalW - targetW) / targetW);
      const wasteH = Math.max(0, (finalH - targetH) / targetH);
      const waste = (wasteW + wasteH) / 2;

      const score = f / (1 + waste * 20);

      if (best === null || score > best.score) {
        best = { nX, nY, f, finalW, finalH, waste, score };
      }
    }
  }

  if (!best) {
    flashStatus(
      "No valid fit for " + targetW + "\u00d7" + targetH +
      " (min repeat " + minRepeat + ")",
      "warn"
    );
    _setCanvasFitInfo(
      '<span class="warn">No valid fit.</span>\n' +
      'Base tile: ' + baseW.toFixed(1) + '\u00d7' + baseH.toFixed(1) + ' px\n' +
      'Min repeat: ' + minRepeat + ' per axis\n' +
      'Try lower min repeat, a target closer to a multiple of the base tile, ' +
      'or a different image.'
    );
    return;
  }

  state.cfg.repeatX = best.nX;
  state.cfg.repeatY = best.nY;
  state.cfg.scale   = Math.round((best.f - 1) * 100);
  state.cfg.scale = Math.max(-99, Math.min(400, state.cfg.scale));

  invalidateLayout();
  fitPatternToViewport();
  requestDraw();
  scheduleSync();

  _refreshAllConfigInputs();

  const wastePct = (best.waste * 100).toFixed(1);
  const scalePct = Math.round((best.f - 1) * 100);

  flashStatus(
    "Fit: " + best.nX + "\u00d7" + best.nY +
    " @ scale " + scalePct + "%" +
    " \u2192 " + Math.round(best.finalW) + "\u00d7" + Math.round(best.finalH),
    "ok"
  );

  const wasteClass = best.waste < 0.05 ? "ok" : (best.waste < 0.15 ? "hl" : "warn");
  _setCanvasFitInfo(
    'Target: <span class="hl">' + targetW + '\u00d7' + targetH + '</span>\n' +
    'Result: <span class="hl">' + Math.round(best.finalW) + '\u00d7' +
      Math.round(best.finalH) + '</span> ' +
      '(<span class="' + wasteClass + '">' + wastePct + '% waste</span>)\n' +
    'Applied: repeatX=' + best.nX + '  repeatY=' + best.nY +
      '  scale=' + scalePct + '%\n' +
    'Min repeat: ' + minRepeat + ' per axis\n' +
    'Base tile: ' + baseW.toFixed(1) + '\u00d7' + baseH.toFixed(1) + ' px'
  );
}

/* ==========================================================================
   REFRESH ALL CONFIG INPUTS FROM STATE
   ========================================================================== */

export function _refreshAllConfigInputs() {
  for (const [domId, cfgKey, kind] of CFG_SCRUB) {
    const el = document.getElementById(domId);
    if (el) el.value = _formatNum(state.cfg[cfgKey], kind);
  }
  for (let i = 0; i < 3; i++) {
    const sEl = document.getElementById("perImageScale" + i);
    if (sEl) sEl.value = _formatNum(state.cfg.perImageScale[i], "float");
    const rEl = document.getElementById("rotation" + i);
    if (rEl) rEl.value = _formatNum(state.cfg.rotations[i], "float");
  }
  const grEl = document.getElementById("globalRotation");
  if (grEl) grEl.value = _formatNum(state.cfg.globalRotation, "float");

  const bgEl     = document.getElementById("background");
  const bgPicker = document.getElementById("backgroundPicker");
  if (bgEl) bgEl.value = state.cfg.background || "";
  _syncBgPicker(bgPicker, state.cfg.background || "");

  const imEl = document.getElementById("imageMode");
  if (imEl) imEl.value = state.cfg.imageMode;
  const seedEl = document.getElementById("seed");
  if (seedEl) {
    seedEl.value = (state.cfg.seed !== null && state.cfg.seed !== undefined)
      ? String(state.cfg.seed) : "";
  }
  const modeSel = document.getElementById("modeSel");
  if (modeSel) modeSel.value = state.mode;
}

/* ==========================================================================
   INSTALL
   ========================================================================== */

export function installPanelBindings() {
  _installImageInputs();
  _installClearButtons();
  _installConfigScrubs();
  _installPerImageScrubs();
  _installOtherConfigFields();
  _installModeSelector();
  _installButtons();
  _installCanvasFit();
  _installDropTargets();
  _updateSlotVisibility();
  _updateSectionVisibility();
  _updateFieldVisibility();
  for (let i = 0; i < 3; i++) _updateImageSlotUI(i);
}
"""