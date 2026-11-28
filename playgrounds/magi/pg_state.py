"""Mutable state, canvas handles, view transforms, draw hook.

Delegates the universal canvas/view/fit/schedule boilerplate to
`makeStateBase` from pgruntime.  Magi's board extends the base with:

    · original* fields (dead-but-preserved; set by `setImage` on
      state load, never read)
    · characterBboxes + referenceEmbeddings (character stack)
    · scratchRect (draggable region)
    · viewingCharacterIdx (crop view mode)
    · drag state (scratch rect drag)
    · analyze state (analyzing, analyzeError, lastSync)

`applyCanvasImage` wraps the base's version to also set the
`original*` fields before the base runs.  The hash-changed hook
resets embeddings — same as the pre-port inline check.
"""

STATE_JS = r"""
import { makeStateBase } from "./pgruntime/js/state_base.js";

const _base = makeStateBase(document.getElementById("c"), {
  applyHooks: {
    onHashChanged: (board) => {
      board.referenceEmbeddings = board.characterBboxes.map(() => null);
    },
  },
});

export const {
  canvas, ctx, view, board,
  resetView, clampPan, zoomAt,
  fittedImageRect, imageToScreen, screenToImage,
  _setDraw, _scheduleDraw, _setDrawView, _scheduleDrawView,
  resize,
} = _base;

/* ============================================================
   Magi-specific board fields
   ============================================================ */

Object.assign(board, {
  originalImageEl:  null,
  originalWidth:    0,
  originalHeight:   0,
  originalDataUrl:  null,

  characterBboxes:     [],
  referenceEmbeddings: [],

  scratchRect: { x: 0.30, y: 0.15, w: 0.40, h: 0.75 },

  viewingCharacterIdx: -1,

  dragActive:    false,
  dragHandle:    null,
  dragStartRect: null,
  dragStartIx:   0,
  dragStartIy:   0,

  analyzing:    false,
  analyzeError: null,
  lastSync:     null,
});

/* ============================================================
   applyCanvasImage — wrap the base to set original* fields
   ============================================================ */

const _baseApplyCanvasImage = _base.applyCanvasImage;

export function applyCanvasImage(hash, dataUrl, width, height) {
  board.originalDataUrl = dataUrl;
  board.originalWidth   = width;
  board.originalHeight  = height;
  _baseApplyCanvasImage(hash, dataUrl, width, height);
}

/* ============================================================
   Helpers
   ============================================================ */

function _defaultScratchRect() {
  return { x: 0.30, y: 0.15, w: 0.40, h: 0.75 };
}

function _makeCropImage(b64) {
  const img = new Image();
  img.onload  = () => _scheduleDraw();
  img.onerror = () => _scheduleDraw();
  img.src = "data:image/png;base64," + b64;
  return img;
}

/* ============================================================
   Image loading / clearing
   ============================================================ */

export function setImage(hash, dataUrl, width, height) {
  board.imageHash       = hash;
  board.originalDataUrl = dataUrl;
  board.originalWidth   = width;
  board.originalHeight  = height;
  board.originalImageEl = null;

  board.imageEl      = null;
  board.imageWidth   = 0;
  board.imageHeight  = 0;
  board.imageDataUrl = null;

  board.characterBboxes     = [];
  board.referenceEmbeddings = [];
  board.viewingCharacterIdx = -1;
  board.scratchRect = _defaultScratchRect();
  resetView();

  const img = new Image();
  img.onload = () => {
    board.originalImageEl = img;
    board.originalWidth   = img.naturalWidth;
    board.originalHeight  = img.naturalHeight;
    board.imageEl         = img;
    board.imageWidth      = img.naturalWidth;
    board.imageHeight     = img.naturalHeight;
    board.imageDataUrl    = dataUrl;
    _scheduleDraw();
  };
  img.onerror = () => {
    board.originalImageEl = null;
    _scheduleDraw();
  };
  img.src = dataUrl;
  _scheduleDraw();
}

export function clearImage() {
  board.imageHash       = null;
  board.originalDataUrl = null;
  board.originalWidth   = 0;
  board.originalHeight  = 0;
  board.originalImageEl = null;

  board.imageEl      = null;
  board.imageWidth   = 0;
  board.imageHeight  = 0;
  board.imageDataUrl = null;

  resetView();
  board.characterBboxes     = [];
  board.referenceEmbeddings = [];
  board.viewingCharacterIdx = -1;
  board.scratchRect = _defaultScratchRect();
  _scheduleDraw();
}

/* ============================================================
   Character CRUD
   ============================================================ */

export function addCharacterBbox(bbox) {
  const b = {
    x: 0, y: 0, w: 0, h: 0,
    label:    "",
    crop_b64: null,
    cropEl:   null,
    ...bbox,
  };
  if (b.crop_b64 && !b.cropEl) {
    b.cropEl = _makeCropImage(b.crop_b64);
  }
  board.characterBboxes.push(b);
  board.referenceEmbeddings.push(null);
  _scheduleDraw();
  return board.characterBboxes.length - 1;
}

export function deleteCharacterBbox(idx) {
  if (idx < 0 || idx >= board.characterBboxes.length) return false;
  board.characterBboxes.splice(idx, 1);
  board.referenceEmbeddings.splice(idx, 1);
  if (board.viewingCharacterIdx === idx) {
    board.viewingCharacterIdx = -1;
  } else if (board.viewingCharacterIdx > idx) {
    board.viewingCharacterIdx -= 1;
  }
  _scheduleDraw();
  return true;
}

export function setCharacterBbox(idx, bbox) {
  if (idx < 0 || idx >= board.characterBboxes.length) return false;
  const old = board.characterBboxes[idx];
  board.characterBboxes[idx] = {
    ...old,
    x: bbox.x, y: bbox.y, w: bbox.w, h: bbox.h,
  };
  _scheduleDraw();
  return true;
}

export function clearAllBboxes() {
  board.characterBboxes     = [];
  board.referenceEmbeddings = [];
  board.viewingCharacterIdx = -1;
  board.scratchRect = _defaultScratchRect();
  _scheduleDraw();
}

export function setCharacterLabel(idx, label) {
  if (idx < 0 || idx >= board.characterBboxes.length) return false;
  board.characterBboxes[idx] = {
    ...board.characterBboxes[idx],
    label: String(label || ""),
  };
  return true;
}

/* ============================================================
   Scratch rect
   ============================================================ */

export function setScratchRect(rect) {
  const old = board.scratchRect;
  board.scratchRect = {
    x: rect.x != null ? rect.x : old.x,
    y: rect.y != null ? rect.y : old.y,
    w: rect.w != null ? rect.w : old.w,
    h: rect.h != null ? rect.h : old.h,
  };
  _scheduleDraw();
  return true;
}

export function resetScratchRect() {
  board.scratchRect = _defaultScratchRect();
  _scheduleDraw();
}

/* ============================================================
   Viewing mode
   ============================================================ */

export function setViewingCharacter(idx) {
  if (typeof idx !== "number" || idx < 0) {
    board.viewingCharacterIdx = -1;
  } else if (idx >= board.characterBboxes.length) {
    board.viewingCharacterIdx = -1;
  } else {
    board.viewingCharacterIdx = idx;
  }
  _scheduleDraw();
}

/* ============================================================
   Reference embeddings (parallel array)
   ============================================================ */

export function setReferenceEmbedding(idx, embedding) {
  if (idx < 0 || idx >= board.referenceEmbeddings.length) return false;
  board.referenceEmbeddings[idx] = embedding;
  _scheduleDraw();
  return true;
}

export function setReferenceEmbeddings(embeddings) {
  const out = [];
  for (let i = 0; i < board.characterBboxes.length; i++) {
    const e = (embeddings && i < embeddings.length) ? embeddings[i] : null;
    out.push(e);
  }
  board.referenceEmbeddings = out;
  _scheduleDraw();
}
"""