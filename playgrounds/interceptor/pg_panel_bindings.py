"""Panel handlers: task selection, prompt textarea, overlay toggles,
poll loop, Run / Discard, capture-mode toggle, captured-image actions.

Run sends `comfy_resume_intercepted` to the daemon.  In capture mode,
the daemon returns raw images which the panel stores for manual Send.
In normal mode, the server auto-Sends each captured entry immediately
(daemon pastes into the active Krita document) and the Captured
section also populates so the user can preview or re-Send.  Outpaint
workflows in normal mode keep the old behavior (daemon publishes to
the outpaint playground) and do NOT populate the Captured section —
see `interceptor_server.handle_run` for the mode detection.

Discard sends `comfy_discard_intercepted`, which just drops the
pending record from the daemon's `_intercepted_batches`.

Capture-related actions:

  · `_previewCapturedAction(idx)` — fetch b64, load Image, set
    `board.previewedCaptureIdx` / `board.previewedCaptureImg`,
    `fitView()`, `_scheduleDraw()`.  The canvas shows the captured
    image at full size; overlays are suppressed (see
    pg_state.py's CANVAS PREVIEW).

  · `_showSourceAction()` — clear preview state, re-fit, redraw.

  · `_sendCapturedAction(idx)` — POST /intercept/send_captured;
    daemon pastes into the active Krita document; the captured entry
    stays in the list (repeatable).

  · `_deleteCapturedAction(idx)` — POST /intercept/delete_captured;
    the entry is removed from the interceptor's list (no daemon
    call).  Preview state is adjusted (cleared if the deleted entry
    was previewed, decremented if it was before the previewed one).

  · The `captureMode` checkbox toggles `board.captureMode`; the mode
    is read at Run time.

The poll loop refreshes the task list every 2 s while the tab is
visible.  The `_consecutivePollFailures` counter is the same
warn-streak pattern used by the old interceptor: silence the first
two failures, warn on the third, and re-warn every ten after that.

PROMPT OVERRIDES PER TASK
=========================
`board.promptOverrides[task_id]` holds each task's user-typed
inpaint prompt.  `board.areaPromptOverrides[task_id]` holds each
task's user-typed multimask area prompts.  Both are restored on
task selection so switching back to a task after editing another
one preserves the edits.

OVERLAY TOGGLES
===============
Three checkboxes in the Canvas section: selection, context,
multimask.  Selection and context default OFF; multimask defaults ON
when a snapshot exists.  See `pg_base.py`'s module docstring.

Toggle flips use `_scheduleDrawView` — canvas-only.  The panel state
does not react to overlay toggles: the checkboxes are DOM-driven,
the tint layers are canvas-driven, and no field in
`syncPanelFields` reads `showSelection` / `showContext` /
`showMultimask`.  Using `_scheduleDraw` there would schedule a
guaranteed-no-op panel sync per click for zero benefit.

Task selection, task list refresh, and Run/Discard remain on
`_scheduleDraw` — those changes actually touch panel state (task
list highlight, task info text, payload / result lines, multimask
area cards, controlnets list, captured grid).

IMAGE PRELOADING
================
`_selectTask` warms the browser's image cache for every blob the
canvas or the panel will show:

  · canvas, selection, context    — decoded via `getCachedImage` so
                                    the initial `fitView()` and the
                                    first overlay paint don't stall
                                    on decode.
  · multimask masks               — same `getCachedImage` path;
                                    they're drawn as tint overlays on
                                    `#overlayCanvas`.
  · controlnets thumbnails        — loaded as bare `new Image()`
                                    instances with the same data URL
                                    the panel's `<img>` tags will use.
                                    The `new Image()` is discarded;
                                    the load fires the browser's URL
                                    cache so the `<img>` tag paints
                                    instantly when the panel renders
                                    the row.
  · captured-image thumbnails     — fetched on-demand by
                                    `_syncCapturedSection` when the
                                    panel renders the grid; the same
                                    URL is cached by the browser so
                                    the first click-preview is a
                                    cache hit if the user has looked
                                    at the thumbnail.

PENDING LOCAL RUNS — SEE ALSO `pg_state.py`'s "PENDING LOCAL RUNS"
==================================================================
`_runAction` and `_discardAction` add the selected task's id to
`board.pendingLocalRuns` *before* firing their fetch, and remove it
after the post-fetch refresh completes.  `effectiveStatus(task)`
(exported from `pg_state.js`) reports any tracked task as
`"running"`, so the buttons disable immediately and stay disabled
even if the user re-selects the task before the next poll confirms
the server's status flip.

The task id is removed from `pendingLocalRuns` only *after* the
post-fetch refresh completes, not before.  That ordering closes the
otherwise-possible window where the refresh has not yet updated
`board.tasks[tid].status` and a `_scheduleDraw` triggered by some
other event (a hover, a selection change) would re-enable the
buttons against the stale `"queued"` state.

CAPTURE MODE TOGGLE
===================
`#captureMode` is a plain checkbox.  `board.captureMode` mirrors its
state; user toggles write `board.captureMode = checked` and stop.
The panel is NOT re-rendered on toggle — capture mode affects what
happens on the NEXT Run, not the current panel state.  A remote
setter via `pgkitRegisterField("intercept.capture_mode", ...)`
updates `board.captureMode` and the DOM checkbox (unless focused).

Captured images and their preview state are cleared on task switch
by `_selectTask`, because `board.previewedCaptureIdx` indexes into
`selectedItem.captured` — a stale index from a previous task would
point at an unrelated entry (or out-of-range).  Clearing is
unconditional on task switch; the user can always re-click a
thumbnail on the new task.
"""

PANEL_BINDINGS_JS = r"""
import {
  board, _scheduleDraw, _scheduleDrawView, getCachedImage,
} from "./pg_state.js";
import { syncPanelFields } from "./pg_panel_fields.js";
import {
  interceptList, interceptItem, interceptRun, interceptDiscard,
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

  // Preload controlnet thumbnails.  These are drawn by DOM <img>
  // tags in the panel, not by the canvas, so they don't go through
  // getCachedImage.  Fire one bare `new Image()` per b64 with the
  // same data URL the <img> tag will use; the load warms the
  // browser's decoded-image cache so the panel's first paint of the
  // row doesn't flash blank.  The Image() instance is discarded.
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
   ============================================================
   See this module's "PENDING LOCAL RUNS" docstring section and
   pg_state.py's corresponding section for the full rationale of
   the `board.pendingLocalRuns` add/remove ordering. */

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
      : "inpainting\u2026",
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
      "inpaint failed: " + (res.message || "unknown"), "bad",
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

  // Refresh item — the server has a fresh `captured` list without
  // the deleted entry.  `_scheduleDraw` re-renders the panel.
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

  // Overlay toggles: canvas-only.  See the module docstring.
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

  // Capture-mode toggle: affects what the NEXT Run does, not the
  // current panel state.  No re-render needed on toggle.
  if (captureModeCb) {
    captureModeCb.checked = !!board.captureMode;
    captureModeCb.addEventListener("change", () => {
      board.captureMode = !!captureModeCb.checked;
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
  },
  meta: {
    kind: "bool",
    label: "Capture mode",
    visible: false,
  },
});

pgkitRegisterAction("action.run", {
  label: "Inpaint", scope: "global", run: _runAction,
  meta: { variant: "primary" },
});
pgkitRegisterAction("action.discard", {
  label: "Discard", scope: "global", run: _discardAction,
  meta: { variant: "danger" },
});
"""