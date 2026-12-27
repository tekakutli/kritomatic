"""
pgen_view.py — canvas rendering, pan/zoom/event handlers, draw().

The preview canvas is drawn from `getPreviewLayout()`.  Every placement
is a prepared canvas at its intrinsic size; the view transform
(zoom, panX, panY) is applied to ctx before the drawImage loop, so
pan/zoom is one translate + one scale per frame.

Export uses a different code path (in pgen_panel.js): an offscreen
canvas at layout.width × layout.height × exportScale, drawImage at
1:1, then toBlob + download.  Export calls `getExportLayout()` which
uses full-resolution sources.

STATUS BAR DOM GUARD
====================
`_updateStatus` runs on every `draw()`.  During pan/zoom, draw() fires
~60 Hz, so this was writing `el.textContent = "..."` on every frame —
even when the string hadn't changed.  Modern browsers may not re-flow
when the value is identical, but a textContent write still counts as a
DOM mutation (invalidation, possible reflow via the status element's
layout depending on siblings).

`_lastStatusText` / `_lastStatusClass` cache the last-written values;
the setter is skipped when equal.  Pan/zoom now touches zero DOM nodes
per frame.
"""

VIEW_JS = r"""
import {
  canvas, ctx, dpr, view, state, s2b, requestDraw,
  missingImageLabels, neededImageIndices,
} from "./pgen_core.js";
import { getPreviewLayout } from "./pgen_layout.js";

/* ==========================================================================
   DRAW
   ========================================================================== */

export function draw() {
  const cw = window.innerWidth;
  const ch = window.innerHeight;

  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#0a0e14";
  ctx.fillRect(0, 0, cw, ch);

  const layout = getPreviewLayout();

  if (!layout) {
    _drawEmptyState(cw, ch);
    _updateStatus(null);
    _drawViewportBorder(cw, ch);
    return;
  }

  ctx.save();
  ctx.translate(view.panX, view.panY);
  ctx.scale(view.zoom, view.zoom);

  if (state.cfg.background) {
    ctx.fillStyle = state.cfg.background;
    ctx.fillRect(0, 0, layout.width, layout.height);
  }

  for (const p of layout.placements) {
    ctx.drawImage(p.img, p.x, p.y);
  }

  ctx.strokeStyle = "rgba(0, 229, 255, 0.35)";
  ctx.lineWidth = Math.max(1, 1.2 / view.zoom);
  ctx.strokeRect(0.5 / view.zoom, 0.5 / view.zoom,
                 layout.width - 1 / view.zoom,
                 layout.height - 1 / view.zoom);

  ctx.restore();

  _updateStatus(layout);
  _drawViewportBorder(cw, ch);
}

function _drawEmptyState(cw, ch) {
  const missing = missingImageLabels();
  let msg;
  if (missing.length === 0) {
    msg = "no pattern";
  } else if (missing.length === 1) {
    msg = "load image " + missing[0];
  } else {
    msg = "load images " + missing.join(", ");
  }
  ctx.fillStyle = "#5a6774";
  ctx.font = "700 13px 'JetBrains Mono', monospace";
  ctx.textAlign    = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(msg, cw / 2, ch / 2);

  ctx.fillStyle = "#3d4756";
  ctx.font = "600 10px 'JetBrains Mono', monospace";
  ctx.fillText("mode: " + state.mode, cw / 2, ch / 2 + 22);
}

function _drawViewportBorder(cw, ch) {
  const M = 6;
  ctx.strokeStyle = "#1e2836";
  ctx.lineWidth = 0.8;
  ctx.strokeRect(M + 0.5, M + 0.5, cw - 2 * M - 1, ch - 2 * M - 1);
}

let _lastStatusText  = null;
let _lastStatusClass = null;

function _updateStatus(layout) {
  const el = document.getElementById("status");
  if (!el) return;

  let text, cls;

  if (!layout) {
    const missing = missingImageLabels();
    if (missing.length === 0) {
      text = state.mode + "  \u00b7  no pattern";
    } else {
      text = state.mode + "  \u00b7  load " + missing.join(", ");
    }
    cls = "warn";
  } else {
    text =
      state.mode +
      "  \u00b7  " + layout.width + "\u00d7" + layout.height + " px" +
      "  \u00b7  " + layout.placements.length + " tile(s)" +
      "  \u00b7  tile " + layout.tileW + "\u00d7" + layout.tileH +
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
    import("./pgen_layout.js").then(m => {
      m.fitPatternToViewport();
      requestDraw();
    }).catch(() => {});
  }
});

canvas.style.cursor = "default";
"""