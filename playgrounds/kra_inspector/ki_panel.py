"""Panel logic for the kra_inspector playground.

Handles the scan / save / load / new buttons and renders each .kra
file as a card in the grid.  Each card contains a <canvas> that draws
the file's preview thumbnail (contain-fitted inside a fixed-size
canvas so all cards are the same size), plus a header showing the
file's name and dimensions.

Rendering is lazy: a placeholder is painted immediately, and the
actual thumbnail (image decode + canvas draw) is deferred until the
card scrolls near the viewport.  This keeps a 200-file grid responsive
without changing what any card looks like once it's on screen.

The last scanned directory is remembered in localStorage so the input
field is pre-filled on next visit — even if the user never clicked
Save (which persists server-side state to disk).  Order of precedence
on boot:

    1. server state (from /state — populated by Save or autoload)
    2. localStorage (last scanned directory)
    3. (empty)

Server state wins when present: it represents a deliberate Save.
"""

KI_PANEL_JS = r"""
import {
  scanDirectory, fetchState, saveState, loadState, newState,
} from "./ki_client.js";
import { flashStatus } from "./pgkit/panel_core.js";

/* ==========================================================================
   STATE
   ========================================================================== */

let _directory = "";
let _kraFiles  = [];

/* Fixed preview canvas resolution.  Every canvas uses the same size, so
   every cell has the same height regardless of the thumbnail's aspect
   ratio.  The thumbnail (or the placeholder) is drawn contain-fitted
   inside this box. */
const PREVIEW_W = 240;
const PREVIEW_H = 180;

/* localStorage key for the directory input.  Separate from the
   server-side save file — this one is per-browser and survives
   restarts without any user action. */
const LAST_DIR_KEY = "kra_inspector.lastDirectory";

/* ==========================================================================
   LAST-DIRECTORY (localStorage)
   ========================================================================== */

function _loadLastDir() {
  try { return localStorage.getItem(LAST_DIR_KEY) || ""; }
  catch (_) { return ""; }
}

function _saveLastDir(path) {
  try { localStorage.setItem(LAST_DIR_KEY, path); }
  catch (_) {}
}

/* ==========================================================================
   HELPERS
   ========================================================================== */

function _fmtSize(w, h) {
  return `${w}\u00d7${h}`;
}

function _truncate(name, max) {
  if (!name) return "?";
  return name.length > max ? name.slice(0, max - 1) + "\u2026" : name;
}

/* ==========================================================================
   LAZY THUMBNAIL LOADING
   ========================================================================== */

/* Decode a kra's base64 thumbnail on demand and memoize it on the kra
   object.  Returns the Image or null. */
async function _loadThumbnail(kra) {
  if (kra._thumbnailImg) return kra._thumbnailImg;
  if (!kra.thumbnail_b64) return null;
  const img = new Image();
  await new Promise((resolve) => {
    img.onload  = () => resolve();
    img.onerror = () => resolve();
    img.src = "data:image/png;base64," + kra.thumbnail_b64;
  });
  kra._thumbnailImg = (img.naturalWidth > 0) ? img : null;
  return kra._thumbnailImg;
}

/* ==========================================================================
   LAZY OBSERVER — one shared observer for the whole grid
   ========================================================================== */

let _observer = null;

function _getObserver() {
  if (_observer) return _observer;
  _observer = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      const canvas = entry.target;
      const kra = canvas._kra;
      if (!kra) continue;
      _observer.unobserve(canvas);
      _drawFinal(canvas, kra);
    }
  }, { rootMargin: "300px" });
  return _observer;
}

function _dropObserver() {
  if (_observer) {
    _observer.disconnect();
    _observer = null;
  }
}

/* ==========================================================================
   CANVAS PREVIEW
   ========================================================================== */

/* Immediate placeholder — paints instantly, no image work. */
function _drawPlaceholder(canvas, kra) {
  canvas.width  = PREVIEW_W;
  canvas.height = PREVIEW_H;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#050810";
  ctx.fillRect(0, 0, PREVIEW_W, PREVIEW_H);
  ctx.fillStyle = "#3d4756";
  ctx.font = "600 11px 'JetBrains Mono', monospace";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  let label;
  if (kra.thumbnail_b64) label = "loading\u2026";
  else if (kra.error)    label = "error";
  else                   label = "no preview";
  ctx.fillText(label, PREVIEW_W / 2, PREVIEW_H / 2);
}

/* Deferred — called when the card scrolls near the viewport. */
async function _drawFinal(canvas, kra) {
  if (kra.thumbnail_b64 && !kra._thumbnailImg) {
    await _loadThumbnail(kra);
  }
  _drawPreview(canvas, kra);
}

/* Final draw — image (contain-fitted) or fallback text. */
function _drawPreview(canvas, kra) {
  canvas.width  = PREVIEW_W;
  canvas.height = PREVIEW_H;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#050810";
  ctx.fillRect(0, 0, PREVIEW_W, PREVIEW_H);

  if (kra._thumbnailImg) {
    const img = kra._thumbnailImg;
    const scale = Math.min(
      PREVIEW_W / img.naturalWidth,
      PREVIEW_H / img.naturalHeight,
    );
    const w = img.naturalWidth  * scale;
    const h = img.naturalHeight * scale;
    ctx.drawImage(img, (PREVIEW_W - w) / 2, (PREVIEW_H - h) / 2, w, h);
    return;
  }

  ctx.fillStyle = "#3d4756";
  ctx.font = "600 11px 'JetBrains Mono', monospace";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(kra.error ? "error" : "no preview",
               PREVIEW_W / 2, PREVIEW_H / 2);
}

/* ==========================================================================
   RENDER
   ========================================================================== */

function render() {
  const grid = document.getElementById("kiGrid");
  if (!grid) return;

  /* Drop any pending observers from the previous grid — the canvases
     they referenced are about to go away. */
  _dropObserver();
  grid.innerHTML = "";

  if (!_kraFiles || _kraFiles.length === 0) {
    const empty = document.createElement("div");
    empty.className = "ki-empty";
    if (_directory) {
      empty.textContent = "no .kra files found in " + _directory;
    } else {
      empty.innerHTML =
        "enter a directory and press <b>Scan directory</b>" +
        '<span class="ki-empty-hint">' +
        "reads every .kra / .krz file recursively" +
        "</span>";
    }
    grid.appendChild(empty);
    return;
  }

  const observer = _getObserver();

  for (const kra of _kraFiles) {
    const cell = document.createElement("div");
    cell.className = "ki-cell";
    if (kra.error) cell.classList.add("error");
    cell.title = kra.path || "";

    const header = document.createElement("div");
    header.className = "ki-header";

    const nameEl = document.createElement("span");
    nameEl.className = "ki-name";
    nameEl.textContent = _truncate(kra.name, 30);
    nameEl.title = kra.path || kra.name || "";
    header.appendChild(nameEl);

    const metaEl = document.createElement("span");
    metaEl.className = "ki-meta";
    if (kra.error) {
      metaEl.textContent = "ERROR";
    } else if (kra.width > 0 && kra.height > 0) {
      metaEl.textContent = _fmtSize(kra.width, kra.height);
    } else {
      metaEl.textContent = "?";
    }
    header.appendChild(metaEl);
    cell.appendChild(header);

    const wrap = document.createElement("div");
    wrap.className = "ki-canvas-wrap";
    const canvas = document.createElement("canvas");
    canvas._kra = kra;
    wrap.appendChild(canvas);
    cell.appendChild(wrap);

    grid.appendChild(cell);

    _drawPlaceholder(canvas, kra);
    observer.observe(canvas);
  }
}

function _updateSummary() {
  const el = document.getElementById("kiSummary");
  if (!el) return;
  if (!_kraFiles || _kraFiles.length === 0) {
    el.textContent = "";
    return;
  }
  const nFiles       = _kraFiles.length;
  /* Count from the server payload, not from decoded images — with
     lazy loading most images aren't decoded yet. */
  const nWithPreview = _kraFiles.filter(f => !!f.thumbnail_b64).length;
  const nErrors      = _kraFiles.filter(f => f.error).length;
  let text = `${nFiles} file(s), ${nWithPreview} with preview`;
  if (nErrors) text += `, ${nErrors} error(s)`;
  el.textContent = text;
}

/* ==========================================================================
   ACTIONS
   ========================================================================== */

async function _doScan() {
  const input = document.getElementById("kiDir");
  const btn   = document.getElementById("kiScanBtn");
  if (!input) return;
  const dir = input.value.trim();
  if (!dir) {
    flashStatus("Enter a directory first", "warn");
    return;
  }
  /* Remember the directory immediately — even a failed scan should
     leave the input pre-filled on next visit. */
  _saveLastDir(dir);
  if (btn) btn.disabled = true;
  flashStatus("Scanning " + dir + "\u2026", "");
  try {
    const resp = await scanDirectory(dir);
    if (!resp || !resp.success) {
      flashStatus("Scan failed: " + ((resp && resp.message) || "?"), "bad");
      return;
    }
    _directory = dir;
    _kraFiles = resp.kra_files || [];
    render();
    _updateSummary();
    const sum = resp.summary || {};
    const parts = [`${sum.files || 0} file(s)`];
    if (sum.errors) parts.push(`${sum.errors} error(s)`);
    flashStatus("Scanned: " + parts.join(", "), "ok");
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function _doSave() {
  flashStatus("Saving\u2026", "");
  const resp = await saveState();
  if (resp && resp.success) flashStatus(resp.message || "Saved", "ok");
  else flashStatus("Save failed: " + ((resp && resp.message) || "?"), "bad");
}

async function _doLoad() {
  flashStatus("Loading\u2026", "");
  const resp = await loadState();
  if (!resp || !resp.success) {
    flashStatus("Load failed: " + ((resp && resp.message) || "?"), "bad");
    return;
  }
  _directory = (resp.state && resp.state.directory) || "";
  _kraFiles  = resp.kra_files || [];

  /* A loaded directory should become the "last" one too — otherwise a
     reload after Load would pre-fill with a stale value from an
     earlier Scan.  If Load returned an empty dir, leave the input
     alone (keep whatever was already there, likely the localStorage
     prefill). */
  if (_directory) {
    const input = document.getElementById("kiDir");
    if (input) input.value = _directory;
    _saveLastDir(_directory);
  }

  render();
  _updateSummary();
  flashStatus(resp.message || "Loaded", "ok");
}

async function _doNew() {
  if (!confirm("Clear all state?\n\nThe save file on disk is untouched.")) return;
  flashStatus("Clearing\u2026", "");
  const resp = await newState();
  if (resp && resp.success) {
    _directory = "";
    _kraFiles  = [];
    const input = document.getElementById("kiDir");
    if (input) input.value = "";
    /* localStorage is intentionally NOT cleared — "New" clears the
       playground's working state, not the user's memory of which
       directory they've been working in.  Next boot will still
       pre-fill. */
    render();
    _updateSummary();
    flashStatus("Cleared", "ok");
  } else {
    flashStatus("Clear failed: " + ((resp && resp.message) || "?"), "bad");
  }
}

/* ==========================================================================
   BOOT
   ========================================================================== */

export async function installPanel() {
  const scanBtn = document.getElementById("kiScanBtn");
  const saveBtn = document.getElementById("kiSaveBtn");
  const loadBtn = document.getElementById("kiLoadBtn");
  const newBtn  = document.getElementById("kiNewBtn");

  if (scanBtn) scanBtn.addEventListener("click", _doScan);
  if (saveBtn) saveBtn.addEventListener("click", _doSave);
  if (loadBtn) loadBtn.addEventListener("click", _doLoad);
  if (newBtn)  newBtn.addEventListener("click", _doNew);

  /* Pre-fill from localStorage BEFORE fetchState.  This guarantees
     the input has a useful value even if fetchState fails, and it's
     the first thing the user sees after a browser restart. */
  const input = document.getElementById("kiDir");
  if (input && !input.value) input.value = _loadLastDir();

  /* Fetch initial server state (autoload may have populated it).
     If the server has a directory, it wins — that represents an
     explicit Save.  Otherwise the localStorage prefill stands. */
  try {
    const resp = await fetchState();
    if (resp && resp.success && resp.state) {
      const serverDir = resp.state.directory || "";
      _directory = serverDir;
      _kraFiles  = resp.state.kra_files || [];
      if (input && serverDir) input.value = serverDir;
      render();
      _updateSummary();
      return;
    }
  } catch (e) {
    console.error("[boot] fetchState:", e);
  }
  render();
}
"""