"""
pgen_core.py — canvas, view, session state, image slots.

cfg now includes `minRepeat` — the Canvas Fit minimum-tiles-per-axis
setting.  It's the only cfg field read by the fit algorithm but not by
the layout pipeline: it doesn't affect rendering, only what
`_runCanvasFit()` will pick for (repeatX, repeatY, scale).

`state.imageDataUrls[]` caches base64 PNG data URLs for state
serialization (invalidated on image load / clear / copy).
"""

CORE_JS = r"""
export const canvas = document.getElementById("c");
export const ctx    = canvas.getContext("2d");
export let   dpr    = window.devicePixelRatio || 1;

export const view = { zoom: 1, panX: 0, panY: 0 };

export function s2b(sx, sy) { return [(sx - view.panX) / view.zoom,
                                      (sy - view.panY) / view.zoom]; }
export function b2s(bx, by) { return [bx * view.zoom + view.panX,
                                      by * view.zoom + view.panY]; }

export const state = {
  mode: "single",
  cfg: {
    repeatX:         4,
    repeatY:         4,
    offset:          50,
    scale:           0,            // global scale %, factor = 1 + pct/100
    perImageScale:   [0, 0, 0],   // secondary per-image scale %
    globalRotation:  0,            // global rotation degrees
    rotations:       [0, 0, 0],   // per-image rotation (additive on global)
    verticalGap:     0,            // % of tile height; + = gap, - = overlap
    horizontalGap:   0,            // % of tile width
    background:      "",
    numVariations:   1,
    imageMode:       "sequential",
    seed:            null,
    minRepeat:       4,            // Canvas Fit: minimum tiles per axis
    exportScale:     1,
  },
  images:        [null, null, null],
  imageNames:    ["",   "",   ""],
  imageDataUrls: [null, null, null],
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

export function neededImageIndices() {
  if (state.mode === "single" || state.mode === "variations") return [0];
  if (state.mode === "pair")        return [0, 1];
  if (state.mode === "interleaved") return [0, 1, 2];
  return [];
}

export function missingImageLabels() {
  const missing = [];
  for (const i of neededImageIndices()) {
    if (!state.images[i]) missing.push("#" + (i + 1));
  }
  return missing;
}

export function loadImageToSlot(slot, file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload  = () => {
      URL.revokeObjectURL(url);
      state.images[slot]        = img;
      state.imageNames[slot]    = file.name;
      state.imageDataUrls[slot] = null;
      resolve(img);
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("image decode failed"));
    };
    img.src = url;
  });
}
"""