"""Captured-image actions.  MIXED stability module.

`handle_delete_captured` and `handle_captured_image` are frozen:
they manipulate the interceptor-local captured list and return
metadata, nothing more.  `handle_send_captured` and
`_do_paste_captured` are more likely to grow (new Send options, new
paste parameters) and are the primary reasons this module exists as
its own file.

`_do_paste_captured` is shared between `handle_send_captured`
(direct user Send) and `interceptor_server_run._do_run`'s auto-send
path.  It takes the task dict and one captured entry, so it works
without holding the task lock and without an index.

Capture storage
===============
The captured entries themselves (`_TASKS[tid]["captured"]`) are
managed by the run path — see `interceptor_server_run._do_run`.
This module only reads them.

`handle_all_captured` (added)
=============================
Returns metadata for every task that has captured entries — the
data source for the `captured_gallery` playground.  b64s are
stripped, same as `handle_item`; the gallery fetches them lazily
via `/intercept/captured_image` (proxied through the gallery's own
server).  The gallery is a viewer — mutations (Send, Delete) still
go through this module's other handlers via proxy.
"""

from __future__ import annotations

from pgruntime import daemon_client as krita_client

from .interceptor_server_state import _TASKS, _LOCK, _log


def _do_paste_captured(task, entry):
    """Call the daemon's comfy_paste_captured for one captured entry.

    `task` is a dict with at least `{"payload": {...}}` — either the
    live task dict (read under lock by `handle_send_captured`) or a
    shallow snapshot of one (used by `_do_run`'s auto-send so the
    lock can be released before the network call).

    `entry` is one captured entry: `{hash, b64, width, height, name,
    node_id}`.

    The layer name is `"{paste_config.name or 'Interceptor'}
    ({hash[:8]})"` — the hash suffix disambiguates different captures
    from the same task while keeping multiple sends of the same
    capture identifiably related in the layer tree.

    Returns `{success, message, layer_names, output_count}` — same
    shape as the daemon's `comfy_paste_captured` response plus
    nothing extra.
    """
    paste_config = dict(task["payload"].get("paste_config") or {})
    base_name = paste_config.get("name") or "Interceptor"
    hash_suffix = (entry.get("hash") or "captured")[:8]
    paste_config["name"] = f"{base_name} ({hash_suffix})"

    crop_bounds = task["payload"].get("crop_bounds")
    if not crop_bounds:
        return {
            "success": False,
            "message": "task has no crop_bounds to paste at",
            "layer_names": [],
        }
    output_rotation = task["payload"].get("output_rotation") or 0.0

    resp = krita_client.send({
        "type":            "comfy_paste_captured",
        "image_b64":       entry.get("b64", ""),
        "crop_bounds":     list(crop_bounds),
        "output_rotation": float(output_rotation),
        "paste_config":    paste_config,
    }, timeout=60.0)

    if not krita_client.is_success(resp):
        return {
            "success": False,
            "message": resp.get("message") or "paste failed",
            "layer_names": [],
        }

    data = resp.get("data") or {}
    return {
        "success":      True,
        "message":      resp.get("message", "Pasted"),
        "layer_names":  list(data.get("layer_names") or []),
        "output_count": int(data.get("output_count", 0)),
    }


def handle_send_captured(payload):
    """Paste one captured image into the active Krita document.

    Repeatable — the same capture can be sent multiple times, each
    creating a new layer (with the same hash-suffixed name; Krita
    permits duplicate layer names).  The captured entry is NOT
    popped after the send: repeat-sending is a design goal.

    Thin wrapper over `_do_paste_captured`.  The index lookup happens
    under the lock; the actual daemon call happens outside the lock.
    """
    payload = payload or {}
    task_id = payload.get("task_id")
    index = payload.get("index")

    with _LOCK:
        t = _TASKS.get(task_id)
        if t is None:
            return {"success": False, "message": "unknown task"}
        captured = t.get("captured") or []
        if not isinstance(index, int) or index < 0 or index >= len(captured):
            return {"success": False,
                    "message": "captured index out of range"}
        entry = captured[index]
        task_payload_snapshot = dict(t["payload"])

    res = _do_paste_captured(
        {"payload": task_payload_snapshot}, entry,
    )
    if res["success"]:
        _log(f"send_captured {task_id[:8]}[{index}] "
             f"-> {res['layer_names']}")
    else:
        _log(f"send_captured {task_id[:8]}[{index}] "
             f"failed: {res['message']}")
    return res


def handle_delete_captured(payload):
    """Remove one captured entry from the interceptor's local list.

    No daemon call — the daemon has no record of captured entries;
    they are entirely interceptor-side state.  The deletion is
    immediate and irreversible; the user gets no undo.
    """
    payload = payload or {}
    task_id = payload.get("task_id")
    index = payload.get("index")

    with _LOCK:
        t = _TASKS.get(task_id)
        if t is None:
            return {"success": False, "message": "unknown task"}
        captured = t.get("captured") or []
        if not isinstance(index, int) or index < 0 or index >= len(captured):
            return {"success": False,
                    "message": "captured index out of range"}
        del captured[index]
        t["captured"] = captured
        remaining = len(captured)
    _log(f"delete_captured {task_id[:8]}[{index}] "
         f"({remaining} remaining)")
    return {"success": True, "remaining": remaining}


def handle_captured_image(payload):
    """Return the b64 of one captured entry.

    Called by the panel when rendering a thumbnail (lazy fetch — the
    item endpoint strips b64s from its response to keep the 2-second
    poll cheap), and by the canvas preview when the user clicks a
    thumbnail body.
    """
    payload = payload or {}
    task_id = payload.get("task_id")
    index = payload.get("index")

    with _LOCK:
        t = _TASKS.get(task_id)
        if t is None:
            return {"success": False, "message": "unknown task"}
        captured = t.get("captured") or []
        if not isinstance(index, int) or index < 0 or index >= len(captured):
            return {"success": False,
                    "message": "captured index out of range"}
        entry = captured[index]
        return {
            "success": True,
            "b64":    entry.get("b64", ""),
            "width":  int(entry.get("width") or 0),
            "height": int(entry.get("height") or 0),
        }


def handle_all_captured(_payload):
    """Return metadata for every task that has captured entries.

    Added for the `captured_gallery` playground.  Sorted newest
    first.  b64s are stripped — the gallery fetches them lazily via
    `/intercept/captured_image` (which the gallery proxies to on
    demand).  Same rationale as `handle_item`: keep the poll light
    when there are many captures.

    Response shape::

        {
          "success": True,
          "tasks": [
            {
              "task_id":       "<batch_id>",
              "workflow_name": "<workflow>",
              "source_label":  "<source>",
              "received_at":   <float unix seconds>,
              "status":        "queued|running|done|error|...",
              "captured": [
                {"hash","width","height","name","node_id"},
                ...
              ]
            },
            ...
          ]
        }

    Tasks with zero captured entries are omitted; the gallery would
    render empty borders otherwise.
    """
    with _LOCK:
        tasks = []
        for tid, t in _TASKS.items():
            captured = t.get("captured") or []
            if not captured:
                continue
            captured_public = [
                {
                    "hash":    e.get("hash", ""),
                    "width":   int(e.get("width") or 0),
                    "height":  int(e.get("height") or 0),
                    "name":    e.get("name", ""),
                    "node_id": e.get("node_id", ""),
                }
                for e in captured
            ]
            tasks.append({
                "task_id":       tid,
                "workflow_name": t["payload"].get("workflow_name", ""),
                "source_label":  t.get("source_label", ""),
                "received_at":   t["received_at"],
                "status":        t["status"],
                "captured":      captured_public,
            })
        tasks.sort(key=lambda x: -x["received_at"])

    return {"success": True, "tasks": tasks}