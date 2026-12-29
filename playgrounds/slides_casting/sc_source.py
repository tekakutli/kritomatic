"""
sc_source.py — client-side source dropzone handling.

Adapted from watermark's wm_panel.js (dropzone event handling) and
wm_kra.js (zip dimension reading).  Accepts a .kra / .krz or an image
file, extracts the canvas "area" (width × height), and dispatches a
`sc-source-changed` event so sc_canvas.js can redraw.

`sourceState.dataUrl` holds the raw base64 payload (image data URL for
images, raw base64 for .kra).  Used by the Generate .kra flow to send
the source to the server for embedding.

The source state is CLIENT-SIDE ONLY — no server sync.  It's purely
for the canvas preview in the right-side area.  The slides grid in
the sidebar is independent (it scans a whole directory via
/scan_directory).
"""

SC_SOURCE_JS = r"""
import { flashStatus } from "./pgkit/panel_core.js";

/* ==========================================================================
   SOURCE STATE
   ========================================================================== */

export const sourceState = {
  kind:       "",      // "kra" | "image" | ""
  name:       "",
  width:      0,
  height:     0,
  img:        null,    // HTMLImageElement — image sources only
  dataUrl:    "",      // base64 payload — for generate; image: full data URL; .kra: raw base64
  showSource: true,
};

/* ==========================================================================
   DRAG-OVER HIGHLIGHT
   ========================================================================== */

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
    ? ev.target.closest(".scDropZone") : null;
  _setHighlight(zone);
}

function _onDragLeave(ev) {
  if (!ev.relatedTarget) _setHighlight(null);
}

async function _onDrop(ev) {
  const dt = ev.dataTransfer;
  if (!dt) return;
  const zone = ev.target && ev.target.closest
    ? ev.target.closest(".scDropZone") : null;
  _setHighlight(null);
  if (!zone) return;
  ev.preventDefault();
  ev.stopPropagation();
  const file = dt.files && dt.files[0];
  if (!file) return;
  await _handleSourceFile(file);
}

/* ==========================================================================
   FILE HANDLING
   ========================================================================== */

async function _handleSourceFile(file) {
  const name = file.name || "?";
  const isKra = /\.(kra|krz)$/i.test(name);
  try {
    if (isKra) {
      const buf = await file.arrayBuffer();
      const dims = await _readKraDimensionsFromBuffer(buf);
      sourceState.kind    = "kra";
      sourceState.name    = name;
      sourceState.width   = dims.width;
      sourceState.height  = dims.height;
      sourceState.img     = null;
      sourceState.dataUrl = _arrayBufferToBase64(buf);
      _updateUI();
      _dispatchChange();
      flashStatus(
        `Loaded ${name}  (${dims.width}\u00d7${dims.height})`, "ok");
    } else {
      const dataUrl = await _fileToDataUrl(file);
      const img = await _loadImageFromDataUrl(dataUrl);
      sourceState.kind    = "image";
      sourceState.name    = name;
      sourceState.width   = img.naturalWidth;
      sourceState.height  = img.naturalHeight;
      sourceState.img     = img;
      sourceState.dataUrl = dataUrl;
      _updateUI();
      _dispatchChange();
      flashStatus(
        `Loaded image ${name}  (${img.naturalWidth}\u00d7${img.naturalHeight})`,
        "ok");
    }
  } catch (err) {
    console.error("[sc_source] load failed:", err);
    flashStatus(`Source load failed: ${err.message}`, "bad");
  }
}

function _clearSource() {
  sourceState.kind    = "";
  sourceState.name    = "";
  sourceState.width   = 0;
  sourceState.height  = 0;
  sourceState.img     = null;
  sourceState.dataUrl = "";
  _updateUI();
  _dispatchChange();
}

function _dispatchChange() {
  window.dispatchEvent(new CustomEvent("sc-source-changed"));
}

/* ==========================================================================
   UI SYNC
   ========================================================================== */

function _updateUI() {
  const zone  = document.getElementById("scSourceDrop");
  const info  = document.getElementById("scSourceInfo");
  const clear = document.getElementById("scSourceClear");
  const show  = document.getElementById("scShowSource");
  const has   = sourceState.width > 0 && sourceState.height > 0;

  if (zone)  zone.classList.toggle("has-result", has);
  if (clear) clear.disabled = !has;
  if (info) {
    if (has) {
      const tag = sourceState.kind === "kra" ? ".kra" : "image";
      info.textContent =
        `${sourceState.width} \u00d7 ${sourceState.height}  \u00b7  `
        + `${sourceState.name}  \u00b7  ${tag}`;
    } else {
      info.textContent = "drop .kra or image";
    }
  }
  if (show) {
    show.disabled = sourceState.kind !== "image";
    show.checked  = !!sourceState.showSource;
  }
}

/* ==========================================================================
   INSTALL
   ========================================================================== */

export function installSource() {
  document.addEventListener("dragover",  _onDragOver,  false);
  document.addEventListener("drop",      _onDrop,      false);
  document.addEventListener("dragleave", _onDragLeave, false);

  const clearBtn = document.getElementById("scSourceClear");
  if (clearBtn) {
    clearBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      _clearSource();
    });
  }

  const showToggle = document.getElementById("scShowSource");
  if (showToggle) {
    showToggle.addEventListener("change", () => {
      sourceState.showSource = showToggle.checked;
      _dispatchChange();
    });
  }

  _updateUI();
}

/* ==========================================================================
   FILE HELPERS
   ========================================================================== */

function _fileToDataUrl(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload  = () => resolve(String(r.result || ""));
    r.onerror = () => reject(new Error("file read failed"));
    r.readAsDataURL(file);
  });
}

function _arrayBufferToBase64(buf) {
  const bytes = new Uint8Array(buf);
  const chunk = 8192;
  let binary = "";
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}

function _loadImageFromDataUrl(dataUrl) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload  = () => resolve(img);
    img.onerror = () => reject(new Error("image decode failed"));
    img.src = dataUrl;
  });
}

/* ==========================================================================
   .KRA DIMENSIONS READER (from watermark's wm_kra.js)
   ========================================================================== */

async function _readKraDimensionsFromBuffer(buf) {
  const dv = new DataView(buf);
  const bytes = new Uint8Array(buf);
  const decoder = new TextDecoder("utf-8");

  if (bytes.length < 22) throw new Error("file too small to be a zip");
  let eocdOffset = -1;
  const minEocd = Math.max(0, bytes.length - 22 - 65535);
  for (let i = bytes.length - 22; i >= minEocd; i--) {
    if (bytes[i] === 0x50 && bytes[i+1] === 0x4b &&
        bytes[i+2] === 0x05 && bytes[i+3] === 0x06) {
      eocdOffset = i;
      break;
    }
  }
  if (eocdOffset < 0) throw new Error("not a zip archive (no EOCD)");

  const cdSize   = dv.getUint32(eocdOffset + 12, true);
  const cdOffset = dv.getUint32(eocdOffset + 16, true);
  if (cdOffset + cdSize > bytes.length) {
    throw new Error("invalid central directory offset/size");
  }

  let maindocEntry = null;
  let pos = cdOffset;
  const cdEnd = cdOffset + cdSize;
  while (pos + 46 <= cdEnd) {
    if (dv.getUint32(pos, true) !== 0x02014b50) {
      throw new Error("bad central directory signature");
    }
    const compMethod  = dv.getUint16(pos + 10, true);
    const compSize    = dv.getUint32(pos + 20, true);
    const fnameLen    = dv.getUint16(pos + 28, true);
    const extraLen    = dv.getUint16(pos + 30, true);
    const commentLen  = dv.getUint16(pos + 32, true);
    const localHeader = dv.getUint32(pos + 42, true);
    const fname = decoder.decode(bytes.subarray(pos + 46, pos + 46 + fnameLen));

    if (fname === "maindoc.xml") {
      maindocEntry = { compMethod, compSize, localHeader };
      break;
    }
    if (!maindocEntry && fname.endsWith("/maindoc.xml")) {
      maindocEntry = { compMethod, compSize, localHeader };
    }
    pos += 46 + fnameLen + extraLen + commentLen;
  }
  if (!maindocEntry) throw new Error("no maindoc.xml in archive");

  const lhOff = maindocEntry.localHeader;
  if (lhOff + 30 > bytes.length) throw new Error("truncated local header");
  if (dv.getUint32(lhOff, true) !== 0x04034b50) {
    throw new Error("bad local header signature");
  }
  const lhFnameLen = dv.getUint16(lhOff + 26, true);
  const lhExtraLen = dv.getUint16(lhOff + 28, true);
  const dataStart  = lhOff + 30 + lhFnameLen + lhExtraLen;
  const dataEnd    = dataStart + maindocEntry.compSize;
  if (dataEnd > bytes.length) throw new Error("truncated maindoc data");
  const compData = bytes.subarray(dataStart, dataEnd);

  let xmlBytes;
  if (maindocEntry.compMethod === 0) {
    xmlBytes = compData;
  } else if (maindocEntry.compMethod === 8) {
    if (typeof DecompressionStream === "undefined") {
      throw new Error(
        "browser lacks DecompressionStream — .kra reading unavailable"
      );
    }
    const ds = new DecompressionStream("deflate-raw");
    const stream = new Blob([compData]).stream().pipeThrough(ds);
    xmlBytes = new Uint8Array(await new Response(stream).arrayBuffer());
  } else {
    throw new Error("unsupported zip compression method "
                    + maindocEntry.compMethod);
  }

  const xmlText = decoder.decode(xmlBytes);
  const dims = _parseMaindocDims(xmlText);
  if (!dims) throw new Error("no width/height found in maindoc.xml");
  return dims;
}

function _parseMaindocDims(xmlText) {
  function extract(tag) {
    const wm = tag.match(/\bwidth\s*=\s*"(\d+)"/i);
    const hm = tag.match(/\bheight\s*=\s*"(\d+)"/i);
    if (!wm || !hm) return null;
    return {
      width:  parseInt(wm[1], 10),
      height: parseInt(hm[1], 10),
    };
  }
  const imageTag = xmlText.match(/<IMAGE\b[^>]*>/i);
  if (imageTag) {
    const r = extract(imageTag[0]);
    if (r) return r;
  }
  const tagRe = /<[A-Za-z_][^>]*>/g;
  let m;
  while ((m = tagRe.exec(xmlText)) !== null) {
    const r = extract(m[0]);
    if (r) return r;
  }
  return null;
}
"""