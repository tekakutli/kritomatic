"""Mouse handling and drag math for the scratch rectangle.

Pan/zoom is delegated to `installPanZoom` from pgruntime.  Pan wins
over scratch-rect interaction (space+left or middle-click starts a
pan even when the cursor is over a scratch handle) — matching the
original magi behaviour, and the factory's check-order.

The scratch-rect drag, hover cursor, and the Escape-to-clear-crop
shortcut stay local — those are magi-specific.
"""

DISPATCH_JS = r"""
import {
  canvas, board, view,
  screenToImage, fittedImageRect, clampPan, zoomAt, resetView,
  setScratchRect, setViewingCharacter, _scheduleDrawView,
} from "./pg_state.js";
import { installPanZoom } from "./pgruntime/js/pan_zoom.js";
import { BBOX_MIN_SIZE, HANDLE_TOL_PX } from "./pg_tuning.js";

/* ============================================================
   Screen-space geometry helpers
   ============================================================ */

export function bboxScreenRect(bbox) {
  const r = fittedImageRect();
  if (!r) return null;
  return {
    x0: r.x0 + bbox.x * r.w,
    y0: r.y0 + bbox.y * r.h,
    x1: r.x0 + (bbox.x + bbox.w) * r.w,
    y1: r.y0 + (bbox.y + bbox.h) * r.h,
  };
}

export function scratchRectScreen() {
  const r = fittedImageRect();
  if (!r) return null;
  const s = board.scratchRect;
  return {
    x0: r.x0 + s.x * r.w,
    y0: r.y0 + s.y * r.h,
    x1: r.x0 + (s.x + s.w) * r.w,
    y1: r.y0 + (s.y + s.h) * r.h,
  };
}

export function scratchRectHandles() {
  const rect = scratchRectScreen();
  if (!rect) return null;
  const { x0, y0, x1, y1 } = rect;
  return [
    { name: 'nw', x: x0, y: y0 },
    { name: 'ne', x: x1, y: y0 },
    { name: 'sw', x: x0, y: y1 },
    { name: 'se', x: x1, y: y1 },
    { name: 'n',  x: (x0 + x1) / 2, y: y0 },
    { name: 's',  x: (x0 + x1) / 2, y: y1 },
    { name: 'w',  x: x0, y: (y0 + y1) / 2 },
    { name: 'e',  x: x1, y: (y0 + y1) / 2 },
  ];
}

function _cursorFor(name) {
  switch (name) {
    case 'nw': case 'se': return 'nwse-resize';
    case 'ne': case 'sw': return 'nesw-resize';
    case 'n':  case 's':  return 'ns-resize';
    case 'e':  case 'w':  return 'ew-resize';
    case 'move':          return 'move';
    default:              return 'default';
  }
}

/* ============================================================
   Hit testing
   ============================================================ */

function _hitScratchHandle(sx, sy) {
  if (board.viewingCharacterIdx >= 0) return null;
  const hs = scratchRectHandles();
  if (!hs) return null;
  const tol = HANDLE_TOL_PX;
  for (const h of hs) {
    if (Math.abs(sx - h.x) <= tol && Math.abs(sy - h.y) <= tol) {
      return h.name;
    }
  }
  return null;
}

function _hitScratchInterior(cx, cy) {
  if (board.viewingCharacterIdx >= 0) return false;
  const s = board.scratchRect;
  const x1 = s.x * board.imageWidth;
  const y1 = s.y * board.imageHeight;
  const x2 = (s.x + s.w) * board.imageWidth;
  const y2 = (s.y + s.h) * board.imageHeight;
  return cx >= x1 && cx <= x2 && cy >= y1 && cy <= y2;
}

/* ============================================================
   Drag math (image-normalized space)
   ============================================================ */

function _applyRectDrag(startRect, handle, dxNorm, dyNorm) {
  let x1 = startRect.x, y1 = startRect.y;
  let x2 = startRect.x + startRect.w, y2 = startRect.y + startRect.h;

  if (handle === 'move') {
    const w = x2 - x1, h = y2 - y1;
    x1 = Math.max(0, Math.min(1 - w, x1 + dxNorm));
    y1 = Math.max(0, Math.min(1 - h, y1 + dyNorm));
    return { x: x1, y: y1, w, h };
  }

  if (handle.includes('w')) x1 += dxNorm;
  if (handle.includes('e')) x2 += dxNorm;
  if (handle.includes('n')) y1 += dyNorm;
  if (handle.includes('s')) y2 += dyNorm;

  x1 = Math.max(0, Math.min(1, x1));
  x2 = Math.max(0, Math.min(1, x2));
  y1 = Math.max(0, Math.min(1, y1));
  y2 = Math.max(0, Math.min(1, y2));

  if (x1 > x2) [x1, x2] = [x2, x1];
  if (y1 > y2) [y1, y2] = [y2, y1];

  if (x2 - x1 < BBOX_MIN_SIZE) {
    if (handle.includes('w')) x1 = Math.max(0, x2 - BBOX_MIN_SIZE);
    else                     x2 = Math.min(1, x1 + BBOX_MIN_SIZE);
  }
  if (y2 - y1 < BBOX_MIN_SIZE) {
    if (handle.includes('n')) y1 = Math.max(0, y2 - BBOX_MIN_SIZE);
    else                     y2 = Math.min(1, y1 + BBOX_MIN_SIZE);
  }

  return { x: x1, y: y1, w: x2 - x1, h: y2 - y1 };
}

/* ============================================================
   Pan / zoom — from the factory
   ============================================================ */

function _tryStartScratchDrag(e) {
  if (e.button !== 0) return false;
  if (!board.imageEl) return false;
  if (board.viewingCharacterIdx >= 0) return false;

  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left, sy = e.clientY - rect.top;
  const r = fittedImageRect();
  if (!r) return false;
  const [cx, cy] = screenToImage(sx, sy);

  const hname = _hitScratchHandle(sx, sy);
  if (hname) {
    board.dragActive    = true;
    board.dragHandle    = hname;
    board.dragStartRect = { ...board.scratchRect };
    board.dragStartIx   = cx;
    board.dragStartIy   = cy;
    canvas.style.cursor = _cursorFor(hname);
    e.preventDefault();
    return true;
  }

  if (_hitScratchInterior(cx, cy)) {
    board.dragActive    = true;
    board.dragHandle    = 'move';
    board.dragStartRect = { ...board.scratchRect };
    board.dragStartIx   = cx;
    board.dragStartIy   = cy;
    canvas.style.cursor = 'move';
    e.preventDefault();
    return true;
  }

  return false;
}

const _panZoom = installPanZoom(canvas, {
  view, clampPan, zoomAt, resetView,
  _scheduleDrawView,
  onBeforeMouseDown: _tryStartScratchDrag,
});

/* ============================================================
   Scratch-rect drag, hover, and crop-view exit
   ============================================================ */

canvas.addEventListener("contextmenu", (e) => e.preventDefault());

canvas.addEventListener("mousemove", (e) => {
  // Pan/space handlers own the cursor while active — skip our updates.
  if (_panZoom.isPanActive()) return;
  if (_panZoom.isSpaceDown()) return;

  if (!board.imageEl) { canvas.style.cursor = "default"; return; }

  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left, sy = e.clientY - rect.top;
  const r = fittedImageRect();
  if (!r) return;
  const [cx, cy] = screenToImage(sx, sy);

  if (board.dragActive) {
    const dxNorm = (cx - board.dragStartIx) / board.imageWidth;
    const dyNorm = (cy - board.dragStartIy) / board.imageHeight;
    const next = _applyRectDrag(
      board.dragStartRect, board.dragHandle, dxNorm, dyNorm,
    );
    setScratchRect(next);
    canvas.style.cursor = _cursorFor(board.dragHandle);
    return;
  }

  if (board.viewingCharacterIdx >= 0) {
    canvas.style.cursor = "default";
    return;
  }

  const hname = _hitScratchHandle(sx, sy);
  if (hname) {
    canvas.style.cursor = _cursorFor(hname);
    return;
  }
  if (_hitScratchInterior(cx, cy)) {
    canvas.style.cursor = 'move';
    return;
  }
  canvas.style.cursor = "crosshair";
});

window.addEventListener("mouseup", () => {
  if (board.dragActive) {
    board.dragActive    = false;
    board.dragHandle    = null;
    board.dragStartRect = null;
    canvas.style.cursor = "crosshair";
  }
});

window.addEventListener("keydown", (e) => {
  const t = e.target;
  if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA"
            || t.tagName === "SELECT")) return;

  if (e.key === "Escape") {
    e.preventDefault();
    if (board.viewingCharacterIdx >= 0) {
      setViewingCharacter(-1);
    }
    return;
  }
});
"""