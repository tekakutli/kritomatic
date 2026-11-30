"""HTTP bridge from the gallery's browser page to its own server.

Every gallery route proxies to an interceptor route; this module
just does the POST/JSON round-trip.  If the server is up but the
interceptor is down, the server-side proxy returns
`{success: false, message: "interceptor unreachable: ..."}` and the
callers in cg_ui.js surface that message to the user.

There is no retry and no caching here.  The poll loop handles
recovery; per-action failures are shown to the user and left as
manual retries.
"""

CLIENT_JS = r"""
async function _post(url, body) {
  try {
    const res = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    if (!res.ok) {
      return { success: false, message: "HTTP " + res.status };
    }
    return await res.json();
  } catch (e) {
    return { success: false, message: e.message || String(e) };
  }
}

export async function galleryList() {
  return _post("/gallery/list", {});
}

export async function galleryCapturedImage(taskId, index) {
  return _post("/gallery/captured_image",
               { task_id: taskId, index });
}

export async function gallerySendCaptured(taskId, index) {
  return _post("/gallery/send_captured",
               { task_id: taskId, index });
}

export async function galleryDeleteCaptured(taskId, index) {
  return _post("/gallery/delete_captured",
               { task_id: taskId, index });
}
"""