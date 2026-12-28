"""
tbox_panel_bindings.py — buttons, remote actions, remote levels,
pgkitHandleSelect, and pgkitBootSync.

STATE SYNC
==========
The state buttons (Refresh/New/Save/Load/Save to file/Load from file)
are wired by `installStateActions` from `tbox_state.js`.  Their `run`
functions are exposed as remote actions via a thin wrapper.

`pgkitBootSync` is now async: it awaits `refreshFromKrita()` (so the
daemon's shapes are in `board.items`), then awaits `bootFetchState()`
so saved overlays apply on top of a populated board.
"""

GLYPHFORGE_PANEL_BINDINGS_JS = r"""
import {
  board, bringToTop, arrangeGrid, fitAll, groupByFormat,
} from "./tbox_core.js";
import * as _coreModule from "./tbox_core.js";
import { syncItemList, syncDocPicker, exportCanvasJSON, clearCursorReadout } from "./tbox_panel_lists.js";
import { _syncEditor, syncPanelSliders } from "./tbox_panel_fields.js";
import {
  refreshFromKrita, activateItemDocument,
  kritaClient, checkKritaStatus, rebindDocument,
  pushAllToKrita,
} from "./tbox_krita.js";
import {
  installFormatPanelAndFonts, setCoreForFormats,
} from "./tbox_formats.js";
import {
  installStateActions, bootFetchState,
  saveStateAndFlash, loadStateAndFlash, newStateAndFlash,
  refreshStateAndFlash, exportStateAndFlash, importStateAndFlash,
  loadStateFromJsonText,
} from "./tbox_state.js";
import {
  pgkitRegisterAction, pgkitRegisterLevel, pgkitNotifyLocal,
  pgkitNotifyAll,
} from "./pgkit/remote_client.js";
import { flashStatus } from "./pgkit/panel_core.js";
import { installKritaStatusCheck }
  from "./pgruntime/js/daemon_client.js";

/* ==========================================================================
   KRITA STATUS CHECK
   ========================================================================== */

const _kritaCheck = installKritaStatusCheck({
  client:   kritaClient,
  titleOk:  "Kritomatic daemon at localhost:12346",
  titleBad: "Start Krita with the Kritomatic Daemon plugin enabled",
});

/* ==========================================================================
   PUSH TO KRITA
   ========================================================================== */

let _pushing = false;

async function _pushToKritaAction() {
  if (_pushing) return;
  _pushing = true;
  try {
    flashStatus("pushing to Krita…", "");
    const result = await pushAllToKrita();
    flashStatus(result.message, result.success ? "ok" : "bad");
  } catch (e) {
    flashStatus("push failed: " + (e.message || e), "bad");
  } finally {
    _pushing = false;
  }
}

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

function _loadStateFromPayload(payload) {
  if (!payload || typeof payload.board_json !== "string") return;
  return loadStateFromJsonText(payload.board_json, "(remote)");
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
  const pushBtn       = document.getElementById("pushBtn");
  const gridBtn       = document.getElementById("gridBtn");
  const fitBtn        = document.getElementById("fitBtn");
  const resetBtn      = document.getElementById("resetBtn");
  const groupBtn      = document.getElementById("groupBtn");
  const clearBtn      = document.getElementById("clearBtn");
  const exportJsonBtn = document.getElementById("exportJsonBtn");
  const rebindDocBtn  = document.getElementById("rebindDocBtn");
  const docPicker     = document.getElementById("docPicker");

  if (refreshBtn)    refreshBtn.addEventListener("click", refreshFromKrita);
  if (pushBtn)       pushBtn.addEventListener("click", _pushToKritaAction);
  if (gridBtn)       gridBtn.addEventListener("click", _arrangeGridAction);
  if (fitBtn)        fitBtn.addEventListener("click", _fitAction);
  if (resetBtn)      resetBtn.addEventListener("click", _resetViewAction);
  if (groupBtn)      groupBtn.addEventListener("click", _groupByFormatAction);
  if (clearBtn)      clearBtn.addEventListener("click", _clearBoardAction);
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

  setCoreForFormats(_coreModule);
  installFormatPanelAndFonts().catch(e => console.error("[fmt] install:", e));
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

pgkitRegisterAction("action.pushToKrita", {
  label: "Push to Krita",
  scope: "global",
  run: _pushToKritaAction,
  meta: {
    variant: "plain",
    description: "Push all playground edits to Krita: pending text edits plus any card position changes."
  },
});

pgkitRegisterAction("action.rebindDoc", {
  label: "Rebind doc",
  scope: "global",
  run: _rebindDocAction,
  meta: {
    variant: "plain",
    description: "Re-pin Glyphforge to the currently active Krita document.",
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

pgkitRegisterAction("action.addFormatBundleParagraph", {
  label: "Add paragraph format bundle",
  scope: "global",
  run: () => {
    import("./tbox_formats.js").then(m => m.addFormatBundle("paragraph"));
  },
  meta: { variant: "plain" },
});

pgkitRegisterAction("action.addFormatBundleCharacter", {
  label: "Add character format bundle",
  scope: "global",
  run: () => {
    import("./tbox_formats.js").then(m => m.addFormatBundle("character"));
  },
  meta: { variant: "plain" },
});

pgkitRegisterAction("action.saveState", {
  label: "Save state",
  scope: "global",
  run: saveStateAndFlash,
  meta: {
    variant: "plain",
    description: "Write the current state to the default save file.",
  },
});

pgkitRegisterAction("action.loadState", {
  label: "Load state",
  scope: "global",
  run: loadStateAndFlash,
  meta: {
    variant: "plain",
    description: "Read the default save file into the current state.",
  },
});

pgkitRegisterAction("action.newState", {
  label: "New state",
  scope: "global",
  run: newStateAndFlash,
  meta: { variant: "danger" },
});

pgkitRegisterAction("action.refreshState", {
  label: "Refresh state",
  scope: "global",
  run: refreshStateAndFlash,
  meta: { variant: "plain" },
});

pgkitRegisterAction("action.exportState", {
  label: "Export state to file",
  scope: "global",
  run: exportStateAndFlash,
  meta: { variant: "plain" },
});

pgkitRegisterAction("action.importState", {
  label: "Import state from file",
  scope: "global",
  run: importStateAndFlash,
  meta: { variant: "plain" },
});

pgkitRegisterAction("action.loadBoard", {
  label: "Load board (legacy)",
  scope: "global",
  run: _loadStateFromPayload,
  meta: {
    variant: "plain",
    description: "Load a state JSON blob directly. Replaces the "
      + "current state with the supplied JSON.",
    requires: [
      { name: "board_json", kind: "file",
        label: "state JSON", accept: ".json,application/json" },
    ],
  },
});

/* ==========================================================================
   BOOT HOOK — async; awaits refresh then state fetch
   ========================================================================== */

export async function pgkitBootSync() {
  syncPanelSliders();
  syncItemList();
  syncDocPicker();
  _syncEditor();
  _kritaCheck();
  installStateActions();
  await refreshFromKrita();
  await bootFetchState();
}
"""