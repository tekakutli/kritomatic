"""
wm_core.py — canvas, view, session state, watermark geometry helpers.

SESSION-ONLY FIELDS
===================
`state.sourceImg` and `state.sourceImgDataUrl` are session-only — they
carry decoded pixels for a source *image* (never for a `.kra`).  They
are never included in the sync payload sent to the server; on reload
they come back `null` / `""`.  The user re-drops an image to see the
preview backdrop after a reload — that is by design.

`state.showSourceImage` is the "Show source" toggle.  Also session-only,
but it's meaningful only when `state.sourceImg` is present.

For `.kra` sources, `sourceDataUrl` holds the base64 archive (persisted
— needed to regenerate).  For image sources, `sourceDataUrl` is `""`.

`state.dragPosition` is the transient top-left of the dragged chrome
during a watermark drag.  Non-null only while the user is mid-drag.
The renderer uses it in preference to the anchor+margins-derived
position; on release wm_view converts dragPosition → (anchor, marginX,
marginY) via `positionToAnchorMargins` and clears dragPosition.

ROTATION
========
`cfg.rotation` is restricted to four values — 0, 90, 180, 270.  The
panel exposes this as a `<select>`; the geometry helpers below always
reduce to one of these four (`rotMod`).  Sending an arbitrary angle is
tolerated (it snaps to the nearest cardinal) but not the intended
path — this is a defensive fixup, not a feature.

SIZE
====
`cfg.sizeReference` selects which DIMENSION of the ORIGINAL
(pre-rotation) watermark image is used as the size target base.  Using
the pre-rotation dims is deliberate — with the reference taken from
post-rotation dims, a 90° rotation swaps width↔height and the effective
scale factor would jump, changing the visible size.  Using pre-rotation
dims keeps the visible size constant across the four rotations (only
the orientation changes).

POSITIONING
===========
`cfg.anchor` selects one of nine corners/edges.  `cfg.marginX` /
`cfg.marginY` are pixel distances from that anchor's edges toward the
watermark:

    anchor = "top_left"     → x = mx,                y = my
    anchor = "top_right"    → x = W - wmW - mx,      y = my
    anchor = "bottom_right" → x = W - wmW - mx,      y = H - wmH - my
    anchor = "center"       → margins ignored (auto-center)

`computePosition(W, H, wmW, wmH, anchor, mx, my)` returns [x, y]
(top-left, canvas coords).  `positionToAnchorMargins(W, H, wmW, wmH,
x, y)` is its inverse: given a box, find the closest anchor (via a
3×3 zone test on the box's center) and derive (anchor, mx, my).  Both
helpers are called from wm_view on drag release.

`computeWatermarkRect(cfg, canvasW, canvasH, imgW, imgH)` returns
`{ x, y, w, h, scale, rotMod, rw, rh }` — `x, y` are top-left, `w, h`
are the scaled + rotated dims.  The server reproduces this same
computation on its side (wm_kra_native) so preview and generated `.kra`
agree.
"""

WM_CORE_JS = r"""
export const canvas = document.getElementById("c");
export const ctx    = canvas.getContext("2d");
export let   dpr    = window.devicePixelRatio || 1;

export const view = { zoom: 1, panX: 0, panY: 0 };

export function s2w(sx, sy) { return [(sx - view.panX) / view.zoom,
                                      (sy - view.panY) / view.zoom]; }
export function w2s(wx, wy) { return [wx * view.zoom + view.panX,
                                      wy * view.zoom + view.panY]; }

export const state = {
  // ---- Source (persisted for .kra; image preview is session-only) ----
  sourceKind:       "",       // "kra" | "image" | ""
  sourceName:       "",
  sourceDataUrl:    "",       // base64 for .kra; "" for images
  sourceWidth:      0,
  sourceHeight:     0,

  // ---- Source image preview — session-only ----
  sourceImg:        null,     // Image object (decoded), session-only
  sourceImgDataUrl: "",       // data URL, session-only
  showSourceImage:  true,     // toggle, session-only

  // ---- Watermark ----
  watermarkName:    "",
  watermarkDataUrl: "",
  watermarkW:       0,
  watermarkH:       0,
  watermarkImg:     null,     // Image object, decoded from dataUrl

  // ---- Cfg (persisted) ----
  cfg: {
    rotation:        0,       // 0 | 90 | 180 | 270
    flipH:           false,
    flipV:           false,
    sizeMode:        "relative",
    sizeReference:   "width",
    sizeValue:       0.15,
    anchor:          "bottom_right",
    marginX:         40,
    marginY:         40,
    opacity:         100,
    sourceEmbedMode: "kra_group",
    outputPath:      "/tmp/watermarked.kra",
  },

  // Transient — non-null only during a watermark drag.
  dragPosition: null,
};

let _drawRef = null;
export function _setDraw(fn) { _drawRef = fn; }
export function requestDraw() { if (_drawRef) _drawRef(); }

export function resize() {
  dpr = window.devicePixelRatio || 1;
  const cw = window.innerWidth;
  const ch = window.innerHeight;

  canvas.width  = Math.round(cw * dpr);
  canvas.height = Math.round(ch * dpr);
  canvas.style.width  = cw + "px";
  canvas.style.height = ch + "px";
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  requestDraw();
}
window.addEventListener("resize", resize);

/* ==========================================================================
   ROTATION NORMALIZATION
   ==========================================================================
   Only 0/90/180/270 are meaningful.  Anything else snaps to the nearest
   cardinal.  This mirrors the server-side normalize_rotation in
   wm_kra_native.py. */

function _normalizeRotation(r) {
  const n = Number(r);
  if (!isFinite(n)) return 0;
  const mod = ((n % 360) + 360) % 360;
  return (Math.round(mod / 90) * 90) % 360;
}

/* ==========================================================================
   POSITION — anchor + margins (and its inverse)
   ========================================================================== */

export function computePosition(W, H, wmW, wmH, anchor, mx, my) {
  mx = Number(mx) || 0;
  my = Number(my) || 0;
  switch (anchor) {
    case "top_left":      return [mx, my];
    case "top_center":    return [(W - wmW) / 2, my];
    case "top_right":     return [W - wmW - mx, my];
    case "left_center":   return [mx, (H - wmH) / 2];
    case "center":        return [(W - wmW) / 2, (H - wmH) / 2];
    case "right_center":  return [W - wmW - mx, (H - wmH) / 2];
    case "bottom_left":   return [mx, H - wmH - my];
    case "bottom_center": return [(W - wmW) / 2, H - wmH - my];
    case "bottom_right":  return [W - wmW - mx, H - wmH - my];
    default:              return [W - wmW - mx, H - wmH - my];
  }
}

export function positionToAnchorMargins(W, H, wmW, wmH, x, y) {
  const cx = x + wmW / 2;
  const cy = y + wmH / 2;
  const tx = cx / W;
  const ty = cy / H;

  const horiz = tx < 1 / 3 ? "left" : tx > 2 / 3 ? "right" : "center_h";
  const vert  = ty < 1 / 3 ? "top"  : ty > 2 / 3 ? "bottom" : "center_v";

  let anchor;
  if (vert === "top") {
    anchor = horiz === "left"   ? "top_left"
           : horiz === "right"  ? "top_right"
           :                       "top_center";
  } else if (vert === "center_v") {
    anchor = horiz === "left"   ? "left_center"
           : horiz === "right"  ? "right_center"
           :                       "center";
  } else {
    anchor = horiz === "left"   ? "bottom_left"
           : horiz === "right"  ? "bottom_right"
           :                       "bottom_center";
  }

  let mx = 0, my = 0;
  switch (anchor) {
    case "top_left":      mx = x;                my = y;                break;
    case "top_center":                            my = y;                break;
    case "top_right":     mx = W - wmW - x;      my = y;                break;
    case "left_center":   mx = x;                                       break;
    case "center":                                                      break;
    case "right_center":  mx = W - wmW - x;                             break;
    case "bottom_left":   mx = x;                my = H - wmH - y;      break;
    case "bottom_center":                         my = H - wmH - y;      break;
    case "bottom_right":  mx = W - wmW - x;      my = H - wmH - y;      break;
  }
  return { anchor, mx: Math.round(mx), my: Math.round(my) };
}

/* ==========================================================================
   WATERMARK GEOMETRY
   ========================================================================== */

export function computeWatermarkRect(cfg, canvasW, canvasH, imgW, imgH) {
  if (!imgW || !imgH) return null;

  const rotMod = _normalizeRotation(cfg.rotation);

  // Size reference uses ORIGINAL (pre-rotation) dims so rotation does
  // not change the visual size.  A 90° rotation swaps which dimension
  // is width vs height in the output, but the effective scale factor
  // stays the same.
  let imgRef, canvasRef;
  if (cfg.sizeReference === "width") {
    imgRef = imgW; canvasRef = canvasW;
  } else if (cfg.sizeReference === "height") {
    imgRef = imgH; canvasRef = canvasH;
  } else if (cfg.sizeReference === "longest") {
    imgRef = Math.max(imgW, imgH); canvasRef = Math.max(canvasW, canvasH);
  } else {
    imgRef = Math.min(imgW, imgH); canvasRef = Math.min(canvasW, canvasH);
  }
  if (imgRef <= 0 || canvasRef <= 0) return null;

  const target = (cfg.sizeMode === "absolute")
    ? Number(cfg.sizeValue)
    : canvasRef * Number(cfg.sizeValue);
  const scale = target / imgRef;
  if (!isFinite(scale) || scale <= 0) return null;

  // Post-rotation dims (swapped for 90/270).
  let rw, rh;
  if (rotMod === 90 || rotMod === 270) {
    rw = imgH; rh = imgW;
  } else {
    rw = imgW; rh = imgH;
  }
  const wmW = Math.max(1, Math.round(rw * scale));
  const wmH = Math.max(1, Math.round(rh * scale));

  const [x, y] = computePosition(
    canvasW, canvasH, wmW, wmH,
    cfg.anchor, cfg.marginX, cfg.marginY,
  );

  return { x, y, w: wmW, h: wmH, scale, rotMod, rw, rh };
}

/* ==========================================================================
   IMAGE LOADING
   ========================================================================== */

export function loadImageFromDataUrl(dataUrl) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload  = () => resolve(img);
    img.onerror = () => reject(new Error("image decode failed"));
    img.src = dataUrl;
  });
}

export function fileToDataUrl(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload  = () => resolve(String(r.result || ""));
    r.onerror = () => reject(new Error("file read failed"));
    r.readAsDataURL(file);
  });
}

export function arrayBufferToBase64(buf) {
  const bytes = new Uint8Array(buf);
  const chunk = 8192;
  let binary = "";
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return btoa(binary);
}
"""