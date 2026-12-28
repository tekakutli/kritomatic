"""
wm_core.py — canvas, view, session state, watermark geometry helpers.

SESSION-ONLY FIELDS
===================
`state.sourceImg` and `state.sourceImgDataUrl` are session-only — they
carry decoded pixels for a source *image* (never for a `.kra`).  They
are never included in the sync payload sent to the server.

`state.showSourceImage` is the "Show source" toggle.  Also session-only.

`state.dragPosition` is the transient top-left of the dragged chrome
during a watermark drag.  Non-null only while the user is mid-drag.

ROTATION
========
`cfg.rotation` is restricted to four values — 0, 90, 180, 270.

SIZE
====
`cfg.sizeReference` selects which DIMENSION of the ORIGINAL
(pre-rotation) watermark image is used as the size target base.

POSITIONING — ANCHOR IS MANUAL
==============================
`cfg.anchor` selects one of nine corners/edges — and it is set ONLY by
the user via the dropdown.  No auto-assignment:

    · On drag release, `positionToAnchorMargins` no longer picks an
      anchor from the zone/snap tests.  It snaps the *position* based
      on `cfg.snapToCenter` / `cfg.snapToBoundaries`, then computes
      `marginX`/`marginY` relative to the CURRENT `cfg.anchor`.
      The anchor itself is not modified.

    · On field edit, the value is applied literally.  There is no
      `_unsnapAxis` — anchor is never promoted from center-type to
      corner-type behind the user's back.

    · The only thing that changes `cfg.anchor` is the anchor dropdown
      itself (its change handler writes the value directly).

Consequence: if the anchor's component for an axis is center-type
(`center_h` / `center_v`), dragging or editing that axis has no visual
effect on the axis — the anchor ignores the margin.  That is the
expected behavior of center anchors.  To make field edits effective on
both axes, pick a corner anchor from the dropdown.

`cfg.marginX` / `cfg.marginY` hold the watermark's distance from the
anchor's edges.  Their unit is chosen by `cfg.marginMode`:

    "absolute" — pixels.
    "percent"  — fraction (0..1) of AVAILABLE TRAVEL along the axis.
                 Travel = (W - wmW) for horizontal, (H - wmH) for
                 vertical.  0 = flush at anchor edge; 0.5 = centered;
                 1 = flush at opposite edge.  Always fully contained.

`_interpretMargin(val, axisLen, mode, wmSize)` converts a stored
margin value to pixels per the mode.

`computePosition(W, H, wmW, wmH, anchor, mx, my, marginMode)` returns
[x, y] after interpretation — the anchor's center-type branches ignore
the corresponding margin, the corner-type branches use both.

`positionToAnchorMargins(W, H, wmW, wmH, x, y, anchor, snapCenter,
snapBoundaries, marginMode)` is its inverse-ish — called on drag
release only.  Snaps the position based on the snap toggles, then
returns `{mx, my}` computed relative to the given anchor.  Does not
return an anchor — the caller keeps its current `cfg.anchor`.

SNAP TO CENTER
==============
`cfg.snapToCenter` (default true) gates two things:

    · Visual guide lines at x = W/2 and y = H/2 (drawn in wm_view).
    · The middle-third position snap in `positionToAnchorMargins`.
      With snap true, dropping the watermark with its center in the
      middle third of an axis puts the axis at exact center (as far as
      the anchor allows — a center-type anchor ignores the margin, a
      corner-type anchor uses it).  With snap false, the drop position
      is preserved as-is.

SNAP TO BOUNDARIES
==================
`cfg.snapToBoundaries` (default true) gates a separate snap:

    · In `positionToAnchorMargins`, if any edge (x, x+wmW, y, y+wmH)
      is within T = max(40, axis * 0.03) of the corresponding canvas
      boundary, the position snaps so that edge lands exactly on the
      boundary.  The margins are then computed relative to the current
      `cfg.anchor` — the anchor is NOT changed.

    · Priority: boundary snap > center snap > no snap.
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
  sourceImg:        null,
  sourceImgDataUrl: "",
  showSourceImage:  true,

  // ---- Watermark ----
  watermarkName:    "",
  watermarkDataUrl: "",
  watermarkW:       0,
  watermarkH:       0,
  watermarkImg:     null,

  // ---- Cfg (persisted) ----
  cfg: {
    rotation:        0,
    flipH:           false,
    flipV:           false,
    sizeMode:        "relative",
    sizeReference:   "width",
    sizeValue:       0.15,
    anchor:          "bottom_right",
    marginX:         40,
    marginY:         40,
    marginMode:      "absolute",
    snapToCenter:    true,
    snapToBoundaries:true,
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
   ========================================================================== */

function _normalizeRotation(r) {
  const n = Number(r);
  if (!isFinite(n)) return 0;
  const mod = ((n % 360) + 360) % 360;
  return (Math.round(mod / 90) * 90) % 360;
}

/* ==========================================================================
   MARGIN INTERPRETATION
   ==========================================================================
   "absolute": the margin is used as-is (canvas pixels).
   "percent":  the margin is a fraction (0..1) of AVAILABLE TRAVEL along
               the axis.  Travel = axisLen - wmSize.  0 = flush at
               anchor edge, 0.5 = centered, 1 = flush at opposite edge.
               Industry-standard semantics (CSS background-position,
               object-position, Figma constraints).  Fully contained. */

function _interpretMargin(val, axisLen, mode, wmSize) {
  const n = Number(val);
  if (!isFinite(n)) return 0;
  if (mode === "percent") {
    const travel = Math.max(0, axisLen - wmSize);
    return n * travel;
  }
  return n;
}

/* ==========================================================================
   POSITION — anchor + margins (and its inverse)
   ========================================================================== */

export function computePosition(W, H, wmW, wmH, anchor, mx, my, marginMode) {
  mx = _interpretMargin(mx, W, marginMode, wmW);
  my = _interpretMargin(my, H, marginMode, wmH);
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

export function positionToAnchorMargins(W, H, wmW, wmH, x, y, anchor,
                                        snapCenter, snapBoundaries, marginMode) {
  const cx = x + wmW / 2;
  const cy = y + wmH / 2;

  const T_X = Math.max(40, W * 0.03);
  const T_Y = Math.max(40, H * 0.03);

  // ---- Snap position (does not change the anchor) ----
  // Priority: boundary snap > center snap > no snap.
  //
  // The anchor is manual — it comes from the dropdown and is never
  // re-derived here.  The snap toggles only affect where the
  // watermark lands; the anchor stays as the user picked it.  See
  // the module docstring, POSITIONING — ANCHOR IS MANUAL.
  let finalX = x;
  let finalY = y;

  if (snapBoundaries && x < T_X) {
    finalX = 0;
  } else if (snapBoundaries && (x + wmW) > W - T_X) {
    finalX = W - wmW;
  } else if (snapCenter && cx >= W / 3 && cx <= W * 2 / 3) {
    finalX = (W - wmW) / 2;
  }

  if (snapBoundaries && y < T_Y) {
    finalY = 0;
  } else if (snapBoundaries && (y + wmH) > H - T_Y) {
    finalY = H - wmH;
  } else if (snapCenter && cy >= H / 3 && cy <= H * 2 / 3) {
    finalY = (H - wmH) / 2;
  }

  // ---- Compute margins relative to the (manual) anchor ----
  //
  // For center-type anchors (top_center / left_center / center /
  // right_center / bottom_center), the corresponding margin is
  // ignored by computePosition — but we still store the coordinate
  // implied by (finalX, finalY) relative to the anchor's edge.  That
  // way, if the user later switches the anchor to a corner-type, the
  // position stays where the drag left it (no surprise jump).
  let mx_abs = 0, my_abs = 0;
  switch (anchor) {
    case "top_left":      mx_abs = finalX;                my_abs = finalY;                break;
    case "top_center":    mx_abs = finalX;                my_abs = finalY;                break;
    case "top_right":     mx_abs = W - wmW - finalX;      my_abs = finalY;                break;
    case "left_center":   mx_abs = finalX;                my_abs = finalY;                break;
    case "center":        mx_abs = finalX;                my_abs = finalY;                break;
    case "right_center":  mx_abs = W - wmW - finalX;      my_abs = finalY;                break;
    case "bottom_left":   mx_abs = finalX;                my_abs = H - wmH - finalY;      break;
    case "bottom_center": mx_abs = finalX;                my_abs = H - wmH - finalY;      break;
    case "bottom_right":  mx_abs = W - wmW - finalX;      my_abs = H - wmH - finalY;      break;
    default:              mx_abs = W - wmW - finalX;      my_abs = H - wmH - finalY;      break;
  }

  // ---- Convert to the requested unit ----
  let mx_out = mx_abs;
  let my_out = my_abs;
  if (marginMode === "percent") {
    const travelX = Math.max(0, W - wmW);
    const travelY = Math.max(0, H - wmH);
    mx_out = travelX > 0 ? mx_abs / travelX : 0;
    my_out = travelY > 0 ? my_abs / travelY : 0;
  }

  return {
    mx: Math.round(mx_out * 10000) / 10000,
    my: Math.round(my_out * 10000) / 10000,
  };
}

/* ==========================================================================
   WATERMARK GEOMETRY
   ========================================================================== */

export function computeWatermarkRect(cfg, canvasW, canvasH, imgW, imgH) {
  if (!imgW || !imgH) return null;

  const rotMod = _normalizeRotation(cfg.rotation);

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
    cfg.marginMode,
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