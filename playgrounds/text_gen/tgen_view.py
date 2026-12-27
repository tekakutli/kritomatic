"""
tgen_view.py — canvas rendering, pan/zoom/event handlers, draw().

The preview draws the cached render result with the view transform
(zoom, panX, panY) applied.  Pan/zoom is one translate + one scale per
frame — the text is NOT re-rendered on pan/zoom.
"""

TGEN_VIEW_JS = r"""
import {
  canvas, ctx, dpr, view, state, s2b, requestDraw,
} from "./tgen_core.js";
import { getRenderResult, isFontLoaded } from "./tgen_render.js";

/* ==========================================================================
   DRAW
   ========================================================================== */

export function draw() {
  const cw = window.innerWidth;
  const ch = window.innerHeight;

  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#0a0e14";
  ctx.fillRect(0, 0, cw, ch);

  const result = getRenderResult();

  if (!result) {
    _drawEmptyState(cw, ch);
    _updateStatus(null);
    _drawViewportBorder(cw, ch);
    return;
  }

  ctx.save();
  ctx.translate(view.panX, view.panY);
  ctx.scale(view.zoom, view.zoom);

  ctx.drawImage(result.canvas, 0, 0);

  ctx.strokeStyle = "rgba(0, 229, 255, 0.35)";
  ctx.lineWidth   = Math.max(1, 1.2 / view.zoom);
  ctx.strokeRect(0.5 / view.zoom, 0.5 / view.zoom,
                 result.width  - 1 / view.zoom,
                 result.height - 1 / view.zoom);

  ctx.restore();

  _updateStatus(result);
  _drawViewportBorder(cw, ch);
}

function _drawEmptyState(cw, ch) {
  let msg = "enter text to preview";
  let sub = "";

  if (!state.cfg.fontId) {
    msg = "select a font";
    sub = "pick from the Font dropdown";
  } else if (!isFontLoaded(state.cfg.fontId)) {
    msg = "loading font…";
    sub = "";
  } else if (!state.text || !state.text.trim()) {
    msg = "enter text to preview";
    sub = "type in the Text field";
  }

  ctx.fillStyle = "#5a6774";
  ctx.font = "700 13px 'JetBrains Mono', monospace";
  ctx.textAlign    = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(msg, cw / 2, ch / 2);

  if (sub) {
    ctx.fillStyle = "#3d4756";
    ctx.font = "600 10px 'JetBrains Mono', monospace";
    ctx.fillText(sub, cw / 2, ch / 2 + 22);
  }
}

function _drawViewportBorder(cw, ch) {
  const M = 6;
  ctx.strokeStyle = "#1e2836";
  ctx.lineWidth   = 0.8;
  ctx.strokeRect(M + 0.5, M + 0.5, cw - 2 * M - 1, ch - 2 * M - 1);
}

let _lastStatusText  = null;
let _lastStatusClass = null;

function _updateStatus(result) {
  const el = document.getElementById("status");
  if (!el) return;

  let text, cls;
  if (!result) {
    text = state.cfg.fontId && isFontLoaded(state.cfg.fontId)
      ? "no text"
      : "no preview";
    cls = "warn";
  } else {
    text =
      result.width + "\u00d7" + result.height + " px" +
      "  \u00b7  " + state.cfg.fontSize + "px" +
      "  \u00b7  zoom " + (view.zoom * 100).toFixed(0) + "%";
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
  const result = getRenderResult();
  if (!result) return;
  const cw  = window.innerWidth;
  const ch  = window.innerHeight;
  const pad = 48;
  const zx  = (cw - pad * 2) / result.width;
  const zy  = (ch - pad * 2) / result.height;
  view.zoom = Math.max(0.05, Math.min(zx, zy, 6));
  view.panX = (cw - result.width  * view.zoom) / 2;
  view.panY = (ch - result.height * view.zoom) / 2;
}

/* ==========================================================================
   CANVAS EVENTS — pan and zoom
   ========================================================================== */

let _drag = null;

canvas.addEventListener("mousedown", (e) => {
  if (e.button !== 0) return;
  const rect = canvas.getBoundingClientRect();
  _drag = {
    startSx: e.clientX - rect.left,
    startSy: e.clientY - rect.top,
    startPanX: view.panX,
    startPanY: view.panY,
  };
  canvas.style.cursor = "grabbing";
});

window.addEventListener("mousemove", (e) => {
  if (!_drag) return;
  const rect = canvas.getBoundingClientRect();
  const sx = e.clientX - rect.left;
  const sy = e.clientY - rect.top;
  view.panX = _drag.startPanX + (sx - _drag.startSx);
  view.panY = _drag.startPanY + (sy - _drag.startSy);
  requestDraw();
});

window.addEventListener("mouseup", () => {
  if (_drag) {
    _drag = null;
    canvas.style.cursor = "default";
  }
});

canvas.addEventListener("wheel", (e) => {
  e.preventDefault();
  const rect = canvas.getBoundingClientRect();
  const mx = e.clientX - rect.left;
  const my = e.clientY - rect.top;
  const [bx, by] = s2b(mx, my);

  const factor = e.deltaY < 0 ? 1.10 : 1 / 1.10;
  view.zoom = Math.max(0.05, Math.min(20, view.zoom * factor));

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