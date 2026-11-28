"""Layout state — canvas, view, board, viewer, bboxes, drags.

Delegates universal canvas/view/fit/schedule boilerplate to
`makeStateBase`.  Layout's board extends the base with:

    · viewer  (rect in canvas-normalized coords, aspect-locked)
    · textBboxes + characterBboxes + referenceEmbeddings
    · magi discovery (magiLabels, magiReachable — display-only)
    · selection / hover / drag state for both bbox families
    · viewer drag state

`resetViewerToFit()` fits the viewer to the image's aspect at 90% of
the fit dimension, centred.  It runs on boot and whenever the image
dims change (via the `onDimsChanged` hook).

`applyCanvasImage` preserves bboxes, referenceEmbeddings, and viewer
across image swaps — the base's default.  When dims changed, the base
fires `onDimsChanged`, which calls `resetViewerToFit()`.  Same
behaviour as the pre-port version's inline `if (!dimsMatch) refit`.
"""

STATE_JS = r"""
import { makeStateBase } from "./pgruntime/js/state_base.js";

/* ============================================================
   Base state — canvas, view, image, applyCanvasImage, schedulers
   ============================================================ */

const _base = makeStateBase(document.getElementById("c"), {
  applyHooks: {
    onDimsChanged: () => {
      // Dims are already updated to the new values when this fires.
      // Refit the viewer so the bboxes still make geometric sense.
      resetViewerToFit();
    },
  },
});

export const {
  canvas, ctx, view, board,
  resetView, clampPan, zoomAt,
  fittedImageRect, imageToScreen, screenToImage,
  applyCanvasImage,
  _setDraw, _scheduleDraw,
  _setDrawView, _scheduleDrawView,
  resize,
} = _base;

/* ============================================================
   Layout-specific board fields
   ============================================================ */

Object.assign(board, {
  viewer: {
    x: 0.05, y: 0.05, w: 0.9, h: 0.9,
    ratio: "1.00",
  },

  textBboxes:          [],
  characterBboxes:     [],
  referenceEmbeddings: [],

  magiLabels:    [],
  magiReachable: false,

  selectedKind:  null,
  selectedIdx:   -1,
  hoveredKind:   null,
  hoveredIdx:    -1,

  dragActive:    false,
  dragHandle:    null,
  dragKind:      null,
  dragIdx:       -1,
  dragStartBbox: null,
  dragStartIx:   0,
  dragStartIy:   0,

  viewerDragActive:  false,
  viewerDragHandle:  null,
  viewerDragStart:   null,
  viewerDragStartIx: 0,
  viewerDragStartIy: 0,

  mouse: { x: 0, y: 0, inside: false },
});

/* ============================================================
   Viewer aspect / fit
   ============================================================ */

export function viewerAspect() {
  const r = parseFloat(board.viewer.ratio);
  return (isFinite(r) && r > 0) ? r : 1.0;
}

export function resetViewerToFit() {
  const v = board.viewer;
  const r = viewerAspect();
  const cw = board.imageWidth;
  const ch = board.imageHeight;
  if (!cw || !ch) return;

  const targetPxH_fromH = 0.9 * ch;
  const targetPxW_fromH = targetPxH_fromH * r;
  if (targetPxW_fromH <= 0.9 * cw) {
    v.h = 0.9;
    v.w = targetPxW_fromH / cw;
  } else {
    v.w = 0.9;
    v.h = (0.9 * cw) / (r * ch);
  }
  v.x = (1 - v.w) / 2;
  v.y = (1 - v.h) / 2;
  _scheduleDraw();
}

/* ============================================================
   Bbox CRUD
   ============================================================ */

function _listFor(kind) {
  return kind === 'text' ? board.textBboxes : board.characterBboxes;
}

export function addBbox(kind, bbox) {
  const list = _listFor(kind);
  const b = { ...bbox };
  if (kind === 'text' && b.text === undefined) b.text = "";
  if (kind === 'character' && b.magiLabel === undefined) b.magiLabel = "";
  list.push(b);
  if (kind === 'character') board.referenceEmbeddings.push(null);
  _scheduleDraw();
  return list.length - 1;
}

export function deleteBbox(kind, idx) {
  const list = _listFor(kind);
  if (idx < 0 || idx >= list.length) return false;
  list.splice(idx, 1);
  if (kind === 'character') board.referenceEmbeddings.splice(idx, 1);
  if (board.selectedKind === kind && board.selectedIdx === idx) {
    board.selectedKind = null;
    board.selectedIdx = -1;
  } else if (board.selectedKind === kind && board.selectedIdx > idx) {
    board.selectedIdx -= 1;
  }
  if (board.hoveredKind === kind && board.hoveredIdx === idx) {
    board.hoveredKind = null;
    board.hoveredIdx = -1;
  } else if (board.hoveredKind === kind && board.hoveredIdx > idx) {
    board.hoveredIdx -= 1;
  }
  _scheduleDraw();
  return true;
}

export function setBbox(kind, idx, bbox) {
  const list = _listFor(kind);
  if (idx < 0 || idx >= list.length) return false;
  const old = list[idx];
  list[idx] = { ...bbox };
  if (kind === 'text' && old.text !== undefined) {
    list[idx].text = old.text;
  }
  if (kind === 'character' && old.magiLabel !== undefined) {
    list[idx].magiLabel = old.magiLabel;
  }
  _scheduleDraw();
  return true;
}

export function setBboxText(idx, text) {
  if (idx < 0 || idx >= board.textBboxes.length) return false;
  board.textBboxes[idx].text = String(text || "");
  _scheduleDraw();
  return true;
}

export function setBboxMagiLabel(idx, label) {
  if (idx < 0 || idx >= board.characterBboxes.length) return false;
  board.characterBboxes[idx].magiLabel = String(label || "");
  _scheduleDraw();
  return true;
}

export function clearAllBboxes() {
  board.textBboxes          = [];
  board.characterBboxes     = [];
  board.referenceEmbeddings = [];
  board.selectedKind = null;
  board.selectedIdx  = -1;
  board.hoveredKind  = null;
  board.hoveredIdx   = -1;
  _scheduleDraw();
}

export function seedDefault() {
  board.textBboxes = [{ x: 0.10, y: 0.02, w: 0.80, h: 0.10, text: "" }];
  board.characterBboxes = [{ x: 0.30, y: 0.15, w: 0.40, h: 0.75, magiLabel: "" }];
  board.referenceEmbeddings = [null];
  board.selectedKind = null;
  board.selectedIdx = -1;
  _scheduleDraw();
}

export function selectBbox(kind, idx) {
  if (kind !== 'text' && kind !== 'character') {
    board.selectedKind = null;
    board.selectedIdx = -1;
  } else {
    board.selectedKind = kind;
    board.selectedIdx = idx;
  }
  _scheduleDraw();
}

/* ============================================================
   Coordinate conversions
   ============================================================ */

export function canvasPxToViewerNorm(cx, cy) {
  const v = board.viewer;
  const vPxX = v.x * board.imageWidth;
  const vPxY = v.y * board.imageHeight;
  const vPxW = v.w * board.imageWidth;
  const vPxH = v.h * board.imageHeight;
  if (!vPxW || !vPxH) return [0, 0];
  return [(cx - vPxX) / vPxW, (cy - vPxY) / vPxH];
}

export function viewerNormToCanvasPx(vnx, vny) {
  const v = board.viewer;
  const vPxX = v.x * board.imageWidth;
  const vPxY = v.y * board.imageHeight;
  const vPxW = v.w * board.imageWidth;
  const vPxH = v.h * board.imageHeight;
  return [vPxX + vnx * vPxW, vPxY + vny * vPxH];
}
"""