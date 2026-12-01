"""Per-frame panel sync: image info, points count, region status,
button enablement, mask count.

Called once per frame from `pg_dispatch.draw()`.  Every DOM write is
guarded against the current DOM value so a steady-state frame touches
nothing.

The imageInfo block delegates to `syncImageInfo` from pgruntime (which
guards internally).  Everything else — pointsInfo, regionStatus,
button states, maskCount — is segment-specific and stays local.

POINT-COUNT LOOP
================
`pointsInfo` used to compute its positive / negative counts with two
`.filter()` calls per frame.  Each `.filter()` allocates a fresh array
even though only the length is used.  At 60 fps with auto-run active
and points accumulating, that was a non-trivial amount of garbage.  A
single loop over the array keeps the per-frame cost at zero
allocations.  Behaviour is identical: same counts, same string.
"""

PANEL_FIELDS_JS = r"""
import { board } from "./pg_state.js";
import { selectedMask, selectedMaskIdx } from "./pg_masks.js";
import { syncImageInfo } from "./pgruntime/js/panel_fields.js";

let _els = null;

function _get() {
  if (_els) return _els;
  _els = {
    imageInfo:      document.getElementById("imageInfo"),
    pointsInfo:     document.getElementById("pointsInfo"),
    pointsLabel:    document.getElementById("pointsLabel"),
    maskPromptRow:  document.getElementById("maskPromptRow"),
    maskPromptEl:   document.getElementById("maskPromptText"),
    regionSizeEl:   document.getElementById("regionSize"),
    regionSizeRow:  document.getElementById("regionSizeRow"),
    regionStatus:   document.getElementById("regionStatus"),
    clearRegionBtn: document.getElementById("clearRegionBtn"),
    regionToolBrushBtn:    document.getElementById("regionToolBrushBtn"),
    regionToolLassoBtn:    document.getElementById("regionToolLassoBtn"),
    regionToolFreehandBtn: document.getElementById("regionToolFreehandBtn"),
    maskCount:      document.getElementById("maskCount"),
    statusLine:     document.getElementById("statusLine"),
    runBtn:         document.getElementById("runBtn"),
    segAllBtn:      document.getElementById("segmentAllBtn"),
    cancelBtn:      document.getElementById("cancelBtn"),
    undoBtn:        document.getElementById("undoBtn"),
    redoBtn:        document.getElementById("redoBtn"),
    clearPointsBtn: document.getElementById("clearPointsBtn"),
    exportBtn:      document.getElementById("exportBtn"),
    exportCombBtn:  document.getElementById("exportCombinedBtn"),
    kritaStatus:    document.getElementById("kritaStatus"),
    kritaImportMasksBtn: document.getElementById("kritaImportMasksBtn"),
    kritaSelBtn:    document.getElementById("kritaSelectionBtn"),
    kritaTransBtn:  document.getElementById("kritaTransparencyBtn"),
    kritaExtractNewBtn: document.getElementById("kritaExtractNewLayerBtn"),
    kritaExtractDupBtn: document.getElementById("kritaExtractDuplicateBtn"),
    refreshCanvasBtn:   document.getElementById("refreshCanvasBtn"),
    rebindDocBtn:       document.getElementById("rebindDocBtn"),
  };
  return _els;
}

export function syncPanelFields() {
  const e = _get();

  if (e.imageInfo) {
    syncImageInfo(e.imageInfo, board, {
      hint: "No image loaded \u2014 load a workflow in the docker to pull @thesegment",
    });
  }

  const selIdx = selectedMaskIdx();
  const m = selIdx >= 0 ? board.masks[selIdx] : null;

  if (e.pointsLabel) {
    const label = m
      ? "Mask " + (selIdx + 1) + " points"
      : "Staging points";
    if (e.pointsLabel.textContent !== label) e.pointsLabel.textContent = label;
  }

  if (e.pointsInfo) {
    /* Single loop, no per-frame allocation.  See module docstring,
       POINT-COUNT LOOP. */
    const pts = m ? m.points : board.stagingPoints;
    let p = 0, n = 0;
    for (let i = 0; i < pts.length; i++) {
      if (pts[i].isPositive) p++; else n++;
    }
    const text = p + " positive \u00b7 " + n + " negative";
    if (e.pointsInfo.textContent !== text) e.pointsInfo.textContent = text;
  }

  if (e.maskPromptRow) {
    const show = m && board.refineModel === 'sam3';
    e.maskPromptRow.style.display = show ? "" : "none";
    if (show && e.maskPromptEl && document.activeElement !== e.maskPromptEl) {
      const v = m.textPrompt || "";
      if (e.maskPromptEl.value !== v) e.maskPromptEl.value = v;
    }
  }

  if (e.regionSizeRow) {
    e.regionSizeRow.style.display =
      (board.regionMode && board.regionTool === 'brush') ? "" : "none";
  }

  if (e.regionStatus) {
    let text;
    if (!m) text = "select a mask";
    else if (board.freehandActive) {
      text = "freehand \u2014 " + board.freehandPoints.length + " pts";
    } else if (board.lassoPoints.length > 0) {
      text = "lasso drafting \u2014 " + board.lassoPoints.length + " vertex/vertices";
    } else if (board.regionStrokeActive) {
      text = "painting\u2026";
    } else if (m.regionCanvas) {
      text = "region active \u2014 refine is constrained";
    } else {
      text = "no region \u2014 refine is unconstrained";
    }
    if (e.regionStatus.textContent !== text) e.regionStatus.textContent = text;
  }

  if (e.regionSizeEl) e.regionSizeEl.disabled = !m || !board.regionMode;

  const canEditRegion = !!m;
  if (e.regionToolBrushBtn) {
    e.regionToolBrushBtn.disabled = !canEditRegion;
    e.regionToolBrushBtn.classList.toggle(
      "active", !!board.regionMode && board.regionTool === 'brush');
  }
  if (e.regionToolLassoBtn) {
    e.regionToolLassoBtn.disabled = !canEditRegion;
    e.regionToolLassoBtn.classList.toggle(
      "active", !!board.regionMode && board.regionTool === 'lasso');
  }
  if (e.regionToolFreehandBtn) {
    e.regionToolFreehandBtn.disabled = !canEditRegion;
    e.regionToolFreehandBtn.classList.toggle(
      "active", !!board.regionMode && board.regionTool === 'freehand');
  }

  if (e.clearRegionBtn) e.clearRegionBtn.disabled = !m || !m.regionCanvas;

  if (e.maskCount) {
    const t = board.selectedMaskIndices.length
            + " / " + board.masks.length;
    if (e.maskCount.textContent !== t) e.maskCount.textContent = t;
  }

  if (e.statusLine) {
    const flags = [];
    if (board.autoRun)    flags.push("auto-run");
    if (board.regionMode) flags.push("region:" + board.regionTool);
    if (board.regionMode && board.regionSubtract) flags.push("subtract");
    const suffix = flags.length ? " \u00b7 " + flags.join(" \u00b7 ") : "";
    let text, cls = "";
    if (board.running) {
      text = "running\u2026" + suffix; cls = "ok";
    } else if (board.lastTiming != null) {
      text = "last: " + board.lastTiming.toFixed(2) + "s" + suffix;
      cls = "ok";
    } else {
      text = "idle" + suffix;
    }
    if (e.statusLine.textContent !== text) e.statusLine.textContent = text;
    e.statusLine.className = cls;
  }

  const busy = board.running;
  const hasImage = !!board.imageHash;
  const selCount = board.selectedMaskIndices.length;
  const canRefine = hasImage && !busy && selCount === 1;
  const canSegmentAll = hasImage && !busy;
  const canUndo = board.opLog.length > 0 && !busy;
  const canRedo = board.redoLog.length > 0 && !busy;
  const hasMasks = selCount > 0;

  if (e.runBtn) {
    e.runBtn.textContent = busy ? "Refining\u2026" : "Refine";
    e.runBtn.classList.toggle("busy", busy);
    e.runBtn.disabled = !canRefine;
    e.runBtn.title = selCount === 0
      ? "Select a mask to refine, or use Segment All"
      : (selCount > 1
          ? "Select a single mask to refine"
          : "Refine mask #" + (selIdx + 1)
            + " via " + board.refineModel.toUpperCase()
            + (m && m.regionCanvas ? " (region-constrained)" : ""));
  }
  if (e.segAllBtn) {
    e.segAllBtn.textContent = busy ? "Running\u2026" : "SEGMENT";
    e.segAllBtn.classList.toggle("busy", busy);
    e.segAllBtn.disabled = !canSegmentAll;
  }
  if (e.cancelBtn)     e.cancelBtn.disabled = !busy;
  if (e.undoBtn) {
    e.undoBtn.disabled = !canUndo;
    e.undoBtn.textContent = board.opLog.length > 0
      ? "Undo (" + board.opLog.length + ")"
      : "Undo";
  }
  if (e.redoBtn) {
    e.redoBtn.disabled = !canRedo;
    e.redoBtn.textContent = board.redoLog.length > 0
      ? "Redo (" + board.redoLog.length + ")"
      : "Redo";
  }
  if (e.clearPointsBtn) {
    const hasActivePoints = m
      ? m.points.length > 0
      : board.stagingPoints.length > 0;
    e.clearPointsBtn.disabled = !hasActivePoints;
  }
  if (e.exportBtn)     e.exportBtn.disabled = !hasMasks;
  if (e.exportCombBtn) e.exportCombBtn.disabled = !hasMasks;

  if (e.kritaImportMasksBtn) e.kritaImportMasksBtn.disabled = busy;
  if (e.kritaSelBtn)    e.kritaSelBtn.disabled    = !hasMasks;
  if (e.kritaTransBtn)  e.kritaTransBtn.disabled  = !hasMasks;
  if (e.kritaExtractNewBtn) e.kritaExtractNewBtn.disabled = !hasMasks;
  if (e.kritaExtractDupBtn) e.kritaExtractDupBtn.disabled = !hasMasks;

  if (e.refreshCanvasBtn) e.refreshCanvasBtn.disabled = busy;
  if (e.rebindDocBtn)     e.rebindDocBtn.disabled     = busy;
}
"""