"""
tgen_panel.py — DOM bindings for the panel.

Handles:
  · font list fetching + search + dropdown + selection
  · recent-fonts dropdown (custom menu; each item rendered in its own
    typeface, trigger shows current font in its own typeface)
  · text input
  · numeric scrubs (fontSize, lineSpacing, letterSpacing, strokeWidth,
    shadowOffsetX/Y, padding, bgOpacity, overallOpacity, exportScale)
  · text alignment select
  · color fields (text, bg, stroke, shadow) with picker sync +
    color normalization
  · shadow enabled checkbox
  · Export PNG + Copy to clipboard
  · Fit button
  · initial refresh + font load

Font changes do NOT call fitToViewport() — the user's zoom/pan is
preserved across font switches.  Fit runs only on boot (via
_applyLoadedState) or when the user presses F / the Fit button.

Opacity fields:
  · bgOpacity      (0–100) — affects only the background fill
  · overallOpacity (0–100) — whole-image opacity, destination-in

Exports used by tgen_state.js:
    _refreshAllConfigInputs
    _refreshFontSelection
"""

TGEN_PANEL_JS = r"""
import { state, requestDraw } from "./tgen_core.js";
import {
  invalidateRender, getRenderResult, renderTextToCanvas,
  ensureFontLoaded, isFontLoaded, fontFamilyName,
} from "./tgen_render.js";
import { fitToViewport } from "./tgen_view.js";
import { scheduleSync } from "./tgen_state.js";
import { flashStatus, _installScrubInput } from "./pgkit/panel_core.js";

/* ==========================================================================
   FONT LIST + SEARCH + SELECTION + RECENT HISTORY (DROPDOWN)
   ========================================================================== */

const MAX_RECENT_FONTS = 10;

let _allFonts = [];
let _fontFilter = "";

function _findFontById(id) {
  return _allFonts.find(f => f.id === id) || null;
}

function _fontLabel(font) {
  const family = font.family || "?";
  const style  = (font.style || "").trim();
  if (!style || /^regular$/i.test(style)) return family;
  return `${family} ${style}`;
}

function _styleMeta(font) {
  const style = (font.style || "").trim();
  if (!style || /^regular$/i.test(style)) return "";
  return style;
}

function _pushRecentFont(fontId) {
  const cur = state.recentFonts || [];
  state.recentFonts = [fontId, ...cur.filter(id => id !== fontId)]
    .slice(0, MAX_RECENT_FONTS);
}

/* ---- recent dropdown: render ---- */

function _renderRecentFonts() {
  const trigger = document.getElementById("recentTrigger");
  const label   = document.getElementById("recentTriggerLabel");
  const menu    = document.getElementById("recentMenu");
  if (!trigger || !label || !menu) return;

  const list = (state.recentFonts || [])
    .map(id => _findFontById(id))
    .filter(Boolean);

  // ---- trigger label: current font in its own typeface ----
  const curFont = _findFontById(state.cfg.fontId);
  if (curFont) {
    label.textContent = _fontLabel(curFont);
    label.classList.remove("placeholder");
    label.style.fontFamily = `"${fontFamilyName(curFont.id)}", sans-serif`;
    trigger.title = curFont.family + (curFont.style ? ` (${curFont.style})` : "");
  } else {
    label.textContent = list.length ? "Recent fonts" : "no recent fonts";
    label.classList.add("placeholder");
    label.style.fontFamily = "";
    trigger.title = "";
  }

  // ---- menu items ----
  menu.innerHTML = "";
  if (list.length === 0) {
    const empty = document.createElement("div");
    empty.className = "recent-empty";
    empty.textContent = "no recent fonts yet — pick one above";
    menu.appendChild(empty);
    return;
  }

  for (const font of list) {
    const item = document.createElement("button");
    item.type = "button";
    item.className = "recent-item";
    if (font.id === state.cfg.fontId) item.classList.add("current");

    const nameEl = document.createElement("span");
    nameEl.className = "recent-item-name";
    nameEl.textContent = font.family;
    nameEl.style.fontFamily = `"${fontFamilyName(font.id)}", sans-serif`;
    item.appendChild(nameEl);

    const meta = _styleMeta(font);
    if (meta) {
      const metaEl = document.createElement("span");
      metaEl.className = "recent-item-meta";
      metaEl.textContent = meta;
      item.appendChild(metaEl);
    }

    item.title = font.family + (font.style ? ` (${font.style})` : "");
    item.addEventListener("click", () => {
      _selectFont(font.id);
      _closeRecentMenu();
    });
    menu.appendChild(item);

    // Preload so the item renders in its own typeface.  The browser
    // reflows when document.fonts.add() registers the FontFace.
    if (!isFontLoaded(font.id)) {
      ensureFontLoaded(font.id).catch(() => {});
    }
  }
}

/* ---- recent dropdown: open / close ---- */

function _openRecentMenu() {
  const menu = document.getElementById("recentMenu");
  const dd   = document.getElementById("recentDropdown");
  if (!menu || !dd) return;
  menu.hidden = false;
  dd.classList.add("open");
}

function _closeRecentMenu() {
  const menu = document.getElementById("recentMenu");
  const dd   = document.getElementById("recentDropdown");
  if (!menu || !dd) return;
  menu.hidden = true;
  dd.classList.remove("open");
}

function _installRecentDropdown() {
  const trigger = document.getElementById("recentTrigger");
  const dd      = document.getElementById("recentDropdown");
  const menu    = document.getElementById("recentMenu");
  if (!trigger || !dd || !menu) return;

  trigger.addEventListener("click", (ev) => {
    ev.stopPropagation();
    if (menu.hidden) _openRecentMenu();
    else _closeRecentMenu();
  });

  document.addEventListener("click", (ev) => {
    if (!dd.contains(ev.target)) _closeRecentMenu();
  });

  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") _closeRecentMenu();
  });
}

/* ---- selection ---- */

async function _selectFont(fontId) {
  if (!fontId || fontId === state.cfg.fontId) return;

  _pushRecentFont(fontId);
  state.cfg.fontId = fontId;

  const sel = document.getElementById("fontSel");
  if (sel && sel.value !== fontId) sel.value = fontId;

  invalidateRender();
  _updateFontMeta();
  _renderRecentFonts();
  requestDraw();
  scheduleSync();

  try {
    await ensureFontLoaded(fontId);
    invalidateRender();
    _updateFontMeta();
    _renderRecentFonts();
    requestDraw();
  } catch (e) {
    flashStatus("Font load failed: " + e.message, "bad");
  }
  // NOTE: no fitToViewport() here — preserve user's zoom/pan across font switches
}

/* ---- main dropdown (all fonts) ---- */

async function _loadFonts() {
  try {
    const resp = await fetch("/fonts", {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    "{}",
    });
    const data = await resp.json();
    if (!data.success) throw new Error(data.message || "fetch failed");
    _allFonts = data.fonts || [];
  } catch (e) {
    console.error("[fonts] load failed:", e);
    _allFonts = [];
    flashStatus("Could not load fonts: " + e.message, "bad");
  }
  _populateFontDropdown();
}

function _populateFontDropdown() {
  const sel = document.getElementById("fontSel");
  if (!sel) return;
  const prevValue = sel.value;
  sel.innerHTML = "";

  const filter = _fontFilter.toLowerCase();
  const filtered = filter
    ? _allFonts.filter(f =>
        f.family.toLowerCase().includes(filter) ||
        (f.style || "").toLowerCase().includes(filter))
    : _allFonts;

  const byFamily = new Map();
  for (const f of filtered) {
    if (!byFamily.has(f.family)) byFamily.set(f.family, []);
    byFamily.get(f.family).push(f);
  }

  for (const [family, faces] of byFamily) {
    if (faces.length === 1) {
      const opt = document.createElement("option");
      opt.value = faces[0].id;
      opt.textContent = family + (faces[0].style ? ` (${faces[0].style})` : "");
      sel.appendChild(opt);
    } else {
      const group = document.createElement("optgroup");
      group.label = family;
      for (const face of faces) {
        const opt = document.createElement("option");
        opt.value = face.id;
        opt.textContent = face.style || "Regular";
        group.appendChild(opt);
      }
      sel.appendChild(group);
    }
  }

  if (prevValue && sel.querySelector(`option[value="${prevValue}"]`)) {
    sel.value = prevValue;
  }
}

function _updateFontMeta() {
  const meta = document.getElementById("fontMeta");
  if (!meta) return;
  const fontId = state.cfg.fontId;
  const font = _findFontById(fontId);
  if (!font) {
    meta.textContent = _allFonts.length === 0
      ? "no fonts found — check fc-list / FONT_DIR"
      : "no font selected";
    return;
  }
  const loaded = isFontLoaded(fontId)
    ? '<span class="hl">✓ loaded</span>'
    : '<span class="warn">loading…</span>';
  meta.innerHTML =
    `<span class="hl">${_escapeHtml(font.family)}</span>` +
    (font.style ? ` · ${_escapeHtml(font.style)}` : "") +
    ` · ${loaded}`;
}

function _escapeHtml(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

export function _refreshFontSelection() {
  const sel = document.getElementById("fontSel");
  if (!sel) return;

  if (state.cfg.fontId && sel.querySelector(`option[value="${state.cfg.fontId}"]`)) {
    sel.value = state.cfg.fontId;
  } else if (_allFonts.length > 0) {
    sel.value = _allFonts[0].id;
    state.cfg.fontId = _allFonts[0].id;
  }
  _updateFontMeta();
  _renderRecentFonts();
}

async function _ensureCurrentFontLoaded() {
  const fontId = state.cfg.fontId;
  if (!fontId) return;
  try {
    await ensureFontLoaded(fontId);
    invalidateRender();
    _updateFontMeta();
    _renderRecentFonts();
    requestDraw();
  } catch (e) {
    flashStatus("Font load failed: " + e.message, "bad");
  }
}

function _installFontControls() {
  const search = document.getElementById("fontSearch");
  if (search) {
    search.addEventListener("input", () => {
      _fontFilter = search.value;
      _populateFontDropdown();
    });
  }

  const sel = document.getElementById("fontSel");
  if (sel) {
    sel.addEventListener("change", () => _selectFont(sel.value));
  }
}

/* ==========================================================================
   TEXT INPUT
   ========================================================================== */

function _installTextInput() {
  const el = document.getElementById("textInput");
  if (!el) return;
  el.value = state.text;
  el.addEventListener("input", () => {
    state.text = el.value;
    invalidateRender();
    requestDraw();
    scheduleSync();
  });
}

/* ==========================================================================
   NUMERIC SCRUBS
   ========================================================================== */

const CFG_SCRUB = [
  ["fontSize",       "fontSize",       "float", 0.5,   1,    8,    1000],
  ["lineSpacing",    "lineSpacing",    "float", 0.01,  0.05, 0.5,  3.0],
  ["letterSpacing",  "letterSpacing",  "float", 0.1,   1,    -50,  100],
  ["bgOpacity",      "bgOpacity",      "float", 0.5,   1,    0,    100],
  ["overallOpacity", "overallOpacity", "float", 0.5,   1,    0,    100],
  ["strokeWidth",    "strokeWidth",    "float", 0.05,  1,    0,    50],
  ["shadowOffsetX",  "shadowOffsetX",  "float", 0.1,   1,    -50,  50],
  ["shadowOffsetY",  "shadowOffsetY",  "float", 0.1,   1,    -50,  50],
  ["padding",        "padding",        "float", 0.5,   1,    0,    500],
  ["exportScale",    "exportScale",    "float", 0.01,  0.05, 0.1,  4],
];

function _formatNum(v, kind) {
  if (kind === "int") return String(Math.round(v));
  const f = Number(v);
  return String(Number.isFinite(f) ? Math.round(f * 100) / 100 : 0);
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
        invalidateRender();
        requestDraw();
        scheduleSync();
      },
    };
    if (snapStep !== null) scrubCfg.snapStep = snapStep;

    _installScrubInput(el, scrubCfg);
  }
}

/* ==========================================================================
   TEXT ALIGN
   ========================================================================== */

function _installAlignSelect() {
  const el = document.getElementById("textAlign");
  if (!el) return;
  el.value = state.cfg.textAlign;
  el.addEventListener("change", () => {
    state.cfg.textAlign = el.value;
    invalidateRender();
    requestDraw();
    scheduleSync();
  });
}

/* ==========================================================================
   COLOR FIELDS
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

function _normalizeColorInput(raw, { allowTransparent = false, allowEmpty = false } = {}) {
  let s = String(raw || "").trim();
  if (!s) return allowEmpty || allowTransparent ? "" : null;
  if (allowTransparent && s.toLowerCase() === "transparent") return "transparent";
  if (/^[0-9a-fA-F]{6}$/.test(s) || /^[0-9a-fA-F]{3}$/.test(s)) {
    s = "#" + s;
  }
  const result = _bgProbeFillStyle(s);
  if (result === "#010203" && s !== "#010203") return null;
  return s;
}

function _syncColorPicker(pickerEl, cssColor) {
  if (!pickerEl) return;
  if (!cssColor || cssColor === "transparent") {
    pickerEl.value = "#000000";
    return;
  }
  const result = _bgProbeFillStyle(cssColor);
  const hexMatch = result.match(/^#([0-9a-f]{6})$/i);
  if (hexMatch) {
    pickerEl.value = "#" + hexMatch[1];
    return;
  }
  const rgbMatch = result.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)/);
  if (rgbMatch) {
    const hex = [rgbMatch[1], rgbMatch[2], rgbMatch[3]]
      .map(n => parseInt(n, 10).toString(16).padStart(2, "0"))
      .join("");
    pickerEl.value = "#" + hex;
  }
}

function _installColorField(textId, pickerId, cfgKey, opts = {}) {
  const textEl   = document.getElementById(textId);
  const pickerEl = document.getElementById(pickerId);
  if (!textEl || !pickerEl) return;

  textEl.value = state.cfg[cfgKey] || "";
  _syncColorPicker(pickerEl, state.cfg[cfgKey]);

  textEl.addEventListener("input", () => {
    const normalized = _normalizeColorInput(textEl.value, opts);
    if (normalized === null) return;
    state.cfg[cfgKey] = normalized;
    if (normalized && normalized !== "transparent") {
      _syncColorPicker(pickerEl, normalized);
    }
    invalidateRender();
    requestDraw();
    scheduleSync();
  });

  pickerEl.addEventListener("input", () => {
    state.cfg[cfgKey] = pickerEl.value;
    textEl.value = pickerEl.value;
    invalidateRender();
    requestDraw();
    scheduleSync();
  });
}

function _installColorFields() {
  _installColorField("textColor",    "textColorPicker",    "textColor");
  _installColorField("bgColor",      "bgColorPicker",      "bgColor",
                     { allowTransparent: true, allowEmpty: true });
  _installColorField("strokeColor",  "strokeColorPicker",  "strokeColor",
                     { allowEmpty: true });
  _installColorField("shadowColor",  "shadowColorPicker",  "shadowColor");
}

/* ==========================================================================
   SHADOW CHECKBOX
   ========================================================================== */

function _installShadowCheckbox() {
  const el = document.getElementById("shadowEnabled");
  if (!el) return;
  el.checked = !!state.cfg.shadowEnabled;
  el.addEventListener("change", () => {
    state.cfg.shadowEnabled = el.checked;
    invalidateRender();
    requestDraw();
    scheduleSync();
  });
}

/* ==========================================================================
   BUTTONS
   ========================================================================== */

function _installButtons() {
  const fitBtn    = document.getElementById("fitBtn");
  const exportBtn = document.getElementById("exportBtn");
  const copyBtn   = document.getElementById("copyBtn");

  if (fitBtn) fitBtn.addEventListener("click", () => {
    fitToViewport();
    requestDraw();
  });
  if (exportBtn) exportBtn.addEventListener("click", _exportPattern);
  if (copyBtn)   copyBtn.addEventListener("click", _copyToClipboard);
}

function _exportFilename() {
  const text = (state.text || "").trim();
  if (!text) return "text.png";
  const snippet = text.split("\n")[0]
    .replace(/[^a-zA-Z0-9]/g, "_")
    .replace(/_+/g, "_")
    .replace(/^_|_$/g, "")
    .slice(0, 30);
  return snippet ? `text_${snippet}.png` : "text.png";
}

async function _exportPattern() {
  if (!getRenderResult()) {
    flashStatus("Nothing to export — load a font and enter text", "warn");
    return;
  }

  const scale = Math.max(0.1, Math.min(4, state.cfg.exportScale || 1));
  const scaledCfg = {
    ...state.cfg,
    fontSize:       state.cfg.fontSize       * scale,
    strokeWidth:    state.cfg.strokeWidth    * scale,
    shadowOffsetX:  state.cfg.shadowOffsetX  * scale,
    shadowOffsetY:  state.cfg.shadowOffsetY  * scale,
    letterSpacing:  state.cfg.letterSpacing  * scale,
    padding:        state.cfg.padding        * scale,
  };
  const result = renderTextToCanvas(state.text, scaledCfg);

  return new Promise((resolve) => {
    result.canvas.toBlob((blob) => {
      if (!blob) { flashStatus("Export failed", "bad"); resolve(); return; }
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = _exportFilename();
      a.style.display = "none";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      flashStatus(`Exported ${result.width}×${result.height}`, "ok");
      resolve();
    }, "image/png");
  });
}

async function _copyToClipboard() {
  const result = getRenderResult();
  if (!result) { flashStatus("Nothing to copy", "warn"); return; }

  const blob = await new Promise(resolve =>
    result.canvas.toBlob(resolve, "image/png"));
  if (!blob) { flashStatus("Copy failed", "bad"); return; }

  try {
    await navigator.clipboard.write([
      new ClipboardItem({ "image/png": blob }),
    ]);
    flashStatus("Copied to clipboard", "ok");
  } catch (e) {
    flashStatus("Copy failed: " + e.message, "bad");
  }
}

/* ==========================================================================
   REFRESH ALL CONFIG INPUTS FROM STATE
   ========================================================================== */

export function _refreshAllConfigInputs() {
  const textInput = document.getElementById("textInput");
  if (textInput) textInput.value = state.text;

  for (const [domId, cfgKey, kind] of CFG_SCRUB) {
    const el = document.getElementById(domId);
    if (el) el.value = _formatNum(state.cfg[cfgKey], kind);
  }

  const alignSel = document.getElementById("textAlign");
  if (alignSel) alignSel.value = state.cfg.textAlign;

  _refreshColorField("textColor",   "textColorPicker",   "textColor");
  _refreshColorField("bgColor",     "bgColorPicker",     "bgColor");
  _refreshColorField("strokeColor", "strokeColorPicker", "strokeColor");
  _refreshColorField("shadowColor", "shadowColorPicker", "shadowColor");

  const shadowChk = document.getElementById("shadowEnabled");
  if (shadowChk) shadowChk.checked = !!state.cfg.shadowEnabled;
}

function _refreshColorField(textId, pickerId, cfgKey) {
  const textEl   = document.getElementById(textId);
  const pickerEl = document.getElementById(pickerId);
  const v = state.cfg[cfgKey] || "";
  if (textEl) textEl.value = v;
  _syncColorPicker(pickerEl, v);
}

/* ==========================================================================
   INSTALL
   ========================================================================== */

export async function installPanelBindings() {
  _installFontControls();
  _installRecentDropdown();
  _installTextInput();
  _installConfigScrubs();
  _installAlignSelect();
  _installColorFields();
  _installShadowCheckbox();
  _installButtons();

  await _loadFonts();
  _refreshAllConfigInputs();
  _refreshFontSelection();

  if (state.cfg.fontId) {
    _ensureCurrentFontLoaded();
  }
}
"""