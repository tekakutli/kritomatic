"""Panel button handlers, pgkit actions, and the boot-sync routine.

Krita status indicator wired via `installKritaStatusCheck` (pgruntime
shared factory) against the shared `kritaClient` instance — same
pattern inpaint and magi use.  The factory owns the `#kritaCheckBtn`
click listener and the `#kritaStatus` indicator update; we hold onto
the returned `check` function for the boot path.

NO ROTATION SCRUB, NO MASK STACK — see the handoff's Category 2
notes.

BOOT
====
`inpaintBootSync` sets panel fields, kicks off the initial status
checks, then polls until `board.imageHash` is set before issuing
`syncNow()`.  The poll closes the "autosync fires before the image
has decoded" gap that a boot gate would otherwise have to close;
rmbg has no mask hydration, so the gate machinery is unnecessary.
"""

PANEL_BINDINGS_JS = r"""
import { board } from "./pg_state.js";
import { ensureDefaultContext } from "./pg_context.js";
import { syncPanelFields } from "./pg_panel_fields.js";
import { scheduleSync, syncNow } from "./pg_sync.js";
import { fetchStatus } from "./pg_comfy_client.js";
import {
  kritaClient, fetchActiveState,
} from "./pg_krita_client.js";
import { installKritaStatusCheck }
  from "./pgruntime/js/daemon_client.js";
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
   Krita status check — shared factory
   ============================================================ */

const _kritaCheck = installKritaStatusCheck({
  client:   kritaClient,
  titleOk:  "Kritomatic daemon at localhost:12346",
  titleBad: "Start Krita with the Kritomatic Daemon plugin enabled",
});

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
   ComfyUI preflight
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
    "rebindDocBtn",
    "refreshCanvasBtn",
    "contextEnabled",
  ];
  for (const id of ids) el[id] = document.getElementById(id);

  if (el.rebindDocBtn)    el.rebindDocBtn.addEventListener("click", _rebindDocAction);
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

  // #kritaCheckBtn click handler is wired by installKritaStatusCheck.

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
  label: "Check Krita", scope: "global", run: _kritaCheck,
  meta: { variant: "plain" },
});

/* ============================================================
   pgkitHandleSelect — stub (no mask level)
   ============================================================ */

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
  _kritaCheck();

  /* Poll for the first canvas install; autosync's scheduleSync
     was called before the image finished decoding.  See the
     module docstring, BOOT. */
  (async () => {
    const start = Date.now();
    while (!board.imageHash && Date.now() - start < 5000) {
      await new Promise(r => setTimeout(r, 100));
    }
    if (board.imageHash) syncNow();
  })();
}
"""