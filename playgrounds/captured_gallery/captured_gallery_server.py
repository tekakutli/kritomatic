"""Server-side proxy routes to the interceptor's captured-image
endpoints.

Every gallery route here does one thing: POST a JSON body to the
corresponding `/intercept/*` route on the interceptor's own HTTP
server (port from `pgruntime.ports.port_for("interceptor")`) and
return the response.  The gallery page itself never talks to the
interceptor directly — CORS between two localhost ports under the
pgkit hub's proxying would be a mess, and every proxy is a couple of
milliseconds.

Timeouts are per-endpoint:

  · /intercept/all_captured      →  10s (in-memory read)
  · /intercept/captured_image    →  10s (in-memory read)
  · /intercept/send_captured     →  90s (daemon paste; underlying
                                        daemon_client call uses a
                                        60s timeout, plus margin)
  · /intercept/delete_captured   →  10s (in-memory mutate)

A failure to reach the interceptor — refused connection, timeout,
non-2xx HTTP, non-JSON body — becomes a uniform
`{success: false, message: "..."}` response.  Callers in the
gallery's UI key off `success`, so the recovery flow is
uniform: status line shows the message, and after three consecutive
poll failures, the error banner appears above the grid.
"""

from __future__ import annotations

import json
import urllib.request
import urllib.error

from pgruntime.ports import port_for


INTERCEPTOR_BASE = f"http://127.0.0.1:{port_for('interceptor')}"

_TIMEOUT_LIST   = 10.0
_TIMEOUT_IMAGE  = 10.0
_TIMEOUT_SEND   = 90.0
_TIMEOUT_DELETE = 10.0


def _proxy(path: str, payload: dict, timeout: float) -> dict:
    """POST `payload` to `INTERCEPTOR_BASE + path`.  Never raises."""
    url = INTERCEPTOR_BASE + path
    try:
        data = json.dumps(payload or {}).encode("utf-8")
    except Exception as e:
        return {
            "success": False,
            "message": f"could not encode proxy payload: {e}",
        }

    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        return {
            "success": False,
            "message": f"interceptor HTTP {e.code}: {e.reason}",
        }
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", None) or str(e)
        return {
            "success": False,
            "message": f"interceptor unreachable: {reason}",
        }
    except TimeoutError:
        return {
            "success": False,
            "message": f"interceptor timed out after {timeout:.0f}s",
        }
    except Exception as e:
        return {
            "success": False,
            "message": f"proxy error: {e}",
        }

    if not raw:
        return {"success": True}
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        return {
            "success": False,
            "message": f"interceptor returned non-JSON: {e}",
        }


def handle_list(_payload):
    """All generations, metadata only.  Sorted newest-first by the
    interceptor (see handle_all_captured)."""
    return _proxy("/intercept/all_captured", {}, _TIMEOUT_LIST)


def handle_captured_image(payload):
    """One captured entry's b64.  Lazy-loaded per thumbnail."""
    payload = payload or {}
    return _proxy(
        "/intercept/captured_image",
        {
            "task_id": payload.get("task_id"),
            "index":   payload.get("index"),
        },
        _TIMEOUT_IMAGE,
    )


def handle_send_captured(payload):
    """Paste one capture into the active Krita document.

    Proxies to the interceptor's own handler — the paste logic, the
    layer-name disambiguation, and the crop/rotation parameters all
    stay there.  The gallery is a viewer plus a launcher; it does
    not duplicate the interceptor's paste behavior."""
    payload = payload or {}
    return _proxy(
        "/intercept/send_captured",
        {
            "task_id": payload.get("task_id"),
            "index":   payload.get("index"),
        },
        _TIMEOUT_SEND,
    )


def handle_delete_captured(payload):
    """Remove one capture from the interceptor's captured list.

    Proxies to the interceptor's own handler.  The gallery's UI
    triggers a refresh after success so the count in the generation
    header updates."""
    payload = payload or {}
    return _proxy(
        "/intercept/delete_captured",
        {
            "task_id": payload.get("task_id"),
            "index":   payload.get("index"),
        },
        _TIMEOUT_DELETE,
    )


ROUTES = {
    "/gallery/list":            handle_list,
    "/gallery/captured_image":  handle_captured_image,
    "/gallery/send_captured":   handle_send_captured,
    "/gallery/delete_captured": handle_delete_captured,
}