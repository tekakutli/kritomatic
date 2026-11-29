"""HTTP bridge to the interceptor server.

Every action is a fetch to a Python route; the server talks to the
daemon over the kritomatic TCP socket and (when the workflow uses
multimask) to the multimask playground over HTTP.

`interceptRun` carries the per-area prompt overrides alongside the
inpaint prompt override, plus the capture-mode flag.  The server
pushes the area prompts to multimask before calling
`comfy_resume_intercepted` on the daemon.  See
`interceptor_server._do_run`'s docstring for the ordering and
failure semantics.

`interceptSetModes` syncs the auto-run and capture-mode checkboxes
to the server.  The server owns both flags so it can act on auto-run
at intake time (no client input available) and so multiple browser
tabs share one authoritative state.  See `interceptor_server`'s
"AUTO-RUN" docstring.
"""

CLIENT_JS = r"""
async function _post(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  if (!res.ok) throw new Error("HTTP " + res.status);
  return await res.json();
}

export async function interceptList() {
  try { return await _post("/intercept/list", {}); }
  catch (e) { return { success: false, tasks: [], message: e.message }; }
}

export async function interceptItem(taskId) {
  try { return await _post("/intercept/item", { task_id: taskId }); }
  catch (e) { return { success: false, message: e.message }; }
}

/* Resume generation for one intercepted task (manual Run).

   `prompt` is the inpaint prompt override (or `null` to keep the
   workflow's original).
   `areaPrompts` is `{area_id: prompt}` for the multimask areas (empty
   object when the workflow has no `MultiAreaConditioning` node or
   when the user made no edits — the server still pushes the snapshot
   to ensure the reviewed state runs).
   `captureMode` is the current capture-mode checkbox state.  The
   server uses it for manual Run (overriding its stored
   `_CAPTURE_MODE` value if they differ — robust against the
   toggle-then-Run race).  Auto-run uses the server-side value; see
   `interceptSetModes`.

   The handler blocks for the full generation duration (typically
   20-60s) — the browser's fetch is a long-poll against the pgkit
   server's socket. */
export async function interceptRun(taskId, prompt, areaPrompts, captureMode) {
  try {
    return await _post("/intercept/run", {
      task_id: taskId,
      prompt: prompt === undefined ? null : prompt,
      area_prompts: areaPrompts || {},
      capture_mode: !!captureMode,
    });
  } catch (e) {
    return { success: false, message: e.message };
  }
}

export async function interceptDiscard(taskId) {
  try { return await _post("/intercept/discard", { task_id: taskId }); }
  catch (e) { return { success: false, message: e.message }; }
}

/* Sync the mode checkboxes to the server.  Both fields are optional;
   omitted ones leave server state unchanged.  The server returns the
   resulting state (which the poll also returns, so a missed echo
   self-heals). */
export async function interceptSetModes(autoRun, captureMode) {
  const body = {};
  if (autoRun !== undefined)     body.auto_run     = !!autoRun;
  if (captureMode !== undefined) body.capture_mode = !!captureMode;
  try {
    return await _post("/intercept/set_modes", body);
  } catch (e) {
    return { success: false, message: e.message };
  }
}

/* Send one captured image to the active Krita document.

   Repeatable — the same capture can be sent multiple times, each
   creating a new layer (with the same hash-suffixed name).  The
   captured entry stays in the interceptor's list after a Send. */
export async function interceptSendCaptured(taskId, index) {
  try {
    return await _post("/intercept/send_captured",
                       { task_id: taskId, index });
  } catch (e) {
    return { success: false, message: e.message };
  }
}

/* Remove one captured entry from the interceptor's list.  No daemon
   call — the entry is purely interceptor-side state. */
export async function interceptDeleteCaptured(taskId, index) {
  try {
    return await _post("/intercept/delete_captured",
                       { task_id: taskId, index });
  } catch (e) {
    return { success: false, message: e.message };
  }
}

/* Fetch one captured entry's b64.

   Used by the panel to render thumbnails (handle_item strips b64s to
   keep the 2-second poll cheap) and by the canvas preview when the
   user clicks a thumbnail body.  The browser caches `data:` URLs, so
   the preview fetch of an already-rendered thumbnail is a cache hit. */
export async function interceptCapturedImage(taskId, index) {
  try {
    return await _post("/intercept/captured_image",
                       { task_id: taskId, index });
  } catch (e) {
    return { success: false, message: e.message };
  }
}
"""