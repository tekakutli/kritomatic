"""Panel handlers: task selection, prompt textarea, overlay toggles,
poll loop, Run / Discard, mode toggles (capture, auto-run),
captured-image actions.

Run sends `comfy_resume_intercepted` to the daemon.  In capture mode,
the daemon returns raw images which the panel stores for manual Send.
In normal mode, the server auto-Sends each captured entry immediately
(daemon pastes into the active Krita document) and the Captured
section also populates so the user can preview or re-Send.  Outpaint
workflows in normal mode keep the old behavior (daemon publishes to
the outpaint playground) and do NOT populate the Captured section.

Discard sends `comfy_discard_intercepted`, which just drops the
pending record from the daemon's `_intercepted_batches`.

Capture-related actions:

  · `_previewCapturedAction(idx)` — fetch b64, load Image, set
    `board.previewedCaptureIdx` / `board.previewedCaptureImg`,
    `fitView()`, `_scheduleDraw()`.

  · `_showSourceAction()` — clear preview state, re-fit, redraw.

  · `_sendCapturedAction(idx)` — POST /intercept/send_captured;
    daemon pastes into the active Krita document; the captured entry
    stays in the list (repeatable).

  · `_deleteCapturedAction(idx)` — POST /intercept/delete_captured;
    the entry is removed from the interceptor's list (no daemon
    call).  Preview state is adjusted.

MODE TOGGLES
============
Both the capture-mode and auto-run checkboxes are server-owned.  On
toggle, the client:
  1. Updates `board.captureMode` / `board.autoRun` optimistically.
  2. Fires `interceptSetModes(newAutoRun, newCaptureMode)` — one
     request carries both, so a rapid double-toggle still ends up in
     a coherent state.
  3. Trusts the poll to reconcile any drift (the server response on
     the next list refresh updates `board` again).

The poll loop's `_refreshList` reads `res.auto_run` and
`res.capture_mode` from the response and updates `board`; the next
`syncPanelFields` call mirrors it onto the checkboxes (skipping the
focused one).  This handles multi-tab sync and server-side state
changes.

`captureMode` is ALSO passed to `/intercept/run` in `_runAction`, so
a toggle-then-Run race resolves in the client's favour — the client
sends whatever state the checkbox was in when the user clicked.
Auto-run doesn't have this option (no client input at intake), so
it uses the server-side value, which the toggle handler keeps in
sync via `interceptSetModes`.

The poll loop refreshes the task list every 2 s while the tab is
visible.  The `_consecutivePollFailures` counter is the same
warn-streak pattern used by the old interceptor.

PROMPT OVERRIDES PER TASK
=========================
`board.promptOverrides[task_id]` holds each task's user-typed
inpaint prompt.  `board.areaPromptOverrides[task_id]` holds each
task's user-typed multimask area prompts.  Both are restored on
task selection so switching back to a task after editing another
one preserves the edits.

For auto-run tasks, `promptOverrides` is empty (no user edits were
possible) — the run used the workflow's original prompt.

OVERLAY TOGGLES
===============
Three checkboxes in the Canvas section: selection, context,
multimask.  Selection and context default OFF; multimask defaults ON
when a snapshot exists.

Toggle flips use `_scheduleDrawView` — canvas-only.  The panel state
does not react to overlay toggles.

Task selection, task list refresh, and Run/Discard remain on
`_scheduleDraw`.

PENDING LOCAL RUNS
==================
`_runAction` and `_discardAction` add the selected task's id to
`board.pendingLocalRuns` *before* firing their fetch, and remove it
after the post-fetch refresh completes.  See `pg_state.py`'s
"PENDING LOCAL RUNS" and "MODES" sections.

Auto-run is NOT gated by `pendingLocalRuns` — the server sets status
to `running` synchronously before spawning the background thread, so
the next poll sees the correct status.  `effectiveStatus` falls
through to `task.status` for auto-run tasks.
"""

PANEL_BINDINGS_JS = r"""
import {
  board, _scheduleDraw, _scheduleDrawView, getCachedImage,
} from "./pg_state.js";
import { syncPanelFields } from "./pg_panel_fields.js";
import {
  interceptList, interceptItem, interceptRun, interceptDiscard,
  interceptSetModes,
  interceptSendCaptured, interceptDeleteCaptured, interceptCapturedImage,
} from "./pg_client.js";
import { fitView } from "./pg_view.js";
import { flashStatus } from "./pgkit/panel_core.js";
import {
  pgkitRegisterAction, pgkitRegisterField,
} from "./pgkit/remote_client.js";

const POLL_MS = 2000;
let _consecutivePollFailures = 0;

/* ============================================================
   Poll loop
   ============================================================ */

async function _refreshList() {
  const res = await interceptList();
  if (!res.success) {
    _consecutivePollFailures += 1;
    if (_consecutivePollFailures === 3 ||
        (_consecutivePollFailures > 3 &&
         (_consecutivePollFailures - 3) % 10 === 0)) {
      flashStatus(
        "interceptor: can't reach the server ("
          + (res.message || "unknown") + ")",
        "warn"
      );
    }
    return;
  }
  _consecutivePollFailures = 0;

  // Server-owned mode flags — mirror them.  See the module docstring,
  // MODE TOGGLES.  If the user is actively toggling, the checkbox
  // change handler already updated board.* optimistically, and the
  // pending POST will land shortly; the next poll will reflect
  // whatever the server decided.  Brief transient disagreement is
  // fine — the checkbox only shows the newest state when not focused
  // (see syncPanelFields).
  if (typeof res.auto_run === "boolean") {
    board.autoRun = res.auto_run;
  }
  if (typeof res.capture_mode === "boolean") {
    board.captureMode = res.capture_mode;
  }

  const prevStatus = {};
  for (const [tid, t] of Object.entries(board.tasks)) {
    prevStatus[tid] = t.status;
  }

  board.tasks = {};
  board.order = [];
  for (const t of res.tasks) {
    board.tasks[t.task_id] = t;
    board.order.push(t.task_id);
  }

  if (board.selectedTaskId) {
    const now = board.tasks[board.selectedTaskId];
    if (now && prevStatus[board.selectedTaskId] !== now.status) {
      await _refreshItem(board.selectedTaskId);
    }
  }
  _scheduleDraw();
}

async function _refreshItem(taskId) {
  const res = await interceptItem(taskId);
  if (!res.success) return;
  board.selectedItem = res.task;
  _scheduleDraw();
}

export async function _selectTask(taskId) {
  board.selectedTaskId = taskId;
  board.selectedItem   = null;

  // Clear capture-preview state on task switch — the previous task's
  // capture indices are meaningless for the new task.
  board.previewedCaptureIdx = -1;
  board.previewedCaptureImg = null;

  await _refreshItem(taskId);
  const item = board.selectedItem;
  if (!item) { _scheduleDraw(); return; }

  // Restore the inpaint prompt for this task.
  const promptInput = document.getElementById("promptInput");
  const existingOverride = board.promptOverrides[taskId];
  const initialValue = (
    existingOverride !== undefined
      ? existingOverride
      : (item.payload && item.payload.prompt) || ""
  );
  if (promptInput) promptInput.value = initialValue;
  board.prompt = initialValue;

  // Multimask snapshot + per-area prompt overrides for this task.
  board.multimask = item.multimask || null;
  if (!board.areaPromptOverrides[taskId]) {
    board.areaPromptOverrides[taskId] = {};
  }
  // Default the multimask overlay ON when a snapshot exists —
  // reviewing the masks is the point.
  board.showMultimask = !!board.multimask;

  // Preload the images the canvas will draw.
  if (item.payload && item.payload.canvas_b64) {
    getCachedImage(item.payload.canvas_b64);
    getCachedImage(item.payload.selection_b64);
    getCachedImage(item.payload.context_b64);
    if (item.multimask && item.multimask.masks) {
      for (const b64 of Object.values(item.multimask.masks)) {
        if (typeof b64 === "string" && b64) getCachedImage(b64);
      }
    }
    fitView();
  }

  // Preload controlnet thumbnails.
  if (item.controlnets && item.controlnets.images) {
    for (const b64 of Object.values(item.controlnets.images)) {
      if (typeof b64 !== "string" || !b64) continue;
      try {
        const preload = new Image();
        preload.src = "data:image/png;base64," + b64;
      } catch (_) {}
    }
  }

  _scheduleDraw();
}

/* ============================================================
   Run / Discard
   ============================================================ */

async function _runAction() {
  const tid = board.selectedTaskId;
  if (!tid) return;
  if (board.pendingLocalRuns.has(tid)) return;   // double-click guard
  const summary = board.tasks[tid];
  if (!summary || summary.status !== "queued") return;

  // Mark the task as locally pending BEFORE the fetch.  See
  // pg_state.py's "PENDING LOCAL RUNS".
  board.pendingLocalRuns.add(tid);
  _scheduleDraw();

  const runBtn     = document.getElementById("runBtn");
  const discardBtn = document.getElementById("discardBtn");
  if (runBtn)     runBtn.disabled     = true;
  if (discardBtn) discardBtn.disabled = true;

  flashStatus(
    board.captureMode
      ? "Interceptor: capturing\u2026"
      : "Interceptor: running\u2026",
    ""
  );

  const override = (board.prompt || "").trim();
  const areaPrompts = board.areaPromptOverrides[tid] || {};
  const captureMode = !!board.captureMode;

  let res;
  try {
    res = await interceptRun(tid, override || null, areaPrompts, captureMode);
  } catch (e) {
    res = { success: false, message: e.message || String(e) };
  }

  if (res.success) {
    // Server composes the message per mode:
    //   capture:        "Captured N image(s)"
    //   normal inpaint: "Pasted N layer(s)" or "Pasted M/N"
    //   outpaint:       "Outpaint result published ..."
    const timing = res.data && res.data.timing != null
      ? " in " + Number(res.data.timing).toFixed(2) + "s"
      : "";
    flashStatus((res.message || "done") + timing, "ok");
  } else {
    flashStatus(
      "run failed: " + (res.message || "unknown"), "bad",
    );
  }

  // Refresh BEFORE clearing the pending marker.  See pg_state.py's
  // "PENDING LOCAL RUNS".
  try {
    await _refreshList();
    if (board.selectedTaskId === tid) await _refreshItem(tid);
  } finally {
    board.pendingLocalRuns.delete(tid);
    _scheduleDraw();
  }
}

async function _discardAction() {
  const tid = board.selectedTaskId;
  if (!tid) return;
  if (board.pendingLocalRuns.has(tid)) return;   // double-click guard
  const summary = board.tasks[tid];
  if (!summary || summary.status !== "queued") return;

  board.pendingLocalRuns.add(tid);
  _scheduleDraw();

  const runBtn     = document.getElementById("runBtn");
  const discardBtn = document.getElementById("discardBtn");
  if (runBtn)     runBtn.disabled     = true;
  if (discardBtn) discardBtn.disabled = true;

  let res;
  try {
    res = await interceptDiscard(tid);
  } catch (e) {
    res = { success: false, message: e.message || String(e) };
  }

  if (res.success) flashStatus("discarded", "ok");
  else             flashStatus(
    "discard failed: " + (res.message || "unknown"), "bad",
  );

  try {
    await _refreshList();
    if (board.selectedTaskId === tid) await _refreshItem(tid);
  } finally {
    board.pendingLocalRuns.delete(tid);
    _scheduleDraw();
  }
}

/* ============================================================
   Mode toggle handlers
   ============================================================
   Both checkboxes trigger a single interceptSetModes call carrying
   both flags, so a rapid double-toggle ends up coherent.  Server is
   authoritative; the poll reconciles any drift.  See the module
   docstring, MODE TOGGLES. */

function _syncModesToServer() {
  // Fire-and-forget.  `board` already reflects the new state; the
  // poll (or the response, if we awaited it) would confirm.
  interceptSetModes(board.autoRun, board.captureMode).catch(() => {});
}

/* ============================================================
   Captured-image actions
   ============================================================ */

export async function _previewCapturedAction(idx) {
  const tid = board.selectedTaskId;
  if (!tid) return;
  const item = board.selectedItem;
  if (!item || !item.captured || idx < 0 || idx >= item.captured.length) {
    return;
  }

  const res = await interceptCapturedImage(tid, idx);
  if (!res.success || !res.b64) {
    flashStatus(
      "Interceptor: preview fetch failed: "
        + (res.message || "unknown"),
      "bad"
    );
    return;
  }

  const img = new Image();
  img.onload = () => {
    board.previewedCaptureImg = img;
    board.previewedCaptureIdx = idx;
    fitView();
    _scheduleDraw();
  };
  img.onerror = () => {
    flashStatus("Interceptor: preview decode failed", "bad");
  };
  img.src = "data:image/png;base64," + res.b64;
}

export function _showSourceAction() {
  if (board.previewedCaptureIdx < 0) return;
  board.previewedCaptureIdx = -1;
  board.previewedCaptureImg = null;
  fitView();
  _scheduleDraw();
}

export async function _sendCapturedAction(idx) {
  const tid = board.selectedTaskId;
  if (!tid) return;

  flashStatus("Interceptor: sending to Krita\u2026", "");

  let res;
  try {
    res = await interceptSendCaptured(tid, idx);
  } catch (e) {
    res = { success: false, message: e.message || String(e) };
  }

  if (res.success) {
    const names = (res.layer_names || []).join(", ") || "(none)";
    flashStatus("Interceptor: sent to Krita \u2192 " + names, "ok");
  } else {
    flashStatus(
      "Interceptor: send failed: " + (res.message || "unknown"),
      "bad"
    );
  }
}

export async function _deleteCapturedAction(idx) {
  const tid = board.selectedTaskId;
  if (!tid) return;

  let res;
  try {
    res = await interceptDeleteCaptured(tid, idx);
  } catch (e) {
    res = { success: false, message: e.message || String(e) };
  }

  if (!res.success) {
    flashStatus(
      "Interceptor: delete failed: " + (res.message || "unknown"),
      "bad"
    );
    return;
  }

  // Adjust preview state so the user doesn't end up pointing at a
  // stale index.
  if (board.previewedCaptureIdx === idx) {
    board.previewedCaptureIdx = -1;
    board.previewedCaptureImg = null;
    fitView();
  } else if (board.previewedCaptureIdx > idx) {
    board.previewedCaptureIdx -= 1;
  }

  await _refreshItem(tid);
  _scheduleDraw();
}

/* ============================================================
   Install
   ============================================================ */

export function installPanelBindings() {
  const runBtn        = document.getElementById("runBtn");
  const discardBtn    = document.getElementById("discardBtn");
  const promptInput   = document.getElementById("promptInput");
  const showSelCb     = document.getElementById("showSelection");
  const showCtxCb     = document.getElementById("showContext");
  const showMmCb      = document.getElementById("showMultimask");
  const captureModeCb = document.getElementById("captureMode");
  const autoRunCb     = document.getElementById("autoRun");
  const showSourceBtn = document.getElementById("showSourceBtn");

  if (runBtn)     runBtn.addEventListener("click", _runAction);
  if (discardBtn) discardBtn.addEventListener("click", _discardAction);

  if (promptInput) {
    promptInput.addEventListener("input", () => {
      const v = promptInput.value;
      board.prompt = v;
      if (board.selectedTaskId) {
        board.promptOverrides[board.selectedTaskId] = v;
      }
    });
  }

  // Overlay toggles: canvas-only.
  if (showSelCb) {
    showSelCb.checked = !!board.showSelection;
    showSelCb.addEventListener("change", () => {
      board.showSelection = !!showSelCb.checked;
      _scheduleDrawView();
    });
  }
  if (showCtxCb) {
    showCtxCb.checked = !!board.showContext;
    showCtxCb.addEventListener("change", () => {
      board.showContext = !!showCtxCb.checked;
      _scheduleDrawView();
    });
  }
  if (showMmCb) {
    showMmCb.checked = !!board.showMultimask;
    showMmCb.addEventListener("change", () => {
      board.showMultimask = !!showMmCb.checked;
      _scheduleDrawView();
    });
  }

  // Mode toggles: server-owned state, sync on change.
  if (captureModeCb) {
    captureModeCb.checked = !!board.captureMode;
    captureModeCb.addEventListener("change", () => {
      board.captureMode = !!captureModeCb.checked;
      _syncModesToServer();
    });
  }
  if (autoRunCb) {
    autoRunCb.checked = !!board.autoRun;
    autoRunCb.addEventListener("change", () => {
      board.autoRun = !!autoRunCb.checked;
      _syncModesToServer();
    });
  }

  if (showSourceBtn) {
    showSourceBtn.addEventListener("click", _showSourceAction);
  }

  if (board.pollTimer) clearInterval(board.pollTimer);
  board.pollTimer = setInterval(() => {
    if (document.visibilityState !== "visible") return;
    _refreshList();
  }, POLL_MS);
}

export function interceptorBootSync() {
  syncPanelFields();
  _refreshList();
  _scheduleDraw();
}

/* ============================================================
   pgkit interfaces
   ============================================================ */

pgkitRegisterField("intercept.prompt", {
  get: () => {
    if (board.prompt) return board.prompt;
    const item = board.selectedItem;
    if (item && item.payload
        && typeof item.payload.prompt === "string") {
      return item.payload.prompt;
    }
    return "";
  },
  set: (v) => {
    board.prompt = (v === null || v === undefined) ? "" : String(v);
    if (board.selectedTaskId) {
      board.promptOverrides[board.selectedTaskId] = board.prompt;
    }
    const el = document.getElementById("promptInput");
    if (el && document.activeElement !== el) el.value = board.prompt;
  },
  meta: {
    kind: "text",
    label: "Inpaint prompt (override)",
    visible: false,
  },
});

pgkitRegisterField("intercept.capture_mode", {
  get: () => !!board.captureMode,
  set: (v) => {
    board.captureMode = !!v;
    const el = document.getElementById("captureMode");
    if (el && document.activeElement !== el) {
      el.checked = board.captureMode;
    }
    _syncModesToServer();
  },
  meta: {
    kind: "bool",
    label: "Capture mode",
    visible: false,
  },
});

pgkitRegisterField("intercept.auto_run", {
  get: () => !!board.autoRun,
  set: (v) => {
    board.autoRun = !!v;
    const el = document.getElementById("autoRun");
    if (el && document.activeElement !== el) {
      el.checked = board.autoRun;
    }
    _syncModesToServer();
  },
  meta: {
    kind: "bool",
    label: "Auto-run mode",
    visible: false,
  },
});

pgkitRegisterAction("action.run", {
  label: "Run", scope: "global", run: _runAction,
  meta: { variant: "primary" },
});
pgkitRegisterAction("action.discard", {
  label: "Discard", scope: "global", run: _discardAction,
  meta: { variant: "danger" },
});
"""