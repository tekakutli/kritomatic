"""Mutable state, canvas handles, view transforms, draw hook,
and the alpha-boundary computation.

Delegates universal canvas/view/fit/transform/schedule boilerplate
to `makeStateBase` (same factory inpaint uses):

  · `overlay: false`  — single canvas; rmbg has no rotation, so the
                        two-canvas split's main payoff does not apply.
                        The image-layer background cache in
                        `pg_view.js` provides the equivalent drag-time
                        optimization.
  · `rotation: false` — no rotation field; `imageToScreen` /
                        `screenToImage` remain plain (no rotation
                        transform).  `screenToImageUnrotated` is still
                        exported for compatibility with the pattern
                        inpaint uses, but is a plain projection here.

Inpaint-style scheduler wiring is a straight lift from the base:
`_scheduleDraw()` / `_scheduleDrawView()` coalesce multiple events
inside one `requestAnimationFrame`; `resize()` reallocates the
canvas buffer AND clears `_layerSigs.image`, so a resize-driven
repaint cannot short-circuit into a blank canvas — this replaces
the old rmbg-specific `_forceDrawNonce` hack.

rmbg extends the base's board with:

  board.imageEl / imageWidth / imageHeight / imageDataUrl
      The DISPLAYED, boundary-cropped image.  Set by our
      `applyCanvasImage` override.

  board.fullImageEl / fullImageWidth / fullImageHeight / fullImageDataUrl
      The ORIGINAL image as pulled from Krita.  This is what
      `pg_sync.js` pushes as `canvas_b64`; the boundary math and the
      paste-composite path in `pg_autosync.js` both use these.

  board.boundary { x, y, w, h }
      Where the displayed crop sits inside the full image.

  board.context / contextEnabled / mouse / lastSync / syncing / syncError
      Playground-specific.

`applyCanvasImage` is fully overridden (same approach inpaint takes
for its mask-cache invalidation) — the base sets `imageEl` to the
source, but rmbg needs the boundary-cropped version.  Our override
also recomputes the boundary on every load and resets the context
rect when the boundary dims change."""

STATE_JS = r"""
import { makeStateBase } from "./pgruntime/js/state_base.js";

const _base = makeStateBase(document.getElementById("c"), {
  overlay: false,
  rotation: false,
});

export const {
  canvas, ctx,
  view, board,
  resetView, clampPan, zoomAt,
  fittedImageRect, imageToScreen, screenToImage, screenToImageUnrotated,
  _setDraw, _scheduleDraw,
  _setDrawView, _scheduleDrawView,
  _layerSigs,
  resize,
} = _base;

/* ============================================================
   rmbg-specific board fields
   ============================================================ */

Object.assign(board, {
  fullImageEl:      null,
  fullImageWidth:   0,
  fullImageHeight:  0,
  fullImageDataUrl: null,

  boundary: { x: 0, y: 0, w: 0, h: 0 },

  mouse: { x: 0, y: 0, inside: false },

  lastSync:  null,
  syncing:   false,
  syncError: null,

  contextEnabled: false,
  context: {
    x: 0, y: 0, w: 0, h: 0,
    activeHandle: null,
  },
});

/* ============================================================
   Alpha boundary helpers
   ============================================================ */

function _computeAlphaBBox(img) {
  const W = img.naturalWidth || img.width;
  const H = img.naturalHeight || img.height;
  if (!W || !H) return null;

  let data;
  try {
    const c = document.createElement("canvas");
    c.width = W;
    c.height = H;
    const cx = c.getContext("2d", { willReadFrequently: true });
    cx.drawImage(img, 0, 0);
    data = cx.getImageData(0, 0, W, H).data;
  } catch (e) {
    return null;
  }

  let minX = W, minY = H, maxX = -1, maxY = -1;
  for (let y = 0; y < H; y++) {
    const rowBase = y * W * 4;
    for (let x = 0; x < W; x++) {
      if (data[rowBase + x * 4 + 3] > 0) {
        if (x < minX) minX = x;
        if (y < minY) minY = y;
        if (x > maxX) maxX = x;
        if (y > maxY) maxY = y;
      }
    }
  }
  if (maxX < minX || maxY < minY) return null;
  return { x: minX, y: minY, w: maxX - minX + 1, h: maxY - minY + 1 };
}

function _cropToBoundary(img, boundary) {
  const c = document.createElement("canvas");
  c.width  = boundary.w;
  c.height = boundary.h;
  const cx = c.getContext("2d");
  cx.drawImage(
    img,
    boundary.x, boundary.y, boundary.w, boundary.h,
    0,          0,          boundary.w, boundary.h,
  );
  return c;
}

/* ============================================================
   applyCanvasImage — overrides the base
   ============================================================
   Base sets `imageEl` to the raw source; rmbg needs the
   boundary-cropped version as the display image, and keeps the
   full version on `fullImage*` for `/sync` and paste compositing.
   ============================================================ */

export function applyCanvasImage(hash, dataUrl, _width, _height) {
  const oldBW = board.boundary.w;
  const oldBH = board.boundary.h;

  const img = new Image();
  img.onload = () => {
    const fullW = img.naturalWidth;
    const fullH = img.naturalHeight;

    const bbox = _computeAlphaBBox(img);
    const boundary = bbox || { x: 0, y: 0, w: fullW, h: fullH };

    const cropped = _cropToBoundary(img, boundary);
    const croppedUrl = cropped.toDataURL("image/png");

    const croppedImg = new Image();
    croppedImg.onload = () => {
      board.fullImageEl      = img;
      board.fullImageWidth   = fullW;
      board.fullImageHeight  = fullH;
      board.fullImageDataUrl = dataUrl;

      board.boundary = boundary;

      board.imageEl      = croppedImg;
      board.imageWidth   = boundary.w;
      board.imageHeight  = boundary.h;
      board.imageDataUrl = croppedUrl;
      board.imageHash    = hash;

      if (oldBW !== boundary.w || oldBH !== boundary.h) {
        board.context = {
          x: 0, y: 0, w: 0, h: 0, activeHandle: null,
        };
      }

      _scheduleDraw();
    };
    croppedImg.onerror = () => _scheduleDraw();
    croppedImg.src = croppedUrl;
  };
  img.onerror = () => _scheduleDraw();
  img.src = dataUrl;
  _scheduleDraw();
}
"""