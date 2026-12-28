"""
wm_panel.py — DOM bindings for the panel.

Handles:
  · source dropzone (accepts .kra or image; image preview is session-only)
  · watermark dropzone (accepts image)
  · clear buttons for both
  · Show-source toggle (enabled only for image sources)
  · X/Y unit dropdown (px / 0..1 of travel) — auto-converts X/Y values on
    change to preserve the visual position
  · Snap-to-center checkbox (gates guide lines + middle-third position
    snap on drag release)
  · Snap-to-boundaries checkbox (gates edge position snap on drag
    release)
  · X / Y scrubs (float, so 0..1 fraction values work)
  · sizeValue / opacity scrubs
  · anchor / sizeMode / sizeReference / embedMode dropdowns
  · rotation select (0/90/180/270 — parsed to a NUMBER before write)
  · flipH / flipV checkboxes
  · output path text input (auto-derives from source name on load)
  · Fit button, Generate .kra button
  · wm-cfg-changed listener (resyncs panel after drag release)

ANCHOR IS MANUAL
================
`cfg.anchor` is set ONLY by the anchor dropdown's change handler.  No
auto-assignment:
  · drag release does not change anchor (see wm_core.js,
    POSITIONING — ANCHOR IS MANUAL)
  · field edit does not change anchor (no _unsnapAxis)
  · snap toggles only affect the position (via positionToAnchorMargins),
    not the anchor

If the anchor's component for an axis is center-type (`center_h` /
`center_v`), field edits to that axis's margin have no visual effect —
the anchor ignores the margin.  That is the expected behavior of
center anchors.  To make both fields effective, pick a corner anchor
from the dropdown.

FIELD WRITES ARE RAW
====================
Field edits apply the value literally.  No anchor promotion, no snap.

Additionally, a field write clears `state.dragPosition` — the transient
drag position that `_currentWmRect()` (wm_view.js) prefers over the
computed position during an active drag.  If a `mouseup` was lost (drag
out of window, tab switch, exception mid-release), `dragPosition` can
be left stuck and would override the field value indefinitely — that's
the "field edits don't move it until I drag" symptom.  Clearing it on
every margin field write means the field is authoritative again: even
if dragPosition was stuck, the first field edit takes effect.

Write-time guards:
  · NaN / invalid input (empty field, non-numeric text) is rejected —
    the field restores the last valid value and no state change
    happens.  Prevents a NaN margin from making the watermark
    un-hittable (NaN positions break the drag hit test).

  · Percent mode is clamped to [0, 1] on write — 0 = flush at anchor,
    1 = flush at opposite.  Prevents off-canvas field edits (an
    off-canvas watermark can't be dragged back — hit test fails).

  · Absolute mode is not clamped to [0, 1] — pixel precision.

UNIT CONVERSION ON MODE CHANGE
==============================
`cfg.marginMode` selects between "absolute" (px) and "percent" (0..1 of
travel).  When the user switches, we convert the X/Y values to preserve
the visual position:

    absolute → percent:  new = old / (W - wmW)  (or H - wmH)
    percent  → absolute: new = old * (W - wmW)

Skipped when there's no source or watermark.

DISPLAY
=======
The X and Y fields each have a `<span class="margin-unit">` suffix
showing `px` or `0..1`, driven by `_updateMarginModeUI()`.  A hint
below the fields spells out the semantics in the active mode.
"""

WM_PANEL_JS = r"""
import {
  state, requestDraw, fileToDataUrl, loadImageFromDataUrl,
  arrayBufferToBase64, computeWatermarkRect,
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
      state.sourceDataUrl    = "";
      state.sourceImg        = img;
      state.sourceImgDataUrl = dataUrlFull;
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
   NUMERIC SCRUBS
   ==========================================================================
   Field writes are raw — the value is applied literally, with no anchor
   promotion and no snap.  Percent mode clamps to [0, 1] to prevent
   off-canvas placements; absolute mode is unclamped.  NaN / invalid
   input is rejected.

   For margin fields, `state.dragPosition` is cleared on write — a
   field edit is an explicit override and must discard any stuck drag
   state (see the module docstring, FIELD WRITES ARE RAW). */

const CFG_SCRUB = [
  ["marginX",  "marginX",  "float", 0.01, 0.01, -10000, 10000],
  ["marginY",  "marginY",  "float", 0.01, 0.01, -10000, 10000],
  ["sizeValue","sizeValue","float", 0.005,0.05, 0.001,  100000],
  ["opacity",  "opacity",  "float", 0.5,  1,    0,      100],
];

function _formatNum(v, kind) {
  if (kind === "int") return String(Math.round(v));
  const f = Number(v);
  if (!Number.isFinite(f)) return "0";
  return String(Math.round(f * 10000) / 10000);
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
        let v = kind === "int" ? Math.round(Number(raw)) : Number(raw);
        // NaN guard — empty or non-numeric input becomes NaN.
        // Restore last valid value, no state change.
        if (!Number.isFinite(v)) {
          el.value = _formatNum(state.cfg[cfgKey], kind);
          return;
        }
        if (min !== null && v < min) v = min;
        if (max !== null && v > max) v = max;

        // Percent-mode clamp for margin fields — prevents off-canvas
        // field edits.  Absolute mode is not clamped to [0,1].
        const isMargin = (cfgKey === "marginX" || cfgKey === "marginY");
        if (isMargin && state.cfg.marginMode === "percent") {
          if (v < 0) v = 0;
          if (v > 1) v = 1;
        }

        state.cfg[cfgKey] = v;

        // Field edit is an explicit override — clear any stuck drag
        // position so the position reflects the field value, not a
        // stale dragPosition from a previous drag whose mouseup was
        // lost.  See the module docstring, FIELD WRITES ARE RAW.
        if (isMargin) {
          state.dragPosition = null;
        }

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
   ========================================================================== */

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
   X/Y UNIT DISPLAY — updates the unit suffix + hint based on mode
   ========================================================================== */

function _updateMarginModeUI() {
  const isPct   = state.cfg.marginMode === "percent";
  const xUnitEl = document.getElementById("marginXUnit");
  const yUnitEl = document.getElementById("marginYUnit");
  const hintEl  = document.getElementById("marginHint");

  if (xUnitEl) xUnitEl.textContent = isPct ? "0..1" : "px";
  if (yUnitEl) yUnitEl.textContent = isPct ? "0..1" : "px";

  if (hintEl) {
    if (isPct) {
      hintEl.innerHTML =
        '<span class="hl">0</span> = flush at anchor edge, ' +
        '<span class="hl">0.5</span> = centered, ' +
        '<span class="hl">1</span> = flush at opposite edge.  ' +
        'Fraction of available travel (canvas minus watermark).';
    } else {
      hintEl.innerHTML = 'Pixel distance from the anchor\'s edge.';
    }
  }
}

/* ==========================================================================
   X/Y UNIT SELECT (with auto-conversion)
   ========================================================================== */

const _r4 = (v) => Math.round(v * 10000) / 10000;

function _convertMargin(oldMode, newMode, val, axisLen, wmSize) {
  if (oldMode === newMode) return val;
  const travel = axisLen - wmSize;
  if (oldMode === "absolute" && newMode === "percent") {
    return travel > 0 ? _r4(val / travel) : 0;
  }
  if (oldMode === "percent" && newMode === "absolute") {
    return travel > 0 ? _r4(val * travel) : 0;
  }
  return val;
}

function _installMarginModeSelect() {
  const el = document.getElementById("marginModeSel");
  if (!el) return;
  el.value = state.cfg.marginMode || "absolute";
  el.addEventListener("change", () => {
    const oldMode = state.cfg.marginMode || "absolute";
    const newMode = el.value;
    if (oldMode === newMode) return;

    const W = state.sourceWidth || 0;
    const H = state.sourceHeight || 0;
    if (W > 0 && H > 0 && state.watermarkImg) {
      const rect = computeWatermarkRect(
        state.cfg, W, H,
        state.watermarkImg.width, state.watermarkImg.height,
      );
      if (rect) {
        state.cfg.marginX = _convertMargin(oldMode, newMode, state.cfg.marginX, W, rect.w);
        state.cfg.marginY = _convertMargin(oldMode, newMode, state.cfg.marginY, H, rect.h);
      }
    }

    state.cfg.marginMode = newMode;
    _updateMarginModeUI();
    _refreshAllConfigInputs();
    requestDraw();
    scheduleSync();
  });
}

/* ==========================================================================
   DROPDOWNS + CHECKBOXES + TOGGLES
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
    ["marginModeSel", "marginMode"],
    ["sizeModeSel",   "sizeMode"],
    ["sizeRefSel",    "sizeReference"],
    ["embedModeSel",  "sourceEmbedMode"],
  ]) {
    const el = document.getElementById(id);
    if (el) el.value = state.cfg[key];
  }
  for (const [id, key] of [
    ["flipH", "flipH"],
    ["flipV", "flipV"],
    ["snapToCenter", "snapToCenter"],
    ["snapToBoundaries", "snapToBoundaries"],
  ]) {
    const el = document.getElementById(id);
    if (el) el.checked = !!state.cfg[key];
  }
  const outEl = document.getElementById("outputPath");
  if (outEl) outEl.value = state.cfg.outputPath || "";

  _updateMarginModeUI();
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
  _installMarginModeSelect();
  _installDropdown("anchorSel",    "anchor");
  _installDropdown("sizeModeSel",  "sizeMode");
  _installDropdown("sizeRefSel",   "sizeReference");
  _installDropdown("embedModeSel", "sourceEmbedMode");
  _installCheckbox("flipH", "flipH");
  _installCheckbox("flipV", "flipV");
  _installCheckbox("snapToCenter", "snapToCenter");
  _installCheckbox("snapToBoundaries", "snapToBoundaries");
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