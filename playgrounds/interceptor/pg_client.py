"""HTTP bridge to the interceptor server.

Every action is a fetch to a Python route; the server talks to the
daemon over the kritomatic TCP socket and (when the workflow uses
multimask) to the multimask playground over HTTP.

`interceptRun` now carries the per-area prompt overrides alongside
the inpaint prompt override.  The server pushes them to multimask
before calling `comfy_resume_intercepted` on the daemon.  See
`interceptor_server.handle_run`'s module docstring for the ordering
and failure semantics.

`interceptRun` also carries `captureMode` — when true, the daemon
returns the raw images and the interceptor stores them for later
individual Send.  The client does not need to know any of the
capture plumbing beyond this flag; the resulting captured entries
come back via `/intercept/item` and are acted on via
`interceptSendCaptured` / `interceptDeleteCaptured` /
`interceptCapturedImage`.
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

/* Resume generation for one intercepted task.

   `prompt` is the inpaint prompt override (or `null` to keep the
   workflow's original).
   `areaPrompts` is `{area_id: prompt}` for the multimask areas (empty
   object when the workflow has no `MultiAreaConditioning` node or
   when the user made no edits — the server still pushes the snapshot
   to ensure the reviewed state runs).
   `captureMode` is the global capture-mode toggle from the panel.  When
   true, the daemon returns the raw images in `data.captured` and does
   NOT paste or publish to outpaint; the server stores them and the
   user sends them individually from the Captured section.

   The handler blocks for the full generation duration (typically
   20-60s) — the browser's fetch is a long-poll against the pgkit
   server's socket, matching the original interceptor's blocking-Run
   UX. */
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