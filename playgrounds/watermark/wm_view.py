"""
wm_view.py — canvas rendering, pan/zoom, watermark drag chrome.

Draw order (inside the world transform):

    1. source canvas rect + (if image source and Show source on) the
       source image itself, drawn at (0, 0) with the canvas dims
    2. the watermark, positioned at its resolved (x, y) — computed from
       cfg.anchor + cfg.marginX/marginY (or from state.dragPosition
       during an active drag)
    3. guide lines at x = W/2 and y = H/2 (when cfg.snapToCenter) —
       the visual counterpart to the middle-third position snap
    4. the chrome — dashed AABB around the watermark + 4 corner dots

DRAG SEMANTICS
==============
    mousedown on the chrome AABB → watermark drag; sets
                                   state.dragPosition to the new
                                   top-left on every move
    mousedown elsewhere          → pan the view
    mouseup after watermark drag → snap the position based on
                                    cfg.snapToCenter and
                                    cfg.snapToBoundaries, then write
                                    the resulting margins into cfg
                                    (relative to the CURRENT manual
                                    anchor).  Anchor is NOT touched.
                                    Dispatch "wm-cfg-changed".

The anchor is fully manual — set only by the dropdown in the panel.
Dragging never changes it.  See wm_core.py, POSITIONING — ANCHOR IS
MANUAL.

STUCK-DRAG GUARDS
=================
`state.dragPosition` is the transient top-left of the dragged chrome
during an active drag.  `_currentWmRect()` prefers it over the
computed position, so if it's left behind (a `mouseup` that didn't
fire, an exception during margin computation, a tab switch mid-drag),
it would override the field value indefinitely — the "field edits
don't move it until I drag" symptom.

Three guards prevent that:
  · `mouseup` wraps the margin-compute + write + event-dispatch in
    `try/finally` — `state.dragPosition` and `_wmDrag` are cleared
    unconditionally.
  · `window blur` clears the drag state — if the mouseup was genuinely
    lost (drag out of window, tab switch), this catches it.
  · `state.dragPosition` is also cleared by field writes (in
    wm_panel.js) — a field edit is an explicit override, so any stuck
    drag state must be discarded.

See the FIELD WRITES ARE RAW section in wm_panel.js for the field-side
guard.

GUIDE LINES
===========
Drawn at x = W/2 (vertical) and y = H/2 (horizontal), dashed yellow,
matching the middle-third snap zone.  Visible when cfg.snapToCenter
is true; hidden otherwise.  Drawn on top of the watermark but below
the chrome.

BOUNDARY SNAP
=============
Handled by `positionToAnchorMargins` on release.  When
cfg.snapToBoundaries is true and a watermark edge is within the snap
threshold of a canvas boundary, the position snaps so that edge lands
on the boundary.  No dedicated boundary guides are drawn; the visual
feedback is the watermark jumping flush against the canvas edge on
release.  Canvas rect gets a slightly brighter border when
snapToBoundaries is on, hinting the edge-snap zone.
"""

WM_VIEW_JS = r"""
import {
  canvas, ctx, dpr, view, state, s2w, requestDraw,
  computeWatermarkRect, positionToAnchorMargins,
} from "./wm_core.js";

/* ==========================================================================
   DRAW
   ========================================================================== */

export function draw() {
  const cw = window.innerWidth;
  const ch = window.innerHeight;

  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#0a0e14";
  ctx.fillRect(0, 0, cw, ch);

  _drawGrid(cw, ch);

  ctx.save();
  ctx.translate(view.panX, view.panY);
  ctx.scale(view.zoom, view.zoom);

  _drawSourceCanvas();
  _drawWatermark();
  _drawGuides();
  _drawChrome();

  ctx.restore();

  _drawEmptyHint(cw, ch);
  _drawViewportBorder(cw, ch);
  _updateStatus();
}

function _drawGrid(cw, ch) {
  ctx.save();
  ctx.strokeStyle = "rgba(30, 40, 54, 0.35)";
  ctx.lineWidth = 1;
  const step = 100 * view.zoom;
  if (step > 8) {
    const ox = ((view.panX % step) + step) % step;
    const oy = ((view.panY % step) + step) % step;
    for (let x = ox; x < cw; x += step) {
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, ch); ctx.stroke();
    }
    for (let y = oy; y < ch; y += step) {
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(cw, y); ctx.stroke();
    }
  }
  ctx.restore();
}

function _drawSourceCanvas() {
  if (!state.sourceWidth || !state.sourceHeight) return;

  const W = state.sourceWidth;
  const H = state.sourceHeight;

  ctx.fillStyle = "#0e1622";
  ctx.fillRect(0, 0, W, H);

  if (state.sourceKind === "image" && state.sourceImg && state.showSourceImage) {
    ctx.drawImage(state.sourceImg, 0, 0, W, H);
  }

  ctx.strokeStyle = state.cfg.snapToBoundaries
    ? "rgba(0, 229, 255, 0.55)"
    : "rgba(0, 229, 255, 0.35)";
  ctx.lineWidth = 1.2 / view.zoom;
  ctx.setLineDash([6 / view.zoom, 6 / view.zoom]);
  ctx.strokeRect(0, 0, W, H);
  ctx.setLineDash([]);

  ctx.save();
  ctx.font = `700 ${12 / view.zoom}px 'JetBrains Mono', monospace`;
  ctx.textAlign = "left";
  ctx.textBaseline = "bottom";
  ctx.fillStyle = "rgba(0, 229, 255, 0.55)";
  ctx.fillText(`${W} \u00d7 ${H}`, 4 / view.zoom, -4 / view.zoom);
  ctx.restore();
}

function _drawGuides() {
  if (!state.cfg.snapToCenter) return;
  if (!state.sourceWidth || !state.sourceHeight) return;

  const W = state.sourceWidth;
  const H = state.sourceHeight;

  ctx.save();
  ctx.strokeStyle = "rgba(255, 230, 0, 0.55)";
  ctx.lineWidth = 1 / view.zoom;
  ctx.setLineDash([8 / view.zoom, 6 / view.zoom]);

  ctx.beginPath();
  ctx.moveTo(W / 2, 0);
  ctx.lineTo(W / 2, H);
  ctx.stroke();

  ctx.beginPath();
  ctx.moveTo(0, H / 2);
  ctx.lineTo(W, H / 2);
  ctx.stroke();

  ctx.restore();
}

function _currentWmRect() {
  if (!state.watermarkImg || !state.sourceWidth || !state.sourceHeight) {
    return null;
  }
  const base = computeWatermarkRect(
    state.cfg,
    state.sourceWidth,
    state.sourceHeight,
    state.watermarkImg.width,
    state.watermarkImg.height,
  );
  if (!base) return null;
  if (state.dragPosition) {
    return { ...base, x: state.dragPosition.x, y: state.dragPosition.y };
  }
  return base;
}

function _drawWatermark() {
  const rect = _currentWmRect();
  if (!rect) return;

  const img = state.watermarkImg;
  const iw = img.width;
  const ih = img.height;

  ctx.save();
  ctx.translate(rect.x + rect.w / 2, rect.y + rect.h / 2);
  ctx.rotate(rect.rotMod * Math.PI / 180);
  if (state.cfg.flipH) ctx.scale(-1, 1);
  if (state.cfg.flipV) ctx.scale(1, -1);
  ctx.globalAlpha = Math.max(0, Math.min(100, state.cfg.opacity)) / 100;

  const dw = iw * rect.scale;
  const dh = ih * rect.scale;
  ctx.drawImage(img, -dw / 2, -dh / 2, dw, dh);

  ctx.restore();
}

function _drawChrome() {
  const rect = _currentWmRect();
  if (!rect) return;

  ctx.save();
  ctx.strokeStyle = "rgba(0, 229, 255, 0.9)";
  ctx.lineWidth = 1.5 / view.zoom;
  ctx.setLineDash([6 / view.zoom, 4 / view.zoom]);
  ctx.strokeRect(rect.x, rect.y, rect.w, rect.h);
  ctx.setLineDash([]);

  ctx.fillStyle = "rgba(0, 229, 255, 0.85)";
  const handleR = 4 / view.zoom;
  for (const [hx, hy] of [
    [rect.x, rect.y],
    [rect.x + rect.w, rect.y],
    [rect.x, rect.y + rect.h],
    [rect.x + rect.w, rect.y + rect.h],
  ]) {
    ctx.beginPath();
    ctx.arc(hx, hy, handleR, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();
}

function _drawEmptyHint(cw, ch) {
  if (state.sourceWidth && state.watermarkImg) return;
  let msg, sub;
  if (!state.sourceWidth) {
    msg = "drop a .kra or image";
    sub = "or use the Source dropzone in the panel";
  } else {
    msg = "drop a watermark image";
    sub = "or use the Watermark dropzone in the panel";
  }
  ctx.save();
  ctx.fillStyle = "#5a6774";
  ctx.font = "700 13px 'JetBrains Mono', monospace";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(msg, cw / 2, ch / 2);
  ctx.fillStyle = "#3d4756";
  ctx.font = "600 10px 'JetBrains Mono', monospace";
  ctx.fillText(sub, cw / 2, ch / 2 + 22);
  ctx.restore();
}

function _drawViewportBorder(cw, ch) {
  const M = 6;
  ctx.strokeStyle = "#1e2836";
  ctx.lineWidth = 0.8;
  ctx.strokeRect(M + 0.5, M + 0.5, cw - 2 * M - 1, ch - 2 * M - 1);
}

let _lastStatusText = null;
let _lastStatusClass = null;

function _updateStatus() {
  const el = document.getElementById("status");
  if (!el) return;
  let text, cls;

  if (!state.sourceWidth || !state.watermarkImg) {
    text = state.sourceWidth
      ? "source ready \u00b7 load watermark"
      : "load source";
    cls = "warn";
  } else {
    const rect = _currentWmRect();
    const modeTag = state.cfg.marginMode === "percent" ? "frac" : "px";
    text =
      `${state.sourceWidth}\u00d7${state.sourceHeight} px` +
      `  \u00b7  wm ${rect ? rect.w : "?"}\u00d7${rect ? rect.h : "?"}` +
      `  \u00b7  rot ${state.cfg.rotation}\u00b0` +
      `  \u00b7  anchor ${state.cfg.anchor}` +
      `  \u00b7  X/Y(${modeTag}) ${state.cfg.marginX}/${state.cfg.marginY}` +
      `  \u00b7  zoom ${(view.zoom * 100).toFixed(0)}%`;
    cls = "ok";
  }

  if (text !== _lastStatusText) {
    el.textContent = text;
    _lastStatusText = text;
  }
  if (cls !== _lastStatusClass) {
    el.className = cls;
    _lastStatusClass = cls;
  }
}

/* ==========================================================================
   FIT TO VIEWPORT
   ========================================================================== */

export function fitToViewport() {
  if (!state.sourceWidth || !state.sourceHeight) return;
  const cw = window.innerWidth;
  const ch = window.innerHeight;
  const pad = 60;
  const zx = (cw - pad * 2) / state.sourceWidth;
  const zy = (ch - pad * 2) / state.sourceHeight;
  view.zoom = Math.max(0.01, Math.min(zx, zy, 4));
  view.panX = (cw - state.sourceWidth  * view.zoom) / 2;
  view.panY = (ch - state.sourceHeight * view.zoom) / 2;
}

/* ==========================================================================
   POINTER STATE
   ========================================================================== */

let _viewDrag = null;
let _wmDrag   = null;

function _hitWatermark(sx, sy) {
  const rect = _currentWmRect();
  if (!rect) return false;
  const [wx, wy] = s2w(sx, sy);
  return wx >= rect.x && wx <= rect.x + rect.w &&
         wy >= rect.y && wy <= rect.y + rect.h;
}

/* ==========================================================================
   CANVAS EVENTS
   ========================================================================== */

canvas.addEventListener("mousedown", (e) => {
  if (e.button !== 0) return;
  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left;
  const sy = e.clientY - rect.top;

  if (_hitWatermark(sx, sy)) {
    const wm = _currentWmRect();
    _wmDrag = {
      startSx: sx, startSy: sy,
      startRectX: wm.x, startRectY: wm.y,
      wmW: wm.w, wmH: wm.h,
      moved: false,
    };
    canvas.style.cursor = "grabbing";
    return;
  }

  _viewDrag = {
    startSx: sx, startSy: sy,
    startPanX: view.panX, startPanY: view.panY,
  };
  canvas.style.cursor = "grabbing";
});

window.addEventListener("mousemove", (e) => {
  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left;
  const sy = e.clientY - rect.top;

  if (_wmDrag) {
    const dx = (sx - _wmDrag.startSx) / view.zoom;
    const dy = (sy - _wmDrag.startSy) / view.zoom;
    if (!_wmDrag.moved && Math.hypot(dx, dy) > 2) _wmDrag.moved = true;
    if (_wmDrag.moved) {
      state.dragPosition = {
        x: _wmDrag.startRectX + dx,
        y: _wmDrag.startRectY + dy,
      };
      requestDraw();
    }
    return;
  }

  if (_viewDrag) {
    view.panX = _viewDrag.startPanX + (sx - _viewDrag.startSx);
    view.panY = _viewDrag.startPanY + (sy - _viewDrag.startSy);
    requestDraw();
    return;
  }

  if (_hitWatermark(sx, sy)) canvas.style.cursor = "grab";
  else                       canvas.style.cursor = "default";
});

window.addEventListener("mouseup", () => {
  if (_wmDrag) {
    // Wrap in try/finally so `state.dragPosition` and `_wmDrag` are
    // cleared unconditionally — even if `positionToAnchorMargins`
    // or the event dispatch throws mid-release, we must not leave a
    // stuck dragPosition behind (see the module docstring,
    // STUCK-DRAG GUARDS).
    try {
      if (_wmDrag.moved && state.dragPosition) {
        const rect = _currentWmRect();
        const { mx, my } = positionToAnchorMargins(
          state.sourceWidth, state.sourceHeight,
          rect.w, rect.h,
          state.dragPosition.x, state.dragPosition.y,
          state.cfg.anchor,
          state.cfg.snapToCenter,
          state.cfg.snapToBoundaries,
          state.cfg.marginMode,
        );
        state.cfg.marginX = mx;
        state.cfg.marginY = my;
        // Note: state.cfg.anchor is NOT modified — anchor is manual.
        window.dispatchEvent(new CustomEvent("wm-cfg-changed"));
      }
    } finally {
      state.dragPosition = null;
      _wmDrag = null;
      requestDraw();
    }
  }
  if (_viewDrag) {
    _viewDrag = null;
    requestDraw();
  }
  canvas.style.cursor = "default";
});

// Safety net — if the mouseup was genuinely lost (drag out of the
// browser window, tab switch mid-drag, focus change), clear the
// stuck drag state on blur.  See the module docstring,
// STUCK-DRAG GUARDS.
window.addEventListener("blur", () => {
  if (_wmDrag || _viewDrag || state.dragPosition) {
    _wmDrag = null;
    _viewDrag = null;
    state.dragPosition = null;
    requestDraw();
  }
});

canvas.addEventListener("wheel", (e) => {
  e.preventDefault();
  const rect = canvas.getBoundingClientRect();
  const mx = e.clientX - rect.left;
  const my = e.clientY - rect.top;
  const [bx, by] = s2w(mx, my);

  const factor = e.deltaY < 0 ? 1.10 : 1 / 1.10;
  view.zoom = Math.max(0.01, Math.min(20, view.zoom * factor));

  view.panX = mx - bx * view.zoom;
  view.panY = my - by * view.zoom;
  requestDraw();
}, { passive: false });

window.addEventListener("keydown", (e) => {
  const t = e.target;
  if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" ||
            t.tagName === "SELECT")) return;
  if (e.ctrlKey || e.metaKey || e.altKey) return;

  const k = e.key.toLowerCase();
  if (k === "f") {
    e.preventDefault();
    fitToViewport();
    requestDraw();
  }
});

canvas.style.cursor = "default";
"""