"""
pgen_kra.py — read canvas dimensions from a .kra (Krita) file.

A .kra is a zip archive with `maindoc.xml` at its root.  The parser:

  1. Reads the whole file into an ArrayBuffer.
  2. Finds EOCD (signature PK\x05\x06) scanning backward from the end.
  3. Walks Central Directory entries (signature PK\x01\x02) looking
     for maindoc.xml — prefers root-level, falls back to nested.
  4. Reads the matching Local File Header (signature PK\x03\x04) to
     find where the compressed data begins.
  5. Decompresses: method 0 = stored (uncompressed), method 8 = deflate
     (raw, RFC 1951) via DecompressionStream('deflate-raw').
  6. Parses the XML for width / height / x-res.

No external library — pure browser APIs.  Falls back with a clear
error if DecompressionStream is unavailable (very old browsers).

Used by pgen_panel.js's dimension-probe dropzone, which also accepts
plain images.  Nothing from the .kra is stored, cached, or persisted —
the archive is decoded transiently and discarded.

The `.krz` variant is a compressed .kra (Krita's "compressed" format);
same zip structure inside, same parser works.
"""

KRA_JS = r"""
export async function readKraDimensions(file) {
  const buf = await file.arrayBuffer();
  const dv = new DataView(buf);
  const bytes = new Uint8Array(buf);
  const decoder = new TextDecoder("utf-8");

  // --- Find EOCD (End of Central Directory) ---
  // 22 bytes minimum, optionally followed by a comment up to 65535 bytes.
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

  // --- Walk Central Directory, find maindoc.xml ---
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
      break;  // root-level is the best possible match
    }
    if (!maindocEntry && fname.endsWith("/maindoc.xml")) {
      maindocEntry = { compMethod, compSize, localHeader };
    }

    pos += 46 + fnameLen + extraLen + commentLen;
  }
  if (!maindocEntry) throw new Error("no maindoc.xml in archive");

  // --- Read Local File Header to locate data ---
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

  // --- Decompress ---
  let xmlBytes;
  if (maindocEntry.compMethod === 0) {
    // Stored (uncompressed)
    xmlBytes = compData;
  } else if (maindocEntry.compMethod === 8) {
    // Deflate (raw DEFLATE, RFC 1951) — this is what ZIP method 8 uses
    if (typeof DecompressionStream === "undefined") {
      throw new Error(
        "browser lacks DecompressionStream — .kra reading unavailable"
      );
    }
    const ds = new DecompressionStream("deflate-raw");
    const stream = new Blob([compData]).stream().pipeThrough(ds);
    xmlBytes = new Uint8Array(await new Response(stream).arrayBuffer());
  } else {
    throw new Error("unsupported zip compression method " +
                    maindocEntry.compMethod);
  }

  // --- Parse maindoc.xml ---
  const xmlText = decoder.decode(xmlBytes);
  const dims = _parseMaindocDims(xmlText);
  if (!dims) throw new Error("no width/height found in maindoc.xml");
  return dims;  // { width, height, dpi }
}

function _parseMaindocDims(xmlText) {
  function extract(tag) {
    const wm = tag.match(/\bwidth\s*=\s*"(\d+)"/i);
    const hm = tag.match(/\bheight\s*=\s*"(\d+)"/i);
    if (!wm || !hm) return null;
    const rm = tag.match(/\bx-res\s*=\s*"(\d+)"/i);
    return {
      width:  parseInt(wm[1], 10),
      height: parseInt(hm[1], 10),
      dpi:    rm ? parseInt(rm[1], 10) : null,
    };
  }
  // IMAGE element first (canonical Krita format: <IMAGE width=... height=... />)
  const imageTag = xmlText.match(/<IMAGE\b[^>]*>/i);
  if (imageTag) {
    const r = extract(imageTag[0]);
    if (r) return r;
  }
  // Fallback: any element with width and height on the same tag
  const tagRe = /<[A-Za-z_][^>]*>/g;
  let m;
  while ((m = tagRe.exec(xmlText)) !== null) {
    const r = extract(m[0]);
    if (r) return r;
  }
  return null;
}
"""