"""
wm_kra.py — read canvas dimensions from a .kra (Krita) file.

Copy of pattern_gen's pgen_kra.readKraDimensions, adapted to accept an
ArrayBuffer (so we don't have to read the file twice).  The parsing
logic is unchanged; only the entry point signature differs.
"""

WM_KRA_JS = r"""
export async function readKraDimensionsFromBuffer(buf) {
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
    throw new Error("unsupported zip compression method " +
                    maindocEntry.compMethod);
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
    const rm = tag.match(/\bx-res\s*=\s*"(\d+)"/i);
    return {
      width:  parseInt(wm[1], 10),
      height: parseInt(hm[1], 10),
      dpi:    rm ? parseInt(rm[1], 10) : null,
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