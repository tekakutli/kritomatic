"""
tgen_render.py — font loading + text rendering pipeline.

Font loading:
    ensureFontLoaded(fontId) fetches the font file from `/font_data`
    (base64 over JSON), creates a FontFace, and registers it under the
    family name `pgfont_<fontId>`.  Loaded IDs are cached in a Set.

Rendering:
    renderTextToCanvas(text, cfg) is synchronous (assumes font is
    loaded). It:

      1. Splits text by "\n"
      2. Measures each line: width, actualAscent, actualDescent
      3. Computes per-line tops/baselines (line height + gap)
      4. Computes extents for stroke and shadow
      5. Adds padding → final canvas dimensions
      6. Draws: background (at bgOpacity) → shadow → stroke → fill
      7. Applies overall opacity via destination-in fill

Opacity semantics
=================

  · bgOpacity (0–100, default 100)
      Applied via ctx.globalAlpha on the background fillRect.  Text
      drawn afterwards is unaffected — text remains fully opaque over
      the semi-transparent background.  Ignored when bgColor is
      "transparent" / empty.

  · overallOpacity (0–100, default 100)
      Applied AFTER everything is drawn, using
      `globalCompositeOperation = "destination-in"` with a full-canvas
      fill at alpha `overall`.  This multiplies every destination
      pixel's alpha by `overall` — the whole image (text + bg + shadow
      + stroke) moves as one unit.  This is different from setting
      globalAlpha on each draw op: per-op globalAlpha composites each
      element separately (text-over-bg), so the two would blend into
      each other.  destination-in preserves the "image as a unit"
      semantics that match how Photoshop-style layer opacity works.

Both fields default to 100 via `??`, so old saved states (which lack
them) behave identically to before.

getRenderResult() caches the result and returns null when no font
is selected/loaded or text is empty.
"""

TGEN_RENDER_JS = r"""
import { state } from "./tgen_core.js";

/* ==========================================================================
   FONT LOADING
   ========================================================================== */

const _loadedFonts = new Set();
const _fontPromises = new Map();

export function isFontLoaded(fontId) {
  return _loadedFonts.has(fontId);
}

export function fontFamilyName(fontId) {
  return `pgfont_${fontId}`;
}

export async function ensureFontLoaded(fontId) {
  if (!fontId) return;
  if (_loadedFonts.has(fontId)) return;
  if (_fontPromises.has(fontId)) return _fontPromises.get(fontId);

  const p = (async () => {
    const resp = await fetch("/font_data", {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify({ id: fontId }),
    });
    const data = await resp.json();
    if (!data.success) {
      throw new Error(data.message || "font load failed");
    }
    const bytes = Uint8Array.from(atob(data.data), c => c.charCodeAt(0));
    const blob  = new Blob([bytes], { type: data.mimeType || "font/ttf" });
    const url   = URL.createObjectURL(blob);
    const face  = new FontFace(fontFamilyName(fontId), `url(${url})`);
    await face.load();
    document.fonts.add(face);
    URL.revokeObjectURL(url);
    _loadedFonts.add(fontId);
  })();

  _fontPromises.set(fontId, p);
  try {
    await p;
  } finally {
    _fontPromises.delete(fontId);
  }
}

/* ==========================================================================
   MEASUREMENT
   ========================================================================== */

function _measureLine(ctx, text, fallbackFontSize) {
  const m = ctx.measureText(text);
  let ascent  = m.actualBoundingBoxAscent;
  let descent = m.actualBoundingBoxDescent;

  if (!isFinite(ascent)  || ascent  === 0) {
    ascent = m.fontBoundingBoxAscent  || fallbackFontSize * 0.8;
  }
  if (!isFinite(descent) || descent === 0) {
    descent = m.fontBoundingBoxDescent || fallbackFontSize * 0.2;
  }
  return { width: m.width || 0, ascent, descent, height: ascent + descent };
}

/* ==========================================================================
   RENDER
   ========================================================================== */

export function renderTextToCanvas(text, cfg) {
  const fontFamily = fontFamilyName(cfg.fontId);

  const measureCtx = document.createElement("canvas").getContext("2d");
  measureCtx.font = `${cfg.fontSize}px "${fontFamily}"`;

  const lines = text.split("\n");
  const lineMetrics = lines.map(l => _measureLine(measureCtx, l, cfg.fontSize));

  const lineGap = cfg.fontSize * (cfg.lineSpacing - 1);

  const lineBaselines = [];
  let currentY = 0;
  for (let i = 0; i < lineMetrics.length; i++) {
    lineBaselines.push(currentY + lineMetrics[i].ascent);
    currentY += lineMetrics[i].height + lineGap;
  }
  const totalHeight = lineMetrics.length > 0 ? (currentY - lineGap) : 0;
  const maxWidth    = Math.max(0, ...lineMetrics.map(m => m.width));

  const strokeW  = cfg.strokeWidth > 0 && cfg.strokeColor ? cfg.strokeWidth : 0;
  const shadowOn = cfg.shadowEnabled;
  const offsetX  = shadowOn ? cfg.shadowOffsetX : 0;
  const offsetY  = shadowOn ? cfg.shadowOffsetY : 0;

  const leftExtent   = Math.min(0, strokeW > 0 ? -strokeW : 0,
                                    shadowOn && offsetX < 0 ? offsetX : 0);
  const rightExtent  = Math.max(0, strokeW > 0 ?  strokeW : 0,
                                    shadowOn && offsetX > 0 ? offsetX : 0);
  const topExtent    = Math.min(0, strokeW > 0 ? -strokeW : 0,
                                    shadowOn && offsetY < 0 ? offsetY : 0);
  const bottomExtent = Math.max(0, strokeW > 0 ?  strokeW : 0,
                                    shadowOn && offsetY > 0 ? offsetY : 0);

  const contentW = maxWidth + (rightExtent - leftExtent);
  const contentH = totalHeight + (bottomExtent - topExtent);
  const padding  = Math.max(0, cfg.padding || 0);
  const finalW   = Math.max(1, Math.round(contentW + padding * 2));
  const finalH   = Math.max(1, Math.round(contentH + padding * 2));

  const textOriginX = padding - leftExtent;
  const textOriginY = padding - topExtent;

  const canvas = document.createElement("canvas");
  canvas.width  = finalW;
  canvas.height = finalH;
  const ctx = canvas.getContext("2d");

  // ---- background fill (with bgOpacity) ----
  const bgOpacity = Math.max(0, Math.min(100, cfg.bgOpacity ?? 100)) / 100;
  if (cfg.bgColor && cfg.bgColor !== "transparent" && bgOpacity > 0) {
    ctx.save();
    ctx.globalAlpha = bgOpacity;
    ctx.fillStyle = cfg.bgColor;
    ctx.fillRect(0, 0, finalW, finalH);
    ctx.restore();
  }

  ctx.font = `${cfg.fontSize}px "${fontFamily}"`;
  ctx.textBaseline = "alphabetic";
  ctx.textAlign    = "left";
  if (cfg.letterSpacing !== 0 && "letterSpacing" in ctx) {
    ctx.letterSpacing = `${cfg.letterSpacing}px`;
  }

  const lineX = lineMetrics.map(m => {
    switch (cfg.textAlign) {
      case "center": return textOriginX + (maxWidth - m.width) / 2;
      case "right":  return textOriginX + (maxWidth - m.width);
      default:       return textOriginX;
    }
  });

  if (shadowOn) {
    ctx.save();
    ctx.fillStyle   = cfg.shadowColor;
    ctx.strokeStyle = cfg.shadowColor;
    if (strokeW > 0) { ctx.lineWidth = strokeW; ctx.lineJoin = "round"; }
    for (let i = 0; i < lines.length; i++) {
      const x = lineX[i] + offsetX;
      const y = textOriginY + lineBaselines[i] + offsetY;
      if (strokeW > 0) ctx.strokeText(lines[i], x, y);
      ctx.fillText(lines[i], x, y);
    }
    ctx.restore();
  }

  if (strokeW > 0) {
    ctx.save();
    ctx.strokeStyle = cfg.strokeColor;
    ctx.lineWidth   = strokeW;
    ctx.lineJoin    = "round";
    for (let i = 0; i < lines.length; i++) {
      ctx.strokeText(lines[i], lineX[i], textOriginY + lineBaselines[i]);
    }
    ctx.restore();
  }

  ctx.fillStyle = cfg.textColor;
  for (let i = 0; i < lines.length; i++) {
    ctx.fillText(lines[i], lineX[i], textOriginY + lineBaselines[i]);
  }

  // ---- overall opacity (destination-in multiplies every pixel's alpha) ----
  const overallOpacity = Math.max(0, Math.min(100, cfg.overallOpacity ?? 100)) / 100;
  if (overallOpacity < 1) {
    ctx.save();
    ctx.globalCompositeOperation = "destination-in";
    ctx.fillStyle = `rgba(0,0,0,${overallOpacity})`;
    ctx.fillRect(0, 0, finalW, finalH);
    ctx.restore();
  }

  return {
    canvas,
    width:  finalW,
    height: finalH,
    textBlock: { width: maxWidth, height: totalHeight },
  };
}

/* ==========================================================================
   CACHED PREVIEW
   ========================================================================== */

let _previewCache = null;

export function invalidateRender() {
  _previewCache = null;
}

export function getRenderResult() {
  if (!state.cfg.fontId) return null;
  if (!isFontLoaded(state.cfg.fontId)) return null;
  if (!state.text || !state.text.trim()) return null;
  if (_previewCache) return _previewCache;
  _previewCache = renderTextToCanvas(state.text, state.cfg);
  return _previewCache;
}
"""