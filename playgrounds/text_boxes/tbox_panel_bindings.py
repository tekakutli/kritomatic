"""
tbox_panel_bindings.py — buttons, remote actions, remote levels,
pgkitHandleSelect, and pgkitBootSync.

DOCUMENT PICKER
===============
The panel's `<select id="docPicker">` lets the user switch which
document the canvas shows.  Change handler sets
`board.displayedDocumentPath` and re-refreshes.

REBIND DOC
==========
`_rebindDocAction` POSTs `/rebind_document`, sets
`board.displayedDocumentPath` from the response's `active_document`
field if present, then calls `refreshFromKrita()`.
"""

TEXT_BOXES_PANEL_BINDINGS_JS = r"""
import {
  board, bringToTop, arrangeGrid, fitAll, groupByFormat,
} from "./tbox_core.js";
import { syncItemList, syncDocPicker, exportCanvasJSON, clearCursorReadout } from "./tbox_panel_lists.js";
import { _syncEditor, syncPanelSliders } from "./tbox_panel_fields.js";
import {
  refreshFromKrita, activateItemDocument,
  kritaClient, checkKritaStatus, rebindDocument,
} from "./tbox_krita.js";
import {
  saveBoardJSON, promptLoadBoard, loadBoardFromText,
} from "./tbox_scene.js";
import {
  pgkitRegisterAction, pgkitRegisterLevel, pgkitNotifyLocal,
  pgkitNotifyAll,
} from "./pgkit/remote_client.js";
import { flashStatus } from "./pgkit/panel_core.js";
import { installKritaStatusCheck }
  from "./pgruntime/js/daemon_client.js";

/* ==========================================================================
   KRITA STATUS CHECK — shared factory
   ========================================================================== */

const _kritaCheck = installKritaStatusCheck({
  client:   kritaClient,
  titleOk:  "Kritomatic daemon at localhost:12346",
  titleBad: "Start Krita with the Kritomatic Daemon plugin enabled",
});

/* ==========================================================================
   REBIND DOC
   ========================================================================== */

async function _rebindDocAction() {
  flashStatus("rebinding target document…", "");
  const data = await rebindDocument();
  if (!data || !data.success) {
    flashStatus("rebind failed: " + ((data && data.message) || "unknown"), "bad");
    return;
  }
  if (data.active_document) {
    board.displayedDocumentPath = data.active_document;
  }
  flashStatus(data.message || "rebound", "ok");
  await refreshFromKrita();
}

/* ==========================================================================
   HELPERS
   ========================================================================== */

function _arrangeGridAction() {
  arrangeGrid();
  import("./tbox_dispatch.js").then(m => m.draw()).catch(() => {});
  flashStatus("arranged " + board.items.length + " card(s)", "ok");
}

function _fitAction() {
  board._autoFitDone = true;
  fitAll();
}

function _resetViewAction() {
  board._autoFitDone = true;
  fitAll();
}

function _groupByFormatAction() {
  groupByFormat();
  import("./tbox_dispatch.js").then(m => m.draw()).catch(() => {});
  flashStatus("grouped by format", "ok");
}

function _clearBoardAction() {
  if (board.items.length === 0) return;
  board.items = [];
  board.selectedIdx = -1;
  board._scaleUserSet = false;
  board._autoFitDone  = false;
  syncItemList();
  _syncEditor();
  clearCursorReadout();
  import("./tbox_dispatch.js").then(m => m.draw()).catch(() => {});
  flashStatus("board cleared", "ok");
}

function _activateSelectedAction() {
  const idx = board.selectedIdx;
  const it = (idx >= 0 && idx < board.items.length) ? board.items[idx] : null;
  if (!it) { flashStatus("no card selected", "warn"); return; }
  flashStatus("activating " + (it.documentName || "document"), "ok");
  return activateItemDocument(it);
}

function _activateItemByTarget(payload) {
  if (!payload || !payload.target) return;
  const name = payload.target.name || "";
  const prefix = "item.";
  if (!name.startsWith(prefix)) return;
  const idx = parseInt(name.slice(prefix.length), 10);
  if (!(idx >= 0 && idx < board.items.length)) return;
  return activateItemDocument(board.items[idx]);
}

function _deleteItemByTarget(payload) {
  if (!payload || !payload.target) return;
  const name = payload.target.name || "";
  const prefix = "item.";
  if (!name.startsWith(prefix)) return;
  const idx = parseInt(name.slice(prefix.length), 10);
  if (!(idx >= 0 && idx < board.items.length)) return;
  board.items.splice(idx, 1);
  if (board.selectedIdx === idx) board.selectedIdx = -1;
  else if (board.selectedIdx > idx) board.selectedIdx -= 1;
  syncItemList();
  _syncEditor();
  import("./tbox_dispatch.js").then(m => m.draw()).catch(() => {});
}

function _loadBoardFromPayload(payload) {
  if (!payload || typeof payload.board_json !== "string") return;
  return loadBoardFromText(payload.board_json);
}

/* ==========================================================================
   REMOTE LEVELS
   ========================================================================== */

pgkitRegisterLevel("items", {
  label: "Items",
  items: () => board.items.map((it, i) => ({
    name:  "item." + i,
    label: (it.layerName || "?") + " \u00b7 " + (it.text || "").slice(0, 40),
    extra: { documentName: it.documentName, layerName: it.layerName },
  })),
  selected: () => board.selectedIdx >= 0 ? "item." + board.selectedIdx : null,
  parent:   () => null,
});

/* ==========================================================================
   SELECT HANDLER
   ========================================================================== */

export function pgkitHandleSelect(level, name) {
  if (typeof name !== "string") return false;

  if (level === "items") {
    const prefix = "item.";
    if (!name.startsWith(prefix)) return false;
    const idx = parseInt(name.slice(prefix.length), 10);
    if (!(idx >= 0 && idx < board.items.length)) return false;
    board.selectedIdx = idx;
    bringToTop(idx);
    syncItemList();
    _syncEditor();
    import("./tbox_dispatch.js").then(m => m.draw()).catch(() => {});
    return true;
  }

  return false;
}

/* ==========================================================================
   BUTTON BINDINGS
   ========================================================================== */

export function installPanelBindings() {
  const refreshBtn    = document.getElementById("refreshBtn");
  const gridBtn       = document.getElementById("gridBtn");
  const fitBtn        = document.getElementById("fitBtn");
  const resetBtn      = document.getElementById("resetBtn");
  const groupBtn      = document.getElementById("groupBtn");
  const clearBtn      = document.getElementById("clearBtn");
  const saveBtn       = document.getElementById("saveSceneBtn");
  const loadBtn       = document.getElementById("loadSceneBtn");
  const exportJsonBtn = document.getElementById("exportJsonBtn");
  const rebindDocBtn  = document.getElementById("rebindDocBtn");
  const docPicker     = document.getElementById("docPicker");

  if (refreshBtn)    refreshBtn.addEventListener("click", refreshFromKrita);
  if (gridBtn)       gridBtn.addEventListener("click", _arrangeGridAction);
  if (fitBtn)        fitBtn.addEventListener("click", _fitAction);
  if (resetBtn)      resetBtn.addEventListener("click", _resetViewAction);
  if (groupBtn)      groupBtn.addEventListener("click", _groupByFormatAction);
  if (clearBtn)      clearBtn.addEventListener("click", _clearBoardAction);
  if (saveBtn)       saveBtn.addEventListener("click", saveBoardJSON);
  if (loadBtn)       loadBtn.addEventListener("click", () => promptLoadBoard());
  if (exportJsonBtn) exportJsonBtn.addEventListener("click", exportCanvasJSON);
  if (rebindDocBtn)  rebindDocBtn.addEventListener("click", _rebindDocAction);

  if (docPicker) {
    docPicker.addEventListener("change", () => {
      const v = docPicker.value;
      if (!v) return;
      board.displayedDocumentPath = v;
      refreshFromKrita();
    });
  }
}

/* ==========================================================================
   ACTIONS
   ========================================================================== */

pgkitRegisterAction("action.refreshFromKrita", {
  label: "Refresh from Krita",
  scope: "global",
  run: refreshFromKrita,
  meta: { variant: "plain" },
});

pgkitRegisterAction("action.rebindDoc", {
  label: "Rebind doc",
  scope: "global",
  run: _rebindDocAction,
  meta: {
    variant: "plain",
    description: "Re-pin text_boxes to the currently active Krita document.",
  },
});

pgkitRegisterAction("action.checkKrita", {
  label: "Check Krita",
  scope: "global",
  run: _kritaCheck,
  meta: { variant: "plain" },
});

pgkitRegisterAction("action.arrangeGrid", {
  label: "Arrange grid", scope: "global", run: _arrangeGridAction, meta: { variant: "plain" },
});

pgkitRegisterAction("action.fit", {
  label: "Fit", scope: "global", run: _fitAction, meta: { variant: "plain" },
});

pgkitRegisterAction("action.resetView", {
  label: "Reset view", scope: "global", run: _resetViewAction, meta: { variant: "plain" },
});

pgkitRegisterAction("action.groupByFormat", {
  label: "Group by format", scope: "global", run: _groupByFormatAction, meta: { variant: "plain" },
});

pgkitRegisterAction("action.exportCanvasJSON", {
  label: "Export canvas JSON", scope: "global", run: exportCanvasJSON, meta: { variant: "plain" },
});

pgkitRegisterAction("action.saveBoard", {
  label: "Save board", scope: "global", run: saveBoardJSON, meta: { variant: "plain" },
});

pgkitRegisterAction("action.loadBoard", {
  label: "Load board",
  scope: "global",
  run: _loadBoardFromPayload,
  meta: {
    variant: "plain",
    requires: [
      { name: "board_json", kind: "file", label: "board JSON", accept: ".json,application/json" },
    ],
  },
});

pgkitRegisterAction("action.clearBoard", {
  label: "Clear board", scope: "global", run: _clearBoardAction, meta: { variant: "danger" },
});

pgkitRegisterAction("action.activateSelected", {
  label: "Activate selected", scope: "selection", level: "items",
  run: _activateSelectedAction, meta: { variant: "plain" },
});

pgkitRegisterAction("action.activateItem", {
  label: "Open", scope: "row", level: "items",
  appliesTo: () => true, run: _activateItemByTarget, meta: { variant: "primary" },
});

pgkitRegisterAction("action.deleteItem", {
  label: "\u00d7", scope: "row", level: "items",
  appliesTo: () => true, run: _deleteItemByTarget, meta: { variant: "danger" },
});

/* ==========================================================================
   BOOT HOOK
   ========================================================================== */

export function pgkitBootSync() {
  syncPanelSliders();
  syncItemList();
  syncDocPicker();
  _syncEditor();
  _kritaCheck();
  refreshFromKrita();
}
"""