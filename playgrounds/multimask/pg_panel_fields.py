"""Per-frame panel sync: image info, area count.

`syncImageInfo` from pgruntime handles the image line; the area count
is a two-line equality guard.  Steady-state frames touch no DOM.
"""

PANEL_FIELDS_JS = r"""
import { board } from "./pg_state.js";
import { syncImageInfo } from "./pgruntime/js/panel_fields.js";

let _els = null;
function _get() {
  if (_els) return _els;
  _els = {
    imageInfo:  document.getElementById("imageInfo"),
    areaCount:  document.getElementById("areaCount"),
    statusLine: document.getElementById("statusLine"),
  };
  return _els;
}

export function syncPanelFields() {
  const e = _get();

  if (e.imageInfo) {
    syncImageInfo(e.imageInfo, board, { hint: "No image loaded" });
  }

  if (e.areaCount) {
    const t = String(board.areas.length);
    if (e.areaCount.textContent !== t) e.areaCount.textContent = t;
  }
}
"""