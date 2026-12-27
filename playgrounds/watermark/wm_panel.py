"""
wm_panel.py — DOM bindings for the panel.

Handles:
  · source dropzone (accepts .kra or image; image preview is session-only)
  · watermark dropzone (accepts image)
  · clear buttons for both
  · Show-source toggle (enabled only for image sources)
  · margin X / margin Y scrubs (nullable-free — always integers)
  · sizeValue / opacity scrubs (rotation is a select)
  · anchor / sizeMode / sizeReference / embedMode dropdowns
  · rotation select (0/90/180/270 — parsed to a NUMBER before write)
  · flipH / flipV checkboxes
  · output path text input (auto-derives from source name on load)
  · Fit button, Generate .kra button
  · wm-cfg-changed listener (resyncs panel after drag release)

ANCHOR DROPDOWN
===============
`cfg.anchor` is a string ("top_left", ..., "bottom_right").  The
`<select id="anchorSel">` value is the same string — no parsing needed.
Refreshed by `_refreshAllConfigInputs`.

MARGINS
=======
`cfg.marginX` / `cfg.marginY` are non-negative integers by convention,
but negative values are accepted (watermark can be pushed off-canvas).
The scrub write path clamps to [-10000, 10000] as a sanity limit, not a
hard requirement.

GENERATE
========
Both source kinds are accepted:
  · .kra  → embed source per embedMode, then watermark
  · image → empty .kra at the source's dims, then watermark

The button is disabled only when dims or watermark are missing.
"""

WM_PANEL_JS = r"""
import {
  state, requestDraw, fileToDataUrl, loadImageFromDataUrl,
  arrayBufferToBase64,
} from "./wm_core.js";
import { readKraDimensionsFromBuffer } from "./wm_kra.js";
import { fitToViewport } from "./wm_view.js";
import { scheduleSync } from "./wm_state.js";
import { flashStatus, _installScrubInput } from "./pgkit/panel_core.js";

/* ==========================================================================
   DROPZONES
   ========================================================================== */

let _dropTargetsInstalled = false;

function _installDropTargets() {
  if (_dropTargetsInstalled) return;
  _dropTargetsInstalled = true;
  document.addEventListener("dragover", _onDragOver, false);
  document.addEventListener("drop",     _onDrop,     false);
  document.addEventListener("dragleave", _onDragLeave, false);
}

let _dragHighlighted = null;
function _setHighlight(el) {
  if (_dragHighlighted === el) return;
  if (_dragHighlighted) _dragHighlighted.classList.remove("drag-over");
  _dragHighlighted = el;
  if (el) el.classList.add("drag-over");
}

function _onDragOver(ev) {
  const dt = ev.dataTransfer;
  if (!dt) return;
  const hasFiles = dt.types && Array.from(dt.types).includes("Files");
  if (!hasFiles) { _setHighlight(null); return; }
  ev.preventDefault();
  dt.dropEffect = "copy";
  const zone = ev.target && ev.target.closest
    ? ev.target.closest(".wmDropZone") : null;
  _setHighlight(zone);
}

function _onDragLeave(ev) {
  if (!ev.relatedTarget) _setHighlight(null);
}

async function _onDrop(ev) {
  const dt = ev.dataTransfer;
  if (!dt) return;
  const zone = ev.target && ev.target.closest
    ? ev.target.closest(".wmDropZone") : null;
  _setHighlight(null);
  if (!zone) return;
  ev.preventDefault();
  ev.stopPropagation();

  const file = dt.files && dt.files[0];
  if (!file) return;

  const role = zone.dataset.role;
  if (role === "source")    await _handleSourceFile(file);
  if (role === "watermark") await _handleWatermarkFile(file);
}

async function _handleSourceFile(file) {
  const name = file.name || "?";
  const isKra = /\.(kra|krz)$/i.test(name);

  try {
    const buf = await file.arrayBuffer();
    if (isKra) {
      const dims = await readKraDimensionsFromBuffer(buf);
      state.sourceKind       = "kra";
      state.sourceName       = name;
      state.sourceDataUrl    = arrayBufferToBase64(buf);
      state.sourceWidth      = dims.width;
      state.sourceHeight     = dims.height;
      state.sourceImg        = null;
      state.sourceImgDataUrl = "";
      _maybeDeriveOutputPath(name);
      flashStatus(`Loaded ${name}  (${dims.width}\u00d7${dims.height})`, "ok");
    } else {
      const b64 = arrayBufferToBase64(buf);
      const dataUrlFull = `data:${file.type || "image/png"};base64,${b64}`;
      const img = await loadImageFromDataUrl(dataUrlFull);
      state.sourceKind       = "image";
      state.sourceName       = name;
      state.sourceDataUrl    = "";             // never persisted for images
      state.sourceImg        = img;            // session-only
      state.sourceImgDataUrl = dataUrlFull;    // session-only
      state.sourceWidth      = img.naturalWidth;
      state.sourceHeight     = img.naturalHeight;
      _maybeDeriveOutputPath(name);
      flashStatus(`Loaded image ${name}  (${img.naturalWidth}\u00d7${img.naturalHeight})`, "ok");
    }
    _updateSourceUI();
    _updateGenerateHint();
    _refreshAllConfigInputs();
    fitToViewport();
    requestDraw();
    scheduleSync();
  } catch (err) {
    flashStatus(`Source load failed: ${err.message}`, "bad");
  }
}

async function _handleWatermarkFile(file) {
  const name = file.name || "?";
  try {
    const dataUrl = await fileToDataUrl(file);
    const img = await loadImageFromDataUrl(dataUrl);
    state.watermarkName    = name;
    state.watermarkDataUrl = dataUrl;
    state.watermarkImg     = img;
    state.watermarkW       = img.naturalWidth;
    state.watermarkH       = img.naturalHeight;
    _updateWatermarkUI();
    _updateGenerateHint();
    _refreshAllConfigInputs();
    requestDraw();
    scheduleSync();
    flashStatus(`Watermark: ${name}  (${img.naturalWidth}\u00d7${img.naturalHeight})`, "ok");
  } catch (err) {
    flashStatus(`Watermark load failed: ${err.message}`, "bad");
  }
}

let _outputPathUserEdited = false;
function _maybeDeriveOutputPath(filename) {
  if (_outputPathUserEdited) return;
  const stem = filename.replace(/\.[^.]+$/, "");
  state.cfg.outputPath = `/tmp/${stem}_watermarked.kra`;
  const el = document.getElementById("outputPath");
  if (el) el.value = state.cfg.outputPath;
}

function _updateSourceUI() {
  const zone  = document.getElementById("sourceDrop");
  const info  = document.getElementById("sourceInfo");
  const clear = document.getElementById("sourceClear");
  const show  = document.getElementById("showSourceImage");
  const has   = !!state.sourceWidth && !!state.sourceHeight;
  if (zone)  zone.classList.toggle("has-result", has);
  if (clear) clear.disabled = !has;
  if (info) {
    if (has) {
      const tag = state.sourceKind === "kra" ? ".kra" : "image";
      info.textContent =
        `${state.sourceWidth} \u00d7 ${state.sourceHeight}  \u00b7  ${state.sourceName}  \u00b7  ${tag}`;
    } else {
      info.textContent = "drop .kra or image";
    }
  }
  if (show) {
    show.disabled = state.sourceKind !== "image";
    show.checked  = !!state.showSourceImage;
  }
}

function _updateWatermarkUI() {
  const zone  = document.getElementById("watermarkDrop");
  const info  = document.getElementById("watermarkInfo");
  const clear = document.getElementById("watermarkClear");
  const has   = !!state.watermarkImg;
  if (zone)  zone.classList.toggle("has-result", has);
  if (clear) clear.disabled = !has;
  if (info) {
    if (has) {
      info.textContent =
        `${state.watermarkW} \u00d7 ${state.watermarkH}  \u00b7  ${state.watermarkName}`;
    } else {
      info.textContent = "drop watermark image";
    }
  }
}

function _updateGenerateHint() {
  const hint = document.getElementById("generateHint");
  const btn  = document.getElementById("generateBtn");
  if (!hint || !btn) return;

  const hasDims = state.sourceWidth > 0 && state.sourceHeight > 0;
  const hasWm   = !!state.watermarkImg;

  if (!hasDims) {
    hint.hidden = false;
    hint.innerHTML = '<span class="warn">Load a source first (drop a .kra or an image).</span>';
    btn.disabled = true;
    return;
  }
  if (!hasWm) {
    hint.hidden = false;
    hint.innerHTML = '<span class="warn">Load a watermark image first.</span>';
    btn.disabled = true;
    return;
  }
  if (state.sourceKind === "image") {
    hint.hidden = false;
    hint.innerHTML =
      'Source is an image \u2014 Generate creates an <span class="hl">empty .kra</span> ' +
      'at the source\'s dimensions with only the watermark placed.';
  } else {
    hint.hidden = true;
  }
  btn.disabled = false;
}

function _installClearButtons() {
  const sc = document.getElementById("sourceClear");
  const wc = document.getElementById("watermarkClear");
  if (sc) sc.addEventListener("click", (ev) => {
    ev.stopPropagation();
    state.sourceKind       = "";
    state.sourceName       = "";
    state.sourceDataUrl    = "";
    state.sourceWidth      = 0;
    state.sourceHeight     = 0;
    state.sourceImg        = null;
    state.sourceImgDataUrl = "";
    _updateSourceUI();
    _updateGenerateHint();
    requestDraw();
    scheduleSync();
  });
  if (wc) wc.addEventListener("click", (ev) => {
    ev.stopPropagation();
    state.watermarkName    = "";
    state.watermarkDataUrl = "";
    state.watermarkImg     = null;
    state.watermarkW       = 0;
    state.watermarkH       = 0;
    _updateWatermarkUI();
    _updateGenerateHint();
    requestDraw();
    scheduleSync();
  });
}

/* ==========================================================================
   NUMERIC SCRUBS (non-nullable cfg fields, including margins)
   ==========================================================================
   Rotation is on a <select> — see _installRotationSelect below. */

const CFG_SCRUB = [
  ["marginX",  "marginX",  "int",   1,    1,    -10000, 10000],
  ["marginY",  "marginY",  "int",   1,    1,    -10000, 10000],
  ["sizeValue","sizeValue","float", 0.005,0.05, 0.001,  100000],
  ["opacity",  "opacity",  "float", 0.5,  1,    0,      100],
];

function _formatNum(v, kind) {
  if (kind === "int") return String(Math.round(v));
  const f = Number(v);
  return String(Number.isFinite(f) ? Math.round(f * 1000) / 1000 : 0);
}

function _installConfigScrubs() {
  for (const [domId, cfgKey, kind, rate, snapStep, min, max] of CFG_SCRUB) {
    const el = document.getElementById(domId);
    if (!el) continue;
    el.value = _formatNum(state.cfg[cfgKey], kind);
    _installScrubInput(el, {
      rate,
      snapStep,
      read: () => state.cfg[cfgKey],
      write: (raw) => {
        let v = kind === "int" ? Math.round(raw) : raw;
        if (min !== null && v < min) v = min;
        if (max !== null && v > max) v = max;
        state.cfg[cfgKey] = v;
        const display = _formatNum(v, kind);
        if (el.value !== display) el.value = display;
        requestDraw();
        scheduleSync();
      },
    });
  }
}

/* ==========================================================================
   ROTATION SELECT
   ==========================================================================
   Values are strings in the DOM; we parseInt before storing so
   `state.cfg.rotation` is always a NUMBER (0/90/180/270). */

function _installRotationSelect() {
  const el = document.getElementById("rotationSel");
  if (!el) return;
  el.value = String(state.cfg.rotation || 0);
  el.addEventListener("change", () => {
    const v = parseInt(el.value, 10);
    state.cfg.rotation = Number.isFinite(v) ? v : 0;
    requestDraw();
    scheduleSync();
  });
}

/* ==========================================================================
   DROPDOWNS + CHECKBOXES + TOGGLE
   ========================================================================== */

function _installDropdown(id, cfgKey) {
  const el = document.getElementById(id);
  if (!el) return;
  el.value = state.cfg[cfgKey];
  el.addEventListener("change", () => {
    state.cfg[cfgKey] = el.value;
    requestDraw();
    scheduleSync();
  });
}

function _installCheckbox(id, cfgKey) {
  const el = document.getElementById(id);
  if (!el) return;
  el.checked = !!state.cfg[cfgKey];
  el.addEventListener("change", () => {
    state.cfg[cfgKey] = el.checked;
    requestDraw();
    scheduleSync();
  });
}

function _installShowSourceToggle() {
  const el = document.getElementById("showSourceImage");
  if (!el) return;
  el.checked = !!state.showSourceImage;
  el.addEventListener("change", () => {
    state.showSourceImage = el.checked;
    requestDraw();
  });
}

function _installOutputPath() {
  const el = document.getElementById("outputPath");
  if (!el) return;
  el.value = state.cfg.outputPath || "/tmp/watermarked.kra";
  el.addEventListener("input", () => {
    _outputPathUserEdited = true;
    state.cfg.outputPath = el.value;
    scheduleSync();
  });
}

/* ==========================================================================
   BUTTONS
   ========================================================================== */

function _installButtons() {
  const fitBtn = document.getElementById("fitBtn");
  const genBtn = document.getElementById("generateBtn");
  if (fitBtn) fitBtn.addEventListener("click", () => {
    fitToViewport();
    requestDraw();
  });
  if (genBtn) genBtn.addEventListener("click", _generateKra);
}

async function _generateKra() {
  if (!state.sourceWidth || !state.sourceHeight) {
    flashStatus("Load a source first", "warn");
    return;
  }
  if (!state.watermarkImg) {
    flashStatus("Load a watermark first", "warn");
    return;
  }
  const outputPath = (state.cfg.outputPath || "").trim();
  if (!outputPath) {
    flashStatus("No output path", "warn");
    return;
  }

  flashStatus("Generating .kra\u2026", "");

  const body = {
    source_kind:    state.sourceKind,
    source_kra_b64: state.sourceKind === "kra" ? state.sourceDataUrl : "",
    source_width:   state.sourceWidth,
    source_height:  state.sourceHeight,
    watermark_b64:  _extractBase64(state.watermarkDataUrl),
    cfg:            state.cfg,
    output_path:    outputPath,
  };

  try {
    const res = await fetch("/generate_kra", {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify(body),
    });
    const data = await res.json();
    if (data && data.success) {
      flashStatus(data.message || "saved", "ok");
      if (data.watermark) {
        const w = data.watermark;
        console.log("[generate] watermark placed at",
                    `${w.x},${w.y} ${w.w}\u00d7${w.h}`);
      }
    } else {
      flashStatus("Failed: " + ((data && data.message) || "unknown"), "bad");
    }
  } catch (e) {
    flashStatus("Request failed: " + e.message, "bad");
  }
}

function _extractBase64(dataUrl) {
  if (!dataUrl) return "";
  const i = dataUrl.indexOf(",");
  return i >= 0 ? dataUrl.slice(i + 1) : dataUrl;
}

/* ==========================================================================
   REFRESH ALL CONFIG INPUTS FROM STATE
   ========================================================================== */

export function _refreshAllConfigInputs() {
  for (const [domId, cfgKey, kind] of CFG_SCRUB) {
    const el = document.getElementById(domId);
    if (el) el.value = _formatNum(state.cfg[cfgKey], kind);
  }

  const rotEl = document.getElementById("rotationSel");
  if (rotEl) rotEl.value = String(state.cfg.rotation || 0);

  const anchorEl = document.getElementById("anchorSel");
  if (anchorEl) anchorEl.value = state.cfg.anchor || "bottom_right";

  for (const [id, key] of [
    ["sizeModeSel",  "sizeMode"],
    ["sizeRefSel",   "sizeReference"],
    ["embedModeSel", "sourceEmbedMode"],
  ]) {
    const el = document.getElementById(id);
    if (el) el.value = state.cfg[key];
  }
  for (const [id, key] of [
    ["flipH", "flipH"],
    ["flipV", "flipV"],
  ]) {
    const el = document.getElementById(id);
    if (el) el.checked = !!state.cfg[key];
  }
  const outEl = document.getElementById("outputPath");
  if (outEl) outEl.value = state.cfg.outputPath || "";
}

export function refreshSourceAndWatermarkUI() {
  _updateSourceUI();
  _updateWatermarkUI();
  _updateGenerateHint();
}

/* ==========================================================================
   INSTALL
   ========================================================================== */

export function installPanelBindings() {
  _installDropTargets();
  _installClearButtons();
  _installShowSourceToggle();
  _installConfigScrubs();
  _installRotationSelect();
  _installDropdown("anchorSel",    "anchor");
  _installDropdown("sizeModeSel",  "sizeMode");
  _installDropdown("sizeRefSel",   "sizeReference");
  _installDropdown("embedModeSel", "sourceEmbedMode");
  _installCheckbox("flipH", "flipH");
  _installCheckbox("flipV", "flipV");
  _installOutputPath();
  _installButtons();

  refreshSourceAndWatermarkUI();
  _refreshAllConfigInputs();

  window.addEventListener("wm-cfg-changed", () => {
    _refreshAllConfigInputs();
    scheduleSync();
  });
}
"""