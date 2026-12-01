"""Per-frame panel sync: image info, mask count, mask-from-rect
enablement, context-rectangle checkbox and hint visibility, sync
status line.

Image info goes through `syncImageInfo` from pgruntime.

The sync status line is inpaint-specific — it reflects the state of
`pg_sync.js`'s tracker fields (`board.syncing`, `board.syncError`,
`board.lastSync`).  Everything equality-guarded as before.
"""

PANEL_FIELDS_JS = r"""
import { board, view } from "./pg_state.js";
import { syncImageInfo } from "./pgruntime/js/panel_fields.js";

let _els = null;

function _get() {
  if (_els) return _els;
  _els = {
    imageInfo:       document.getElementById("imageInfo"),
    maskCount:       document.getElementById("maskCount"),
    statusLine:      document.getElementById("statusLine"),
    inpaintEnabled:  document.getElementById("inpaintEnabled"),
    inpaintRectHint: document.getElementById("inpaintRectHint"),
    kritaImportMasksBtn: document.getElementById("kritaImportMasksBtn"),
    maskFromRectBtn: document.getElementById("maskFromRectBtn"),
  };
  return _els;
}

function _fmtTime(ts) {
  try {
    return new Date(ts).toTimeString().slice(0, 8);
  } catch (_) {
    return "\u2014";
  }
}

export function syncPanelFields() {
  const e = _get();

  if (e.imageInfo) {
    syncImageInfo(e.imageInfo, board, {
      hint: "No image loaded \u2014 load a workflow in the docker to pull @thecanvas",
    });
  }

  if (e.maskCount) {
    const t = board.selectedMaskIndices.length
            + " / " + board.masks.length;
    if (e.maskCount.textContent !== t) e.maskCount.textContent = t;
  }

  if (e.inpaintEnabled && document.activeElement !== e.inpaintEnabled) {
    e.inpaintEnabled.checked = !!board.inpaintEnabled;
  }
  if (e.inpaintRectHint) {
    const want = board.inpaintEnabled ? "block" : "none";
    if (e.inpaintRectHint.style.display !== want) {
      e.inpaintRectHint.style.display = want;
    }
  }

  if (e.statusLine) {
    let text, cls = "";
    if (board.syncing) {
      text = "syncing\u2026"; cls = "ok";
    } else if (board.syncError) {
      text = "sync failed: " + board.syncError; cls = "bad";
    } else if (board.lastSync) {
      const maskLabel = board.selectedMaskIndices.length === 1
        ? String(board.selectedMaskIndices[0] + 1)
        : (board.selectedMaskIndices.length > 1
           ? board.selectedMaskIndices.length + " selected"
           : "none");
      const ctxLabel = board.inpaintEnabled ? "on" : "off";
      const rot = (view.rotation || 0).toFixed(1);
      text = "synced " + _fmtTime(board.lastSync)
           + " \u00b7 rotation " + rot + "\u00b0"
           + " \u00b7 mask " + maskLabel
           + " \u00b7 context " + ctxLabel;
      cls = "ok";
    } else if (!board.imageHash) {
      text = "idle"; cls = "";
    } else if (board.selectedMaskIndices.length === 0) {
      text = "No mask selected \u00b7 inpaints the whole context rect"; cls = "warn";
    } else {
      text = "not yet synced"; cls = "warn";
    }
    if (e.statusLine.textContent !== text) e.statusLine.textContent = text;
    e.statusLine.className = cls;
  }

  const busy = board.syncing;

  const hasRect = !!(board.inpaintContext
                     && board.inpaintContext.w > 0
                     && board.inpaintContext.h > 0);
  if (e.maskFromRectBtn) {
    e.maskFromRectBtn.disabled =
      !board.imageHash || !board.inpaintEnabled || !hasRect || busy;
    if (!board.imageHash)          e.maskFromRectBtn.title = "Load an image first";
    else if (!board.inpaintEnabled) e.maskFromRectBtn.title = "Enable the context rectangle first";
    else if (!hasRect)              e.maskFromRectBtn.title = "Draw the context rectangle first";
    else                            e.maskFromRectBtn.title = "Create a new mask from the current context rectangle.";
  }

  if (e.kritaImportMasksBtn) e.kritaImportMasksBtn.disabled = busy;

  if (e.inpaintEnabled) e.inpaintEnabled.disabled = busy;
}
"""