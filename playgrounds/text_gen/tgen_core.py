"""
tgen_core.py — canvas, view, session state.

State shape:
    state = {
      text: "Hello, world!",
      recentFonts: [],
      cfg: {
        fontId: "",           // server-side font ID
        fontSize: 100,
        lineSpacing: 1.5,
        letterSpacing: 0,
        textAlign: "left",
        textColor: "#000000",
        bgColor: "transparent",
        bgOpacity: 100,       // background fill opacity, 0–100
        overallOpacity: 100,  // whole-image opacity, 0–100
        strokeColor: "",
        strokeWidth: 0,
        shadowEnabled: false,
        shadowOffsetX: 5,
        shadowOffsetY: 5,
        shadowColor: "rgba(0,0,0,0.5)",
        padding: 20,
        exportScale: 1,
      },
    }
"""

TGEN_CORE_JS = r"""
export const canvas = document.getElementById("c");
export const ctx    = canvas.getContext("2d");
export let   dpr    = window.devicePixelRatio || 1;

export const view = { zoom: 1, panX: 0, panY: 0 };

export function s2b(sx, sy) { return [(sx - view.panX) / view.zoom,
                                      (sy - view.panY) / view.zoom]; }
export function b2s(bx, by) { return [bx * view.zoom + view.panX,
                                      by * view.zoom + view.panY]; }

export const state = {
  text: "Hello, world!",
  recentFonts: [],
  cfg: {
    fontId:          "",
    fontSize:        100,
    lineSpacing:     1.5,
    letterSpacing:   0,
    textAlign:       "left",
    textColor:       "#000000",
    bgColor:         "transparent",
    bgOpacity:       100,
    overallOpacity:  100,
    strokeColor:     "",
    strokeWidth:     0,
    shadowEnabled:   false,
    shadowOffsetX:   5,
    shadowOffsetY:   5,
    shadowColor:     "rgba(0,0,0,0.5)",
    padding:         20,
    exportScale:     1,
  },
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
"""