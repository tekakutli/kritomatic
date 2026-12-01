"""Per-frame panel sync: image info, context-rectangle checkbox,
and the status line.

`syncImageInfo` (pgruntime shared factory) produces the standard
`W × H [hash…]` text.  rmbg's boundary-tight case — where the
displayed image is cropped tighter than the full source — needs a
different string (`Content W × H (of W×H)`), so it stays local and
the shared primitive is used only for the non-tight case.  Per §6
Step 5 of the Category 2 handoff, this is the intended shape: use
the shared primitive for the standard branch, override only the
playground-specific branch.

NO MASK STACK — mask-count and mask-import enablement are gone."""

PANEL_FIELDS_JS = r"""
import { board } from "./pg_state.js";
import { syncImageInfo } from "./pgruntime/js/panel_fields.js";

let _els = null;

function _get() {
  if (_els) return _els;
  _els = {
    imageInfo:      document.getElementById("imageInfo"),
    statusLine:     document.getElementById("statusLine"),
    contextEnabled: document.getElementById("contextEnabled"),
    contextHint:    document.getElementById("contextHint"),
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

function _boundaryIsTight() {
  return board.imageHash
    && (board.boundary.w !== board.fullImageWidth
        || board.boundary.h !== board.fullImageHeight);
}

export function syncPanelFields() {
  const e = _get();

  if (e.imageInfo) {
    if (!_boundaryIsTight()) {
      // Standard case: image dims == full-source dims, no crop.
      // Use the shared factory — same string every other playground
      // produces.
      syncImageInfo(e.imageInfo, board, {
        hint: "No image loaded \u2014 load a workflow in the docker to pull @thecanvas",
      });
    } else {
      // Boundary-tight: rmbg-specific "Content W×H (of W×H)" string.
      const text =
        "Content " + board.boundary.w + " \u00d7 " + board.boundary.h
        + "   (of " + board.fullImageWidth + " \u00d7 " + board.fullImageHeight + ")"
        + "   [" + board.imageHash.slice(0, 8) + "\u2026]";
      if (e.imageInfo.textContent !== text) e.imageInfo.textContent = text;
    }
  }

  if (e.contextEnabled && document.activeElement !== e.contextEnabled) {
    e.contextEnabled.checked = !!board.contextEnabled;
  }
  if (e.contextHint) {
    const want = board.contextEnabled ? "block" : "none";
    if (e.contextHint.style.display !== want) {
      e.contextHint.style.display = want;
    }
  }

  if (e.statusLine) {
    let text, cls = "";
    if (board.syncing) {
      text = "syncing\u2026"; cls = "ok";
    } else if (board.syncError) {
      text = "sync failed: " + board.syncError; cls = "bad";
    } else if (board.lastSync) {
      const ctxLabel = board.contextEnabled ? "on" : "off";
      text = "synced " + _fmtTime(board.lastSync)
           + " \u00b7 context " + ctxLabel;
      cls = "ok";
    } else if (!board.imageHash) {
      text = "idle"; cls = "";
    } else {
      text = "not yet synced"; cls = "warn";
    }
    if (e.statusLine.textContent !== text) e.statusLine.textContent = text;
    e.statusLine.className = cls;
  }

  if (e.contextEnabled) e.contextEnabled.disabled = board.syncing;
}
"""