"""
tbox_formats.py — format bundle panel, drag-drop, character ranges.

New in this round: `refreshBundleUI()` — re-render the bundle list and
editor from the current state.  Called from `tbox_state._applyLoadedState`
after server state is applied, so the panel reflects the loaded bundles
and per-item assignments.

Exports: `installFormatPanel`, `installFormatPanelAndFonts`,
`addFormatBundle`, `deleteFormatBundle`, `assignParagraphBundle`,
`applyBundleField`, `applyCharacterBundleToWord`, `findBundle`,
`membersOf`, `detachSelected`, `setCoreForFormats`,
`handleBundleDragOverCanvas`, `handleBundleDropOnCanvas`,
`refreshBundleUI`.
"""

FORMATS_JS = r"""
/* Format bundles — panel UI, drag-drop, character ranges. */

import { board, hitTestWordBox, wordRangeAt } from "./tbox_core.js";
import { _syncEditor as _syncItemEditor } from "./tbox_panel_fields.js";
import { syncItemList } from "./tbox_panel_lists.js";
import { pgkitNotifyAll, pgkitNotifyLocal } from "./pgkit/remote_client.js";
import { flashStatus, _installScrubInput } from "./pgkit/panel_core.js";
import { showFontPicker, loadFonts } from "./tbox_fonts.js";
import { scheduleSync } from "./tbox_state.js";

const PARAGRAPH_KEYS = [
  "fontFamily", "fontSize", "color",
];

const CHARACTER_KEYS = [
  "fontFamily", "fontSize", "color",
];

const DEFAULT_FORMAT = {
  fontFamily: "sans-serif",
  fontSize:   12,
  color:      "#000000",
};

/* ==========================================================================
   Unified per-item patch queue
   ========================================================================== */

const PATCH_DEBOUNCE_MS = 250;
const _pendingPatches = new Map();
let   _patchFlushTimer = null;

function _queuePatch(itemId, kind, payload) {
  let entry = _pendingPatches.get(itemId);
  if (!entry) {
    entry = { fields: {}, characterRanges: undefined };
    _pendingPatches.set(itemId, entry);
  }
  if (kind === "field") {
    Object.assign(entry.fields, payload);
  } else if (kind === "char") {
    entry.characterRanges = payload;
  }
  if (_patchFlushTimer) clearTimeout(_patchFlushTimer);
  _patchFlushTimer = setTimeout(_flushPatches, PATCH_DEBOUNCE_MS);
}

async function _flushPatches() {
  _patchFlushTimer = null;
  const entries = Array.from(_pendingPatches.entries());
  _pendingPatches.clear();
  for (const [itemId, entry] of entries) {
    const item = board.items.find(i => i.id === itemId);
    if (!item) continue;
    const patch = { ...entry.fields };
    if (entry.characterRanges !== undefined) {
      patch.character_ranges = entry.characterRanges;
    }
    if (Object.keys(patch).length === 0) continue;
    await _sendPatch(item, patch);
  }
}

async function _sendPatch(item, patch) {
  try {
    const res = await fetch("/krita/patch_text", {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        document_path: item.documentPath,
        layer_name:    item.layerName,
        text_index:    item.textIndex,
        patch,
      }),
    });
    const data = await res.json();
    if (!data || !data.success) {
      console.error("[fmt] patch failed:",
        (data && data.message) || "unknown");
    }
  } catch (e) {
    console.error("[fmt] patch failed:", e.message);
  }
}

/* ==========================================================================
   Bundle helpers
   ========================================================================== */

export function findBundle(id) {
  return board.formatBundles.find(b => b.id === id) || null;
}

export function membersOf(bundle) {
  if (!bundle) return [];
  if (bundle.mode === "paragraph") {
    return board.items.filter(it => it.paragraphFormatId === bundle.id);
  }
  return board.items.filter(it =>
    (it.characterRanges || []).some(r => r.formatId === bundle.id));
}

function _newId() {
  return "fmt_" + Math.random().toString(36).slice(2, 10);
}

function _bundleStyleForCharacter(bundle) {
  if (!bundle) return null;
  const f = bundle.format;
  const s = {};
  if (f.fontFamily) s.fontFamily = f.fontFamily;
  if (f.fontSize)   s.fontSize   = f.fontSize;
  if (f.color)      s.color      = f.color;
  if (f.fontWeight && f.fontWeight !== "normal") s.fontWeight = f.fontWeight;
  if (f.fontStyle  && f.fontStyle  !== "normal") s.fontStyle  = f.fontStyle;
  if (f.letterSpacing) s.letterSpacing = f.letterSpacing;
  if (f.strokeColor)   s.strokeColor   = f.strokeColor;
  if (f.strokeWidth)   s.strokeWidth   = f.strokeWidth;
  return Object.keys(s).length ? s : null;
}

/* ==========================================================================
   Create / delete / apply
   ========================================================================== */

export function addFormatBundle(mode) {
  const b = {
    id: _newId(),
    name: (mode === "character" ? "Char " : "Para ") +
          (board.formatBundles.filter(x => x.mode === mode).length + 1),
    mode: mode || "paragraph",
    format: {},
  };
  board.formatBundles.push(b);
  board.activeFormatBundleId = b.id;
  _renderBundleList();
  _syncEditor();
  scheduleSync();
  pgkitNotifyAll();
  flashStatus("Created " + b.name + " — edit fields to define it", "ok");
  return b;
}

export function deleteFormatBundle(bundleId) {
  const b = findBundle(bundleId);
  if (!b) return;

  board.formatBundles = board.formatBundles.filter(x => x.id !== bundleId);

  for (const it of board.items) {
    if (it.paragraphFormatId === bundleId) it.paragraphFormatId = "";
    if (it.characterRanges) {
      it.characterRanges = it.characterRanges.filter(r => r.formatId !== bundleId);
      _scheduleCharacterFlush(it);
    }
  }
  if (board.activeFormatBundleId === bundleId) {
    board.activeFormatBundleId = null;
  }

  _renderBundleList();
  _syncEditor();
  syncItemList();
  scheduleSync();
  pgkitNotifyAll();
  flashStatus("Deleted " + b.name, "ok");
}

export function assignParagraphBundle(item, bundleId) {
  const b = findBundle(bundleId);
  item.paragraphFormatId = bundleId || "";
  if (b && b.mode === "paragraph") _applyParagraphBundle(b, item);
  syncItemList();
  scheduleSync();
  pgkitNotifyAll();
}

export function detachSelected() {
  const it = board.items[board.selectedIdx];
  if (!it) return;
  it.paragraphFormatId = "";
  it.characterRanges = [];
  syncItemList();
  scheduleSync();
  pgkitNotifyAll();
}

export function applyBundleField(bundle, key, value) {
  if (key === "name") { bundle.name = String(value); return; }
  if (value === "" || value === undefined || value === null) {
    delete bundle.format[key];
  } else {
    bundle.format[key] = value;
  }
  for (const it of membersOf(bundle)) {
    if (bundle.mode === "paragraph") _applyParagraphBundle(bundle, it);
    else _scheduleCharacterFlush(it);
  }
  _syncEditor();
  scheduleSync();
  pgkitNotifyAll();
}

/* ==========================================================================
   Paragraph apply (minimal — only bundle.format entries)
   ========================================================================== */

function _applyParagraphBundle(bundle, item) {
  if (!bundle) return;
  const fields = {};
  for (const [key, v] of Object.entries(bundle.format)) {
    if (v === null || v === undefined || v === "") continue;
    if (!PARAGRAPH_KEYS.includes(key) &&
        !["alignment", "rotationDeg", "lineHeight", "letterSpacing",
          "fontWeight", "fontStyle", "strokeColor", "strokeWidth",
          "inlineSize"].includes(key)) continue;
    item[key] = v;
    fields[key] = v;
    pgkitNotifyLocal("item." + key);
  }
  if (Object.keys(fields).length > 0) {
    _queuePatch(item.id, "field", fields);
  }
  _syncItemEditor();
}

/* ==========================================================================
   Character apply
   ========================================================================== */

export function applyCharacterBundleToWord(item, wordIdx, bundleId) {
  const b = findBundle(bundleId);
  if (!b || b.mode !== "character") return false;

  const style = _bundleStyleForCharacter(b);
  if (!style) {
    flashStatus("Bundle is empty — set some formatting first", "warn");
    return false;
  }

  const range = wordRangeAt(item, wordIdx);
  if (!range) return false;

  item.characterRanges = item.characterRanges || [];
  item.characterRanges = item.characterRanges.filter(r =>
    !(r.start < range.end && r.end > range.start));
  item.characterRanges.push({
    start: range.start, end: range.end, formatId: bundleId,
  });

  _scheduleCharacterFlush(item);
  scheduleSync();
  pgkitNotifyAll();
  return true;
}

function _scheduleCharacterFlush(item) {
  const ranges = [];
  for (const r of (item.characterRanges || [])) {
    const b = findBundle(r.formatId);
    const style = _bundleStyleForCharacter(b);
    if (!style) continue;
    ranges.push({ start: r.start, end: r.end, style });
  }
  if (ranges.length > 0) {
    _queuePatch(item.id, "char", ranges);
  }
}

/* ==========================================================================
   Drag source — bundle rows set payload
   ========================================================================== */

function _installBundleDragSource(row, bundle) {
  row.draggable = true;
  row.addEventListener("dragstart", (ev) => {
    const payload = { id: bundle.id, mode: bundle.mode };
    ev.dataTransfer.setData(
      "application/x-glyphforge-bundle",
      JSON.stringify(payload),
    );
    ev.dataTransfer.effectAllowed = "copy";
    row.style.opacity = "0.5";
  });
  row.addEventListener("dragend", () => {
    row.style.opacity = "";
    board.dragDropTarget = null;
  });
}

/* ==========================================================================
   Color helpers
   ========================================================================== */

function _normalizeHex(s) {
  if (!s) return null;
  let t = String(s).trim();
  if (t.startsWith("#")) t = t.slice(1);
  if (/^[0-9a-fA-F]{3}$/.test(t)) {
    return "#" + t.split("").map(c => c + c).join("");
  }
  if (/^[0-9a-fA-F]{6}$/.test(t)) {
    return "#" + t;
  }
  return null;
}

/* ==========================================================================
   UI — panel install
   ========================================================================== */

let _editorBuilt = false;

export async function installFormatPanel() {
  const host = document.getElementById("formatBundles");
  if (!host) return;

  host.innerHTML = `
    <div class="row">
      <button id="fmtAddParaBtn" style="flex:1;"
              title="Create a paragraph format bundle (whole-text formatting).">
        + Paragraph
      </button>
      <button id="fmtAddCharBtn" style="flex:1;"
              title="Create a character format bundle (drag onto a word box to apply).">
        + Character
      </button>
    </div>
    <div id="fmtList" class="fmt-list"></div>
    <div id="fmtEditor" class="fmt-editor" hidden>
      <div class="fmt-grid-single">
        <div class="fmt-field">
          <label>Name</label>
          <input type="text" id="fmtName" spellcheck="false">
        </div>
        <div class="fmt-field" data-key="fontFamily">
          <label>Font</label>
          <input type="text" id="fmtFontFamily" spellcheck="false"
                 placeholder="sans-serif">
          <button class="fmt-browse" id="fmtFontBrowse"
                  title="Browse fonts">…</button>
          <button class="fmt-clear" data-clear="fontFamily"
                  title="Unset this field">×</button>
        </div>
        <div class="fmt-field" data-key="fontSize">
          <label>Size</label>
          <input type="text" id="fmtFontSize" class="scrubInput"
                 placeholder="12">
          <button class="fmt-clear" data-clear="fontSize"
                  title="Unset this field">×</button>
        </div>
        <div class="fmt-field" data-key="color">
          <label>Color</label>
          <input type="text" id="fmtColor" spellcheck="false"
                 placeholder="#000000">
          <input type="color" id="fmtColorPicker" title="Pick color">
          <button class="fmt-clear" data-clear="color"
                  title="Unset this field">×</button>
        </div>
      </div>
      <div id="fmtEmptyHint" class="fmt-hint" hidden>
        Nothing set — edit a field to define this bundle.
      </div>
      <div class="row" style="margin-top:8px;">
        <button id="fmtDeleteBtn" class="accent-red" style="flex:1;">
          Delete bundle
        </button>
      </div>
    </div>
  `;

  _editorBuilt = true;

  document.getElementById("fmtAddParaBtn")
    .addEventListener("click", () => addFormatBundle("paragraph"));
  document.getElementById("fmtAddCharBtn")
    .addEventListener("click", () => addFormatBundle("character"));
  document.getElementById("fmtDeleteBtn")
    .addEventListener("click", () => {
      if (board.activeFormatBundleId) deleteFormatBundle(board.activeFormatBundleId);
    });

  document.getElementById("fmtFontBrowse")
    .addEventListener("click", () => {
      const b = findBundle(board.activeFormatBundleId);
      if (!b) return;
      const anchor = document.getElementById("fmtFontFamily");
      showFontPicker(anchor, b.format.fontFamily || "", (font) => {
        applyBundleField(b, "fontFamily", font);
        document.getElementById("fmtFontFamily").value = font;
      });
    });

  _bindText("fmtName", "name", v => String(v));
  _bindText("fmtFontFamily", "fontFamily", v => String(v));
  _installColorField();
  _installScrub("fmtFontSize", "fontSize",
                { rate: 0.5, snapStep: 1, min: 1 });

  host.addEventListener("click", (ev) => {
    const btn = ev.target.closest(".fmt-clear");
    if (!btn) return;
    ev.stopPropagation();
    const key = btn.dataset.clear;
    if (!key) return;
    const b = findBundle(board.activeFormatBundleId);
    if (!b) return;
    applyBundleField(b, key, null);
  });

  _renderBundleList();
  _syncEditor();
}

function _bindText(id, key, parse) {
  const el = document.getElementById(id);
  if (!el) return;
  el.addEventListener("change", () => {
    const b = findBundle(board.activeFormatBundleId);
    if (!b) return;
    if (key === "name") {
      b.name = parse(el.value);
      _renderBundleList();
      _syncEditor();
      scheduleSync();
      return;
    }
    applyBundleField(b, key, parse(el.value));
    _renderBundleList();
  });
}

function _installScrub(id, key, cfg) {
  const el = document.getElementById(id);
  if (!el) return;
  el.value = "";
  _installScrubInput(el, {
    rate: cfg.rate,
    snapStep: cfg.snapStep,
    read: () => {
      const b = findBundle(board.activeFormatBundleId);
      if (!b) return 0;
      const v = (key in b.format) ? b.format[key] : DEFAULT_FORMAT[key];
      return Number(v) || 0;
    },
    write: (raw) => {
      const b = findBundle(board.activeFormatBundleId);
      if (!b) return;
      let v = raw;
      if (cfg.min !== undefined && v < cfg.min) v = cfg.min;
      applyBundleField(b, key, v);
      const display = _fmtNum(v);
      if (el.value !== display) el.value = display;
    },
  });
}

function _installColorField() {
  const text   = document.getElementById("fmtColor");
  const picker = document.getElementById("fmtColorPicker");

  if (text) {
    text.addEventListener("input", () => {
      const hex = _normalizeHex(text.value);
      if (hex && picker) picker.value = hex;
    });
    text.addEventListener("change", () => {
      const b = findBundle(board.activeFormatBundleId);
      if (!b) return;
      applyBundleField(b, "color", text.value.trim() || null);
    });
  }
  if (picker) {
    picker.addEventListener("input", () => {
      if (text) text.value = picker.value;
    });
    picker.addEventListener("change", () => {
      const b = findBundle(board.activeFormatBundleId);
      if (!b) return;
      if (text) text.value = picker.value;
      applyBundleField(b, "color", picker.value);
    });
  }
}

function _fmtNum(v) {
  if (v === null || v === undefined) return "";
  const n = Number(v);
  if (!isFinite(n)) return "";
  return String(Math.round(n * 100) / 100);
}

/* ==========================================================================
   Bundle list rendering
   ========================================================================== */

function _renderBundleList() {
  const list = document.getElementById("fmtList");
  if (!list) return;
  list.innerHTML = "";

  if (board.formatBundles.length === 0) {
    const e = document.createElement("div");
    e.className = "empty";
    e.textContent = "no format bundles yet — create one above";
    list.appendChild(e);
    return;
  }

  for (const b of board.formatBundles) {
    const kindClass = b.mode === "character" ? "fmt-row-char" : "fmt-row-para";

    const row = document.createElement("div");
    row.className = "fmt-row " + kindClass +
      (b.id === board.activeFormatBundleId ? " selected" : "");

    const badge = document.createElement("span");
    badge.className = "fmt-badge fmt-badge-" + b.mode;
    badge.textContent = b.mode === "character" ? "CHAR" : "PARA";
    row.appendChild(badge);

    const name = document.createElement("span");
    name.className = "fmt-name";
    name.textContent = b.name;
    row.appendChild(name);

    const count = document.createElement("span");
    count.className = "fmt-badge";
    const members = membersOf(b).length;
    count.textContent = members + "×";
    count.title = members + " member(s)";
    row.appendChild(count);

    _installBundleDragSource(row, b);

    row.addEventListener("click", () => {
      board.activeFormatBundleId = b.id;
      _renderBundleList();
      _syncEditor();
    });

    list.appendChild(row);
  }
}

/* ==========================================================================
   Editor sync
   ========================================================================== */

function _syncEditor() {
  if (!_editorBuilt) return;
  const editor = document.getElementById("fmtEditor");
  if (!editor) return;

  const b = findBundle(board.activeFormatBundleId);
  if (!b) { editor.hidden = true; return; }
  editor.hidden = false;

  const setText = (id, v) => {
    const el = document.getElementById(id);
    if (el && document.activeElement !== el) {
      el.value = v == null ? "" : String(v);
    }
  };

  setText("fmtName", b.name);
  setText("fmtFontFamily", b.format.fontFamily ?? "");
  setText("fmtFontSize", _fmtNum(b.format.fontSize ?? ""));
  setText("fmtColor", b.format.color ?? "");

  const picker = document.getElementById("fmtColorPicker");
  if (picker) {
    const hex = _normalizeHex(b.format.color || "");
    picker.value = hex || "#000000";
  }

  _updateFieldSetStates();

  const emptyHint = document.getElementById("fmtEmptyHint");
  if (emptyHint) {
    const hasAny = Object.keys(b.format).some(k => {
      const v = b.format[k];
      return v !== null && v !== undefined && v !== "";
    });
    emptyHint.hidden = hasAny;
  }
}

function _updateFieldSetStates() {
  const b = findBundle(board.activeFormatBundleId);
  if (!b) return;
  const isSet = (key) => {
    if (!(key in b.format)) return false;
    const v = b.format[key];
    return v !== null && v !== undefined && v !== "";
  };
  for (const el of document.querySelectorAll(".fmt-field[data-key]")) {
    const key = el.dataset.key;
    if (isSet(key)) el.classList.add("is-set");
    else            el.classList.remove("is-set");
  }
}

/* ==========================================================================
   Public refresh — called from tbox_state._applyLoadedState
   ========================================================================== */

export function refreshBundleUI() {
  _renderBundleList();
  _syncEditor();
}

/* ==========================================================================
   Canvas drop integration — called from tbox_dispatch.js
   ========================================================================== */

export function handleBundleDragOverCanvas(ev) {
  const raw = ev.dataTransfer.types.includes("application/x-glyphforge-bundle");
  if (!raw) return false;

  ev.preventDefault();
  ev.dataTransfer.dropEffect = "copy";

  const rect = ev.target.getBoundingClientRect();
  const sx = ev.clientX - rect.left;
  const sy = ev.clientY - rect.top;

  const payload = _readPayload(ev.dataTransfer);
  if (!payload) return false;

  board.dragDropTarget = _resolveDropTarget(sx, sy, payload.mode);
  import("./tbox_dispatch.js").then(m => m.draw()).catch(() => {});
  return true;
}

export function handleBundleDropOnCanvas(ev) {
  const payload = _readPayload(ev.dataTransfer);
  board.dragDropTarget = null;

  if (!payload) return false;
  const b = findBundle(payload.id);
  if (!b) return false;

  const rect = ev.target.getBoundingClientRect();
  const sx = ev.clientX - rect.left;
  const sy = ev.clientY - rect.top;

  if (b.mode === "paragraph") {
    const itemIdx = _itemAtScreen(sx, sy);
    if (itemIdx < 0) return false;
    assignParagraphBundle(board.items[itemIdx], b.id);
    flashStatus("Applied " + b.name + " \u2192 "
      + (board.items[itemIdx].layerName || "item"), "ok");
    return true;
  }

  const hit = hitTestWordBox(sx, sy);
  if (!hit) return false;
  const item = board.items[hit.itemIdx];
  const ok = applyCharacterBundleToWord(item, hit.wordIdx, b.id);
  if (ok) {
    flashStatus("Applied " + b.name + " \u2192 word " + (hit.wordIdx + 1), "ok");
    syncItemList();
  }
  return ok;
}

function _readPayload(dt) {
  try {
    const raw = dt.getData("application/x-glyphforge-bundle");
    if (!raw) return null;
    return JSON.parse(raw);
  } catch (e) { return null; }
}

function _resolveDropTarget(sx, sy, mode) {
  if (mode === "paragraph") {
    const itemIdx = _itemAtScreen(sx, sy);
    if (itemIdx >= 0) return { kind: "item", itemIdx };
    return null;
  }
  const hit = hitTestWordBox(sx, sy);
  if (hit) return { kind: "word", itemIdx: hit.itemIdx, wordIdx: hit.wordIdx };
  return null;
}

function _itemAtScreen(sx, sy) {
  const core = window.__tboxCoreForFormats;
  if (!core) return -1;
  return core.itemHitTest(sx, sy);
}

/* ==========================================================================
   Boot
   ========================================================================== */

export async function installFormatPanelAndFonts() {
  await installFormatPanel();
  loadFonts().catch(() => {});
}

export function setCoreForFormats(core) {
  window.__tboxCoreForFormats = core;
}
"""