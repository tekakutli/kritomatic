"""Panel button handlers, pgkit actions, and the boot-sync
routine.

Operations exposed by this playground (buttons / UI):
  - Refresh @thecanvas
  - Rebind target document
  - ComfyUI / Krita status checks
  - Context-rectangle checkbox

Programmatic operations exposed via `pgkitRegisterAction`:
  - `action.refreshCanvas`     re-fetch @thecanvas
  - `action.rebindDoc`         re-pin target document
  - `action.syncNow`           force an immediate state push
  - `action.checkStatus`       ComfyUI preflight
  - `action.kritaCheck`        daemon reachability

NO ROTATION SCRUB
=================
No rotation slider, no scrub input.  The context-rectangle
checkbox lives in the panel and is wired here.

NO MASK STACK
=============
Everything mask-related inherited from inpaint is gone:
  - the "+ Import masks from Krita" action and button binding
  - the "+ As mask" action and button binding
  - the "masks" level registration and row actions
  - `_hydrateSharedSelection` / `_waitForBoundary` /
    `_cropMaskToBoundaryAsync`
  - the mask-related fields (`masks.selectedIndex`,
    `rmbg.contextEnabled`'s former companion registrations)

`pgkitHandleSelect` is retained as a stub returning `false` so
the boot script's `setRemoteSelect(...)` call still resolves.

BOOT
====
`inpaintBootSync` sets panel fields and kicks off the initial
status checks.  Because the mask-hydration boot gate is gone,
the initial sync is ensured differently: an async block polls
until `board.imageHash` is set (the image has finished decoding
and installed itself), then calls `syncNow()` — so the first
push always carries the canvas.  Autosync's own `scheduleSync`
may have fired before the image decoded; this closes that gap."""

PANEL_BINDINGS_JS = r"""
import { board } from "./pg_state.js";
import { ensureDefaultContext } from "./pg_context.js";
import { syncPanelFields } from "./pg_panel_fields.js";
import { scheduleSync, syncNow } from "./pg_sync.js";
import { fetchStatus } from "./pg_comfy_client.js";
import { checkKritaStatus, fetchActiveState } from "./pg_krita_client.js";
import {
  resolveCanvasSpec, fetchAndSetCanvas,
  applyPushedCanvas, applyPastedCanvas,
} from "./pg_autosync.js";
import {
  pgkitRegisterAction, pgkitRegisterField,
  pgkitNotifyAll,
} from "./pgkit/remote_client.js";
import { flashStatus } from "./pgkit/panel_core.js";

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
      flashStatus("rebind failed: " + (data.message || "unknown"), "bad");
      return;
    }
    flashStatus(data.message || "rebound", "ok");
    await _refreshCanvasAction();
  } catch (e) {
    flashStatus("rebind failed: " + e.message, "bad");
  }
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
}

async function _kritaStatusRefresh() {
  const s = await checkKritaStatus();
  if (s.reachable) _kritaMarkReachable();
  else             _kritaMarkUnreachable(s.message || "not reachable");
}

/* ============================================================
   Field + push-channel registrations
   ============================================================ */

function _registerFields() {
  pgkitRegisterField("rmbg.contextEnabled", {
    get: () => !!board.contextEnabled,
    set: (v) => {
      board.contextEnabled = !!v;
      const el = document.getElementById("contextEnabled");
      if (el && document.activeElement !== el) el.checked = board.contextEnabled;
      if (board.contextEnabled) ensureDefaultContext();
      scheduleSync();
      import("./pg_dispatch.js").then(m => m.draw()).catch(() => {});
    },
    meta: { kind: "bool", label: "Context rectangle" },
  });

  pgkitRegisterField("status.syncing", {
    get: () => !!board.syncing,
    set: () => {},
    meta: { kind: "bool", label: "Syncing", visible: false },
  });
}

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
  _registerFields();
  _registerCanvasPushedField();

  const el = {};
  const ids = [
    "kritaCheckBtn",
    "rebindDocBtn",
    "refreshCanvasBtn",
    "contextEnabled",
  ];
  for (const id of ids) el[id] = document.getElementById(id);

  if (el.kritaCheckBtn)  el.kritaCheckBtn.addEventListener("click", _kritaStatusRefresh);
  if (el.rebindDocBtn)   el.rebindDocBtn.addEventListener("click", _rebindDocAction);
  if (el.refreshCanvasBtn) el.refreshCanvasBtn.addEventListener("click", _refreshCanvasAction);

  if (el.contextEnabled) {
    el.contextEnabled.checked = !!board.contextEnabled;
    el.contextEnabled.addEventListener("change", () => {
      board.contextEnabled = !!el.contextEnabled.checked;
      if (board.contextEnabled) ensureDefaultContext();
      pgkitNotifyAll();
      scheduleSync();
      import("./pg_dispatch.js").then(m => m.draw()).catch(() => {});
    });
  }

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
          description: "Re-pin rmbg to the currently active Krita document." },
});
pgkitRegisterAction("action.syncNow", {
  label: "Sync now", scope: "global", run: syncNow,
  meta: { variant: "plain",
          description: "Force an immediate state push.  Retries any "
                     + "previously-failed delta because the change-detection "
                     + "trackers advance only on success." },
});
pgkitRegisterAction("action.checkStatus", {
  label: "Check connection", scope: "global", run: _checkStatusAction,
  meta: { variant: "plain" },
});
pgkitRegisterAction("action.kritaCheck", {
  label: "Check Krita", scope: "global", run: _kritaStatusRefresh,
  meta: { variant: "plain" },
});

/* ============================================================
   pgkitHandleSelect — stub
   ============================================================
   The boot script still calls `setRemoteSelect(pgkitHandleSelect)`.
   With no mask level, there is nothing to select; return false so
   the remote client treats every select as a no-op. */

export function pgkitHandleSelect(_level, _name) {
  return false;
}

/* ============================================================
   Boot
   ============================================================ */

export function inpaintBootSync() {
  syncPanelFields();
  pgkitNotifyAll();
  _checkStatusAction();
  _kritaStatusRefresh();

  /* Wait for the first canvas to install itself, then push it.
     Autosync's `scheduleSync` was called when `applyCanvasImage`
     returned — before the image finished decoding — so without
     this follow-up the initial sync could miss the canvas. */
  (async () => {
    const start = Date.now();
    while (!board.imageHash && Date.now() - start < 5000) {
      await new Promise(r => setTimeout(r, 100));
    }
    if (board.imageHash) syncNow();
  })();
}
"""