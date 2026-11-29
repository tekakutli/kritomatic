"""Outpaint state: area (plain rect + image), viewer (pixel-space
rect), view, and the generated-image stack.

Why this file does NOT use `makeStateBase`
==========================================
Every other playground's `pg_state.js` models **one image slot**:
`applyCanvasImage()` sets `imageHash`/`imageEl`/`imageWidth`/`imageHeight`
in place, and that's the image the canvas renders.  `makeStateBase`
implements exactly that contract.

Outpaint has **two image slots** with a *derived* relationship:

    board.sourceImage*     the live `@thecanvas` snapshot from Krita;
                           always updated by `applyCanvasImage()`,
                           even while a generated item is being
                           previewed.

    board.areaImage*       the image the canvas is currently
                           rendering; equal to the source when
                           `previewIndex === -1`, or a stack entry
                           when the user has clicked a thumbnail.

`applyCanvasImage()` therefore does *not* touch the visible fields
when `previewIndex >= 0`.  `previewGenerated()` and `previewSource()`
are the only writers of the visible fields in that mode.  Forcing
this into `makeStateBase` would add a "two-slot mode" flag that no
other playground uses, which is worse than the duplication it saves.

What this file *does* use from pgruntime
========================================
`makeStateSync` — the debounced/success-only-commit/deduped state
sync.  The server must always see the *source* layout, never the
preview layout (see STATE SYNC TO SERVER); `_buildSyncPayload()`
already reads `previewIndex`/`savedSourceView` and returns the right
payload for each mode, so the factory's dedupe-by-payload-string
does the rest.

Two schedulers (same contract as every other playground):
    `_scheduleDraw`  full redraw (`pg_dispatch.draw()` — canvas +
                     panel; there is no `_scheduleDrawView` here
                     because there is no overlay canvas)

SOURCE vs PREVIEW vs GENERATED STACK
====================================
See the pre-port docstring for the full rationale.  Condensed:

  · **Source** (`@thecanvas`) — pulled by `pg_autosync.js`; contain-fit
    inside the viewer, aspect follows the image.

  · **Generated stack** (`board.generatedStack`) — outpaint results
    received from the daemon's event bus.  Each entry is
    `{id, hash, b64, dataUrl, width, height, ts}`.  Never
    auto-displayed: the user clicks a thumbnail to call
    `previewGenerated(idx)`.

`board.previewIndex` is `-1` while showing the source, or `>= 0`
(the stack index) while previewing a generated result.

RENDER SCALE — NO FIT-TO-WINDOW
===============================
`view.zoom` is pixels-of-screen per pixel-of-area.  No auto-fit;
one-shot boot fit lives in `pg_panel.js::_fitAreaIfOverflow()`.

AREA CORNER DRAG
================
`beginAreaDrag` / `updateAreaDrag` / `endAreaDrag` implement corner
resize with the *opposite* corner anchored.  Mouse → area-pixel
conversion uses a frozen `s` captured at drag-start.

STATE SYNC TO SERVER
====================
**The server must always see the SOURCE-mode layout, never the
PREVIEW layout.**  Preview mode resizes the area to the previewed
image's exact dims and fills the viewer; if that reached `/state`,
`/params` would compute all-zero pads and the next generation would
outpaint with no padding (returning the input unchanged).

`_buildSyncPayload()` reads `previewIndex`/`savedSourceView`: when
`previewIndex >= 0`, it returns the *snapshot* payload; otherwise
the live fields.  `makeStateSync`'s dedupe-by-payload then
correctly skips a no-op POST when the source layout is unchanged
(which is exactly what happens on every preview enter/exit).

`scheduleSync()` debounces (250 ms); `syncNow()` bypasses the
debounce, called at drag-end so the first Run after a drag sees the
settled values.
"""

STATE_JS = r"""
import {
  VIEW_ZOOM_MIN, VIEW_ZOOM_MAX, VIEW_PAN_MARGIN, VIEWER_MIN_SIZE_PX,
  SYNC_DEBOUNCE_MS,
} from "./pg_tuning.js";
import { makeStateSync } from "./pgruntime/js/state_sync.js";

export const canvas = document.getElementById("c");
export const ctx    = canvas.getContext("2d");

let _dpr = window.devicePixelRatio || 1;

export const view = { zoom: 1, panX: 0, panY: 0 };

export function resetView() {
  view.zoom = 1;
  view.panX = 0;
  view.panY = 0;
}

export function clampPan() {
  if (!board.areaWidth || !board.areaHeight) return;
  const cw = window.innerWidth, ch = window.innerHeight;
  const m  = VIEW_PAN_MARGIN;
  const s = view.zoom;
  const w = board.areaWidth  * s;
  const h = board.areaHeight * s;
  const baseX = (cw - w) / 2;
  const baseY = (ch - h) / 2;
  view.panX = Math.max(m - baseX - w, Math.min(cw - m - baseX, view.panX));
  view.panY = Math.max(m - baseY - h, Math.min(ch - m - baseY, view.panY));
}

export function zoomAt(sx, sy, nz) {
  const r0 = fittedImageRect();
  if (!r0) return;
  const ix = (sx - r0.x0) / r0.s;
  const iy = (sy - r0.y0) / r0.s;
  view.zoom = Math.max(VIEW_ZOOM_MIN, Math.min(VIEW_ZOOM_MAX, nz));
  const r1 = fittedImageRect();
  view.panX += sx - (r1.x0 + ix * r1.s);
  view.panY += sy - (r1.y0 + iy * r1.s);
  clampPan();
}

export const board = {
  areaWidth:  1024,
  areaHeight: 1024,

  areaImageEl:      null,
  areaImageHash:    null,
  areaImageDataUrl: null,
  areaImageW:       0,
  areaImageH:       0,

  sourceImageEl:      null,
  sourceImageHash:    null,
  sourceImageDataUrl: null,
  sourceImageW:       0,
  sourceImageH:       0,

  generatedStack: [],
  previewIndex: -1,
  savedSourceView: null,

  viewer: {
    pxX: 50, pxY: 50, pxW: 900, pxH: 900,
  },

  viewerDragActive:  false,
  viewerDragHandle:  null,
  viewerDragStart:   null,
  viewerDragStartIx: 0,
  viewerDragStartIy: 0,

  areaDragActive: false,
  areaDragHandle: null,
  areaDragStart:  null,

  mouse: { x: 0, y: 0, inside: false },
};

export function viewerAspect() {
  const w = board.areaImageW;
  const h = board.areaImageH;
  if (w > 0 && h > 0) return w / h;
  return 1.0;
}

export function bufferIsGenerated() {
  return board.previewIndex >= 0
      && board.previewIndex < board.generatedStack.length;
}

export function getPreviewed() {
  if (!bufferIsGenerated()) return null;
  return board.generatedStack[board.previewIndex];
}

function _notifyStackChanged() {
  try {
    window.dispatchEvent(new CustomEvent("pg:stackChanged"));
  } catch (_) {}
}

export function pushGeneratedToStack(entry) {
  const id = entry.id || ("gen_" + (entry.ts || Date.now()));
  board.generatedStack.push({
    id:      id,
    hash:    entry.hash || id,
    b64:     entry.b64 || "",
    dataUrl: entry.dataUrl || ("data:image/png;base64," + (entry.b64 || "")),
    width:   Math.max(0, Number(entry.width)  || 0),
    height:  Math.max(0, Number(entry.height) || 0),
    ts:      Number(entry.ts) || Date.now(),
  });
  _notifyStackChanged();
  return board.generatedStack.length - 1;
}

export function previewGenerated(idx) {
  if (idx < 0 || idx >= board.generatedStack.length) return;
  if (board.previewIndex < 0) {
    board.savedSourceView = {
      areaWidth:  board.areaWidth,
      areaHeight: board.areaHeight,
      viewer:     { ...board.viewer },
    };
  }
  board.previewIndex = idx;
  _applyPreviewedImage();
  scheduleSync();
  _notifyStackChanged();
}

export function previewSource() {
  if (board.previewIndex < 0) return;
  board.previewIndex = -1;

  if (board.savedSourceView) {
    board.areaWidth  = board.savedSourceView.areaWidth;
    board.areaHeight = board.savedSourceView.areaHeight;
    board.viewer = { ...board.savedSourceView.viewer };
    board.savedSourceView = null;
  } else if (board.sourceImageW > 0 && board.sourceImageH > 0) {
    board.areaWidth  = Math.max(VIEWER_MIN_SIZE_PX, board.sourceImageW);
    board.areaHeight = Math.max(VIEWER_MIN_SIZE_PX, board.sourceImageH);
    resetViewerToFit();
  }

  _applySourceImage();
  clampPan();
  _scheduleDraw();
  scheduleSync();
  _notifyStackChanged();
}

export function deleteFromStack(idx) {
  if (idx < 0 || idx >= board.generatedStack.length) return;
  board.generatedStack.splice(idx, 1);

  if (board.generatedStack.length === 0) {
    if (board.previewIndex >= 0) {
      previewSource();
      return;
    }
    _notifyStackChanged();
    return;
  }

  if (board.previewIndex === idx) {
    const newIdx = Math.min(idx, board.generatedStack.length - 1);
    board.previewIndex = newIdx;
    _applyPreviewedImage();
    scheduleSync();
  } else if (board.previewIndex > idx) {
    board.previewIndex -= 1;
  }
  _notifyStackChanged();
}

function _applyPreviewedImage() {
  const entry = board.generatedStack[board.previewIndex];
  if (!entry) return;

  board.areaImageHash    = entry.id;
  board.areaImageDataUrl = entry.dataUrl;
  board.areaImageW       = entry.width;
  board.areaImageH       = entry.height;

  const img = new Image();
  img.onload = () => {
    board.areaImageEl = img;
    if (!board.areaImageW)  board.areaImageW  = img.naturalWidth;
    if (!board.areaImageH)  board.areaImageH  = img.naturalHeight;

    board.areaWidth  = Math.max(VIEWER_MIN_SIZE_PX, board.areaImageW);
    board.areaHeight = Math.max(VIEWER_MIN_SIZE_PX, board.areaImageH);
    board.viewer.pxX = 0;
    board.viewer.pxY = 0;
    board.viewer.pxW = board.areaWidth;
    board.viewer.pxH = board.areaHeight;

    clampPan();
    _scheduleDraw();
  };
  img.onerror = () => { board.areaImageEl = null; _scheduleDraw(); };
  img.src = entry.dataUrl;
  _scheduleDraw();
}

function _applySourceImage() {
  board.areaImageHash    = board.sourceImageHash;
  board.areaImageDataUrl = board.sourceImageDataUrl;
  board.areaImageW       = board.sourceImageW;
  board.areaImageH       = board.sourceImageH;
  board.areaImageEl      = board.sourceImageEl;
}

export function clampViewerPos() {
  const v = board.viewer;
  v.pxX = Math.max(0, Math.min(board.areaWidth  - v.pxW, v.pxX));
  v.pxY = Math.max(0, Math.min(board.areaHeight - v.pxH, v.pxY));
}

export function resetViewerToFit() {
  const v = board.viewer;
  const r = viewerAspect();
  const cw = board.areaWidth;
  const ch = board.areaHeight;
  if (!cw || !ch) return;

  const maxW = 0.9 * cw;
  const maxH = 0.9 * ch;
  let w = maxW;
  let h = w / r;
  if (h > maxH) {
    h = maxH;
    w = h * r;
  }
  v.pxW = Math.max(VIEWER_MIN_SIZE_PX, w);
  v.pxH = Math.max(VIEWER_MIN_SIZE_PX, h);
  v.pxX = Math.max(0, (cw - v.pxW) / 2);
  v.pxY = Math.max(0, (ch - v.pxH) / 2);
  _scheduleDraw();
  scheduleSync();
}

export function refitViewerAspect() {
  const v = board.viewer;
  const r = viewerAspect();
  const aw = board.areaWidth;
  const ah = board.areaHeight;

  const cx = v.pxX + v.pxW / 2;
  const cy = v.pxY + v.pxH / 2;

  let w = v.pxW;
  let h = w / r;
  if (h > v.pxH) {
    h = v.pxH;
    w = h * r;
  }
  if (w > aw) { w = aw; h = w / r; }
  if (h > ah) { h = ah; w = h * r; }
  w = Math.max(VIEWER_MIN_SIZE_PX, w);
  h = Math.max(VIEWER_MIN_SIZE_PX, h);

  v.pxW = w;
  v.pxH = h;
  v.pxX = Math.max(0, Math.min(aw - w, cx - w / 2));
  v.pxY = Math.max(0, Math.min(ah - h, cy - h / 2));
  _scheduleDraw();
  scheduleSync();
}

export function setAreaDims(w, h) {
  const v = board.viewer;
  const nw = Math.max(
    VIEWER_MIN_SIZE_PX,
    Math.floor(Number.isFinite(w) ? w : board.areaWidth),
    Math.ceil(v.pxW),
  );
  const nh = Math.max(
    VIEWER_MIN_SIZE_PX,
    Math.floor(Number.isFinite(h) ? h : board.areaHeight),
    Math.ceil(v.pxH),
  );
  board.areaWidth  = nw;
  board.areaHeight = nh;
  clampViewerPos();
  clampPan();
  _scheduleDraw();
  scheduleSync();
  return { w: nw, h: nh };
}

/* ============================================================
   State sync to server — via makeStateSync
   ============================================================
   The payload is mode-dependent (source layout vs source-snapshot
   during preview).  See the module docstring, STATE SYNC TO SERVER. */

function _buildSyncPayload() {
  if (board.previewIndex >= 0 && board.savedSourceView) {
    const sv = board.savedSourceView;
    const sw = board.sourceImageW || sv.viewer.pxW;
    const sh = board.sourceImageH || sv.viewer.pxH;
    const ratio = sh > 0 ? (sw / sh).toFixed(4) : "1.0000";
    return {
      area_dims: [sv.areaWidth, sv.areaHeight],
      viewer: {
        pxX:  sv.viewer.pxX,
        pxY:  sv.viewer.pxY,
        pxW:  sv.viewer.pxW,
        pxH:  sv.viewer.pxH,
        ratio: ratio,
      },
    };
  }
  return {
    area_dims: [board.areaWidth, board.areaHeight],
    viewer: {
      pxX: board.viewer.pxX,
      pxY: board.viewer.pxY,
      pxW: board.viewer.pxW,
      pxH: board.viewer.pxH,
      ratio: viewerAspect().toFixed(4),
    },
  };
}

const _stateSync = makeStateSync({
  buildPayload: _buildSyncPayload,
  url:          "/state",
  debounceMs:   SYNC_DEBOUNCE_MS,
});

export function scheduleSync() { _stateSync.schedule(); }
export function syncNow()      { _stateSync.now(); }

/* ============================================================
   Area corner drag
   ============================================================ */

export function beginAreaDrag(handle, sx, sy) {
  const r = fittedImageRect();
  if (!r) return false;
  board.areaDragActive = true;
  board.areaDragHandle = handle;
  board.areaDragStart = {
    w:   board.areaWidth,
    h:   board.areaHeight,
    pxX: board.viewer.pxX,
    pxY: board.viewer.pxY,
    sx, sy,
    s:   r.s,
  };
  return true;
}

export function updateAreaDrag(sx, sy) {
  if (!board.areaDragActive) return;
  const st = board.areaDragStart;
  if (!st || !st.s) return;

  const dax = (sx - st.sx) / st.s;
  const day = (sy - st.sy) / st.s;

  const MIN = VIEWER_MIN_SIZE_PX;
  const pxW = board.viewer.pxW;
  const pxH = board.viewer.pxH;

  let newW   = st.w;
  let newH   = st.h;
  let newPxX = st.pxX;
  let newPxY = st.pxY;

  const hnd = board.areaDragHandle;
  if (hnd === 'se') {
    newW = st.w + dax;
    newH = st.h + day;
  } else if (hnd === 'nw') {
    newW = st.w - dax;
    newH = st.h - day;
    newPxX = st.pxX - dax;
    newPxY = st.pxY - day;
  } else if (hnd === 'ne') {
    newW = st.w + dax;
    newH = st.h - day;
    newPxY = st.pxY - day;
  } else if (hnd === 'sw') {
    newW = st.w - dax;
    newH = st.h + day;
    newPxX = st.pxX - dax;
  } else {
    return;
  }

  newW = Math.max(MIN, pxW, newW);
  newH = Math.max(MIN, pxH, newH);

  newPxX = Math.max(0, Math.min(newW - pxW, newPxX));
  newPxY = Math.max(0, Math.min(newH - pxH, newPxY));

  board.areaWidth  = newW;
  board.areaHeight = newH;
  board.viewer.pxX = newPxX;
  board.viewer.pxY = newPxY;

  clampPan();
  _scheduleDraw();
}

export function endAreaDrag() {
  board.areaDragActive = false;
  board.areaDragHandle = null;
  board.areaDragStart  = null;
  scheduleSync();
}

export function applyCanvasImage(hash, dataUrl, width, height) {
  const prevSourceW = board.sourceImageW;
  const prevSourceH = board.sourceImageH;
  const prevSourceAspect = (prevSourceW > 0 && prevSourceH > 0)
    ? prevSourceW / prevSourceH
    : null;

  board.sourceImageHash    = hash;
  board.sourceImageDataUrl = dataUrl;
  board.sourceImageW       = Math.max(0, Number(width)  || 0);
  board.sourceImageH       = Math.max(0, Number(height) || 0);

  if (typeof console !== "undefined" && console.log) {
    console.log(
      "[state] applyCanvasImage (SOURCE): hash="
      + String(hash).slice(0, 12) + " "
      + board.sourceImageW + "x" + board.sourceImageH
      + (board.previewIndex >= 0 ? " (silent, previewing)" : "")
    );
  }

  const img = new Image();
  img.onload = () => {
    board.sourceImageEl = img;
    if (!board.sourceImageW) board.sourceImageW = img.naturalWidth;
    if (!board.sourceImageH) board.sourceImageH = img.naturalHeight;

    if (board.previewIndex >= 0) return;

    _applySourceImage();

    const newAspect = (board.sourceImageW > 0 && board.sourceImageH > 0)
      ? board.sourceImageW / board.sourceImageH
      : 1.0;

    if (prevSourceAspect === null
        || Math.abs(newAspect - prevSourceAspect) > 0.001) {
      refitViewerAspect();
    } else {
      _scheduleDraw();
    }
  };
  img.onerror = () => { board.sourceImageEl = null; _scheduleDraw(); };
  img.src = dataUrl;
  _scheduleDraw();
}

export function clearAreaImage() {
  board.areaImageEl      = null;
  board.areaImageHash    = null;
  board.areaImageDataUrl = null;
  board.areaImageW       = 0;
  board.areaImageH       = 0;
  board.sourceImageEl      = null;
  board.sourceImageHash    = null;
  board.sourceImageDataUrl = null;
  board.sourceImageW       = 0;
  board.sourceImageH       = 0;
  _scheduleDraw();
}

export function canvasPxToViewerNorm(cx, cy) {
  const v = board.viewer;
  if (!v.pxW || !v.pxH) return [0, 0];
  return [(cx - v.pxX) / v.pxW, (cy - v.pxY) / v.pxH];
}

export function viewerNormToCanvasPx(vnx, vny) {
  const v = board.viewer;
  return [v.pxX + vnx * v.pxW, v.pxY + vny * v.pxH];
}

let _firKey = null;
let _firVal = null;

export function fittedImageRect() {
  const cw = window.innerWidth, ch = window.innerHeight;
  if (!board.areaWidth || !board.areaHeight) return null;

  const key = cw + "," + ch + "," + board.areaWidth + ","
            + board.areaHeight + "," + view.zoom + ","
            + view.panX + "," + view.panY;
  if (key === _firKey) return _firVal;

  const s = view.zoom;
  const w = board.areaWidth  * s;
  const h = board.areaHeight * s;
  const x0 = (cw - w) / 2 + view.panX;
  const y0 = (ch - h) / 2 + view.panY;

  _firKey = key;
  _firVal = { x0, y0, w, h, s };
  return _firVal;
}

export function imageToScreen(x, y) {
  const r = fittedImageRect();
  if (!r) return [x, y];
  return [r.x0 + x * r.s, r.y0 + y * r.s];
}

export function screenToImage(sx, sy) {
  const r = fittedImageRect();
  if (!r) return [0, 0];
  return [(sx - r.x0) / r.s, (sy - r.y0) / r.s];
}

let _drawScheduled = false;
let _drawFn = null;

export function _setDraw(fn) { _drawFn = fn; }

export function _scheduleDraw() {
  if (_drawScheduled) return;
  _drawScheduled = true;
  const fire = () => {
    _drawScheduled = false;
    if (_drawFn) _drawFn();
  };
  if (typeof requestAnimationFrame === "function") requestAnimationFrame(fire);
  else setTimeout(fire, 16);
}

export function resize() {
  _dpr = window.devicePixelRatio || 1;
  const cw = window.innerWidth, ch = window.innerHeight;
  canvas.width  = Math.round(cw * _dpr);
  canvas.height = Math.round(ch * _dpr);
  canvas.style.width  = cw + "px";
  canvas.style.height = ch + "px";
  ctx.setTransform(_dpr, 0, 0, _dpr, 0, 0);
  clampPan();
  if (_drawFn) _drawFn();
}
window.addEventListener("resize", resize);
"""