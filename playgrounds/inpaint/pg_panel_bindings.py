"""Panel button handlers, pgkit actions, mask list levels, boot sync.

Daemon-facing actions use `makeKritaClient` (URL overrides for
inpaint's `/krita/*` prefix).  Krita status goes through
`installKritaStatusCheck` from pgruntime with an `onStatus` hook for
the console mirror.

The `_kritaMarkReachable` / `_kritaMarkUnreachable` local helpers
survive for `_kritaImportMasksAction`'s post-import status updates
(the import action wants to show a specific error message from the
import response, not a generic "not reachable" from a re-check).
`_kritaCheck()` is the canonical status update — it's what the button
and boot both call, and what the import action calls *after* the
local helper for the specific-message case has run.
"""

PANEL_BINDINGS_JS = r"""
import { board, view, _applyRotation,
         _scheduleDraw, _scheduleDrawView } from "./pg_state.js";
import {
  addMaskFromB64,
  selectedMaskIdx,
  replaceMaskSelection,
} from "./pg_masks.js";
import { buildMaskFromContextRectB64 } from "./pg_inpaint.js";
import { syncMaskList } from "./pg_panel_lists.js";
import { syncPanelFields } from "./pg_panel_fields.js";
import { scheduleSync, syncNow, setBootSyncGate } from "./pg_sync.js";
import { fetchStatus } from "./pg_comfy_client.js";
import {
  makeKritaClient, installKritaStatusCheck,
} from "./pgruntime/js/daemon_client.js";
import {
  importKritaMasks,
} from "./pg_krita_client.js";
import {
  resolveCanvasSpec, fetchAndSetCanvas,
  applyPushedCanvas, applyPastedCanvas,
} from "./pg_autosync.js";
import {
  pgkitRegisterAction, pgkitRegisterLevel, pgkitRegisterField,
  pgkitNotifyAll,
} from "./pgkit/remote_client.js";
import { flashStatus } from "./pgkit/panel_core.js";
import { fetchActiveState } from "./pg_krita_client.js";

/* ============================================================
   Krita client + status check
   ============================================================ */

const _kritaClient = makeKritaClient({
  krita_status:   "/krita/status",
  active_state:   "/comfy/active_state",
  resource_image: "/krita/resource_image",
  import_image:   "/krita/import",
});

const _kritaCheck = installKritaStatusCheck({
  client: _kritaClient,
  statusId: "kritaStatus",
  onStatus: (reachable, res) => {
    if (!reachable) {
      try {
        console.error("[inpaint] krita:", res.message || "not reachable");
      } catch (_) {}
    }
  },
});

/* Local helpers used only by `_kritaImportMasksAction` when the
   import response carries a specific error worth surfacing. */

function _kritaMarkReachable() {
  const el = document.getElementById("kritaStatus");
  if (!el) return;
  el.textContent = "\u2713 reachable";
  el.className = "ok";
  el.title = "Kritomatic daemon at localhost:12346";
}

function _kritaMarkUnreachable(reason) {
  const el = document.getElementById("kritaStatus");
  if (!el) return;
  el.textContent = "\u2717 " + (reason || "not reachable");
  el.className = "bad";
  el.title = "Start Krita with the Kritomatic Daemon plugin enabled";
  try {
    console.error("[inpaint] krita:", reason || "not reachable");
  } catch (_) {}
}

/* ============================================================
   Manual @thecanvas refresh
   ============================================================ */

async function _refreshCanvasAction() {
  flashStatus("refreshing @thecanvas\u2026", "");
  let state;
  try {
    state = await fetchActiveState();
  } catch (e) {
    flashStatus("@thecanvas refresh failed: " + e.message, "bad");
    return;
  }
  if (!state || !state.success) {
    flashStatus(
      "@thecanvas refresh failed: "
        + ((state && state.message) || "no active state"),
      "bad",
    );
    return;
  }
  const spec = resolveCanvasSpec(state.data || null);
  if (!spec) {
    flashStatus(
      "@thecanvas spec not set \u2014 pick a source in the docker",
      "warn",
    );
    return;
  }
  await fetchAndSetCanvas(spec);
}

/* ============================================================
   Rebind target document
   ============================================================ */

async function _rebindDocAction() {
  flashStatus("rebinding target document\u2026", "");
  try {
    const res = await fetch("/rebind_document", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    const data = await res.json();
    if (!data.success) {
      flashStatus(
        "rebind failed: " + (data.message || "unknown"),
        "bad",
      );
      return;
    }
    flashStatus(data.message || "rebound", "ok");
    await _refreshCanvasAction();
  } catch (e) {
    flashStatus("rebind failed: " + e.message, "bad");
  }
}

/* ============================================================
   Mask from context rectangle
   ============================================================ */

function _maskFromRectAction() {
  if (!board.imageHash) {
    flashStatus("Load an image first", "warn");
    return;
  }
  if (!board.inpaintEnabled) {
    flashStatus("Enable the context rectangle first", "warn");
    return;
  }
  const c = board.inpaintContext;
  if (!c || c.w <= 0 || c.h <= 0) {
    flashStatus("Draw the context rectangle first", "warn");
    return;
  }

  const b64 = buildMaskFromContextRectB64();
  if (!b64) {
    flashStatus("Could not build mask", "bad");
    return;
  }

  const idx = addMaskFromB64(b64);
  board.selectedMaskIndices = [idx];

  flashStatus("created mask " + (idx + 1) + " from context rectangle", "ok");
  syncMaskList();
  syncPanelFields();
  pgkitNotifyAll();
  scheduleSync();
  import("./pg_dispatch.js").then(m => m.draw()).catch(() => {});
}

/* ============================================================
   Shared-selection hydration
   ============================================================ */

async function _hydrateSharedSelection() {
  if (board.masks.length > 0) return;

  let state;
  try {
    state = await fetchActiveState();
  } catch (_) {
    return;
  }
  if (!state || !state.success) return;
  const data = state.data || {};
  const cfg = data.config;
  if (!cfg || typeof cfg !== "object") return;
  const resources = cfg.resources || {};
  const spec = resources["@theselection"];
  if (!spec || typeof spec !== "object") return;
  if (spec.source !== "layer") return;
  const layerName = spec.layer_name;
  if (!layerName) return;

  let res;
  try {
    res = await importKritaMasks({ layerNames: [layerName] });
  } catch (_) {
    return;
  }
  if (!res || !res.success) return;
  const masks = res.masks || [];
  if (masks.length === 0) return;

  const addedIndices = [];
  for (const m of masks) {
    if (m && m.mask_b64) addedIndices.push(addMaskFromB64(m.mask_b64));
  }
  if (addedIndices.length === 0) return;

  board.selectedMaskIndices = [addedIndices[0]];

  syncMaskList();
  syncPanelFields();
  pgkitNotifyAll();
  import("./pg_dispatch.js").then(m => m.draw()).catch(() => {});
  flashStatus(
    "mask hydrated from @theselection ("
      + addedIndices.length + " layer(s))",
    ""
  );
}

/* ============================================================
   Status checks
   ============================================================ */

async function _checkStatusAction() {
  const s = await fetchStatus();
  if (!s.reachable) {
    flashStatus("ComfyUI unreachable: " + (s.message || ""), "bad");
    return;
  }
  flashStatus("ComfyUI \u2713", "ok");
}

/* ============================================================
   Import masks from Krita
   ============================================================ */

async function _kritaImportMasksAction() {
  flashStatus("importing masks from Krita\u2026", "");
  try {
    const res = await importKritaMasks({ preferSelectionMaskChildren: true });
    if (!res.success) {
      flashStatus("import failed: " + (res.message || "unknown"), "bad");
      if (/unreachable|connect|refused|timeout/i.test(res.message || "")) {
        _kritaMarkUnreachable(res.message);
      }
      return;
    }

    const masks = res.masks || [];
    const skipped = res.skipped || [];
    const selectionPath = res.selection_path || "unknown";

    if (masks.length === 0) {
      const reason = skipped.length
        ? " (" + skipped.map(s => s.name + ": " + s.reason).join("; ") + ")"
        : "";
      flashStatus("no masks to import" + reason, "warn");
      _kritaMarkReachable();
      return;
    }

    let dimWarn = "";
    if (board.imageWidth && board.imageHeight) {
      const mism = masks.find(m =>
        m.width !== board.imageWidth || m.height !== board.imageHeight);
      if (mism) {
        dimWarn = " \u2014 mask '" + mism.name + "' is "
                  + mism.width + "\u00d7" + mism.height
                  + ", image is "
                  + board.imageWidth + "\u00d7" + board.imageHeight
                  + " (will scale)";
      }
    }

    const startIdx = board.masks.length;
    for (const m of masks) {
      addMaskFromB64(m.mask_b64);
    }
    board.selectedMaskIndices = masks.map((_, i) => startIdx + i);

    const skippedMsg = skipped.length
      ? " (" + skipped.length + " skipped)"
      : "";
    const multiMsg = (selectionPath === "active_only" && masks.length === 1)
      ? " (active layer only; multi-select unavailable)"
      : "";
    flashStatus(
      "imported " + masks.length + " mask(s)" + skippedMsg + multiMsg + dimWarn,
      dimWarn || multiMsg ? "warn" : "ok"
    );
    _kritaMarkReachable();

    syncMaskList();
    syncPanelFields();
    pgkitNotifyAll();
    scheduleSync();
    import("./pg_dispatch.js").then(m => m.draw()).catch(() => {});
  } catch (e) {
    flashStatus("import failed: " + e.message, "bad");
  }
}

/* ============================================================
   Push-channel field registration (Slices D + E)
   ============================================================ */

function _registerCanvasPushedField() {
  pgkitRegisterField("canvas.pushed", {
    get: () => board.imageHash ? { hash: board.imageHash } : null,
    set: (v) => applyPushedCanvas(v),
    meta: { kind: "object", visible: false },
  });
  pgkitRegisterField("paste.applied", {
    get: () => null,
    set: (v) => applyPastedCanvas(v),
    meta: { kind: "object", visible: false },
  });
}

/* ============================================================
   Install buttons
   ============================================================ */

export function installPanelBindings() {
  _registerCanvasPushedField();

  const el = {};
  const ids = [
    "kritaImportMasksBtn",
    "rebindDocBtn",
    "maskFromRectBtn",
    "refreshCanvasBtn",
  ];
  for (const id of ids) el[id] = document.getElementById(id);

  if (el.kritaImportMasksBtn) el.kritaImportMasksBtn.addEventListener("click", _kritaImportMasksAction);
  if (el.rebindDocBtn)   el.rebindDocBtn.addEventListener("click", _rebindDocAction);
  if (el.maskFromRectBtn) el.maskFromRectBtn.addEventListener("click", _maskFromRectAction);
  if (el.refreshCanvasBtn) el.refreshCanvasBtn.addEventListener("click", _refreshCanvasAction);

  // Krita status check button is wired by installKritaStatusCheck().

  const statusEl = document.getElementById("statusLine");
  if (statusEl) {
    statusEl.style.cursor = "pointer";
    statusEl.title = "Click to re-check ComfyUI";
    statusEl.addEventListener("click", _checkStatusAction);
  }
}

/* ============================================================
   Actions
   ============================================================ */

pgkitRegisterAction("action.refreshCanvas", {
  label: "Refresh @thecanvas", scope: "global", run: _refreshCanvasAction,
  meta: { variant: "plain",
          description: "Re-fetch the current @thecanvas from Krita." },
});
pgkitRegisterAction("action.rebindDoc", {
  label: "Rebind doc", scope: "global", run: _rebindDocAction,
  meta: { variant: "plain",
          description: "Re-pin inpaint to the currently active Krita document." },
});
pgkitRegisterAction("action.syncNow", {
  label: "Sync now", scope: "global", run: syncNow,
  meta: { variant: "plain",
          description: "Force an immediate state push to the inpaint "
                     + "server.  Retries any previously-failed delta "
                     + "because the change-detection trackers advance "
                     + "only on success." },
});
pgkitRegisterAction("action.checkStatus", {
  label: "Check connection", scope: "global", run: _checkStatusAction,
  meta: { variant: "plain" },
});
pgkitRegisterAction("action.kritaCheck", {
  label: "Check Krita", scope: "global", run: _kritaCheck,
  meta: { variant: "plain" },
});
pgkitRegisterAction("action.kritaImportMasks", {
  label: "Import masks from Krita", scope: "global",
  run: _kritaImportMasksAction,
  meta: { variant: "plain" },
});
pgkitRegisterAction("action.maskFromRect", {
  label: "Mask from context rectangle", scope: "global",
  run: _maskFromRectAction,
  meta: { variant: "plain" },
});

/* ============================================================
   Masks level + row actions
   ============================================================ */

pgkitRegisterLevel("masks", {
  label: "Masks",
  items: () => board.masks.map((m, i) => ({
    name:  "mask." + i,
    label: "Mask " + (i + 1),
    extra: { size: m.w + "\u00d7" + m.h,
             selected: board.selectedMaskIndices.indexOf(i) >= 0 },
  })),
  selected: () => board.selectedMaskIndices.length > 0
    ? "mask." + board.selectedMaskIndices[0] : null,
  parent: () => null,
});

pgkitRegisterAction("action.selectMask", {
  label: "Select", scope: "row", level: "masks",
  appliesTo: () => true,
  run: (payload) => {
    const n = payload?.target?.name;
    if (typeof n !== "string" || !n.startsWith("mask.")) return;
    const idx = parseInt(n.slice(5), 10);
    if (!(idx >= 0 && idx < board.masks.length)) return;
    replaceMaskSelection(idx);
    syncMaskList();
    scheduleSync();
    import("./pg_dispatch.js").then(m => m.draw()).catch(() => {});
  },
  meta: { variant: "primary" },
});

pgkitRegisterAction("action.deleteMask", {
  label: "\u00d7", scope: "row", level: "masks",
  appliesTo: () => true,
  run: (payload) => {
    const n = payload?.target?.name;
    if (typeof n !== "string" || !n.startsWith("mask.")) return;
    const idx = parseInt(n.slice(5), 10);
    if (!(idx >= 0 && idx < board.masks.length)) return;
    board.masks.splice(idx, 1);
    const next = [];
    for (const i of board.selectedMaskIndices) {
      if (i < idx) next.push(i);
      else if (i > idx) next.push(i - 1);
    }
    board.selectedMaskIndices = next;
    if (board.hoveredMaskIdx === idx) board.hoveredMaskIdx = -1;
    else if (board.hoveredMaskIdx > idx) board.hoveredMaskIdx -= 1;
    syncMaskList();
    pgkitNotifyAll();
    scheduleSync();
    import("./pg_dispatch.js").then(m => m.draw()).catch(() => {});
  },
  meta: { variant: "danger" },
});

/* ============================================================
   pgkitHandleSelect
   ============================================================ */

export function pgkitHandleSelect(level, name) {
  if (typeof name !== "string") return false;
  if (level === "masks") {
    if (!name.startsWith("mask.")) return false;
    const idx = parseInt(name.slice(5), 10);
    if (!(idx >= 0 && idx < board.masks.length)) return false;
    replaceMaskSelection(idx);
    syncMaskList();
    scheduleSync();
    import("./pg_dispatch.js").then(m => m.draw()).catch(() => {});
    return true;
  }
  return false;
}

export function inpaintBootSync() {
  syncPanelFields();
  syncMaskList();
  pgkitNotifyAll();
  _checkStatusAction();
  _kritaCheck();

  // Boot sync gate.  Set BEFORE the hydration IIFE and BEFORE any
  // sync scheduling, so autosync's first-canvas-arrival
  // `scheduleSync()` is deferred behind hydration.
  const hydration = _hydrateSharedSelection().catch(() => {});
  setBootSyncGate(hydration);

  (async () => {
    await hydration;
    if (board.imageHash) syncNow();
  })();
}
"""