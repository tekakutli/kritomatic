"""Intake, list, and item handlers.  STABLE module.

These mirror the daemon's payload shape: the intake handler accepts
the exact dict the daemon's `_post_intake` sends, stores it verbatim,
and returns a one-line success.  The list and item handlers return
that shape back to the browser without transformation (except for
stripping b64s from `captured`, which keeps the 2-second poll cheap).

Changes here happen when the daemon adds new payload fields or when
`/intercept/item` needs a new top-level key.  Neither is expected
often.  Everything else — the run logic, captured-image actions,
mode toggles — lives in sibling modules.

Auto-run
========
`handle_intake` reads the server-owned mode flags via
`state.get_modes()` and, when auto-run is on, spawns a background
thread (defined in `interceptor_server_run._run_async`) to process
the task immediately.  The thread is daemon-scoped and dies with
the pgkit server process.

The auto-run thread's capture-mode argument is `_CAPTURE_MODE` at
intake time.  Toggling capture-mode while the thread is mid-run has
no effect on that run — same as toggling it during a manual Run
(local Run uses the checkbox state at click time; auto-run uses the
flag at intake time).

Task expiry
===========
`handle_list` cross-references the daemon's live `intercepted_batches`
registry on every poll and marks locally-`queued` tasks as `expired`
when the daemon's 15-minute sweep has dropped them.  Only `queued`
tasks are flipped — `done` tasks with captures stay `done` forever
(captures belong to the interceptor, not the daemon).

A daemon-unreachable response is treated as "unknown" and does NOT
mass-expire tasks — a transient blip must not falsely retire every
queued task.
"""

from __future__ import annotations

import threading
import time

from pgruntime import daemon_client as krita_client

from .interceptor_server_state import (
    _TASKS, _LOCK, _log, _gc,
)
from . import interceptor_server_state as state


def handle_intake(payload):
    """Receive one intercepted task from the daemon.

    See the module docstring.  `_run_async` is imported lazily (inside
    the function) so the intake→run→captured→state chain starts at
    call time rather than at import time.  This is not strictly
    necessary — there is no cycle — but it keeps the import graph
    shallow and makes the dependency explicit at the call site.
    """
    payload = payload or {}
    task_id = payload.get("task_id")
    inner = payload.get("payload")
    if not task_id or not isinstance(inner, dict):
        return {"success": False, "message": "bad intake shape"}

    source_label = payload.get("source_label") or "daemon"

    # Optional multimask snapshot, sent as a sibling of `payload`.
    mm = payload.get("multimask")
    mm_url = None
    mm_state = None
    mm_masks: dict = {}
    if isinstance(mm, dict):
        url = mm.get("url")
        if isinstance(url, str) and url.strip():
            mm_url = url.strip()
        state_dict = mm.get("state")
        if isinstance(state_dict, dict):
            mm_state = state_dict
        masks = mm.get("masks")
        if isinstance(masks, dict):
            mm_masks = {
                k: v for k, v in masks.items()
                if isinstance(k, str) and isinstance(v, str)
            }

    # Optional controlnets snapshot, sent as a sibling of `payload`.
    cn = payload.get("controlnets")
    cn_url = None
    cn_state = None
    cn_images: dict = {}
    if isinstance(cn, dict):
        url = cn.get("url")
        if isinstance(url, str) and url.strip():
            cn_url = url.strip()
        state_dict = cn.get("state")
        if isinstance(state_dict, dict):
            cn_state = state_dict
        images = cn.get("images")
        if isinstance(images, dict):
            cn_images = {
                k: v for k, v in images.items()
                if isinstance(k, str) and isinstance(v, str)
            }

    paste_config = inner.get("paste_config") or {}
    if not isinstance(paste_config, dict):
        paste_config = {}

    with _LOCK:
        if task_id in _TASKS:
            return {
                "success": False,
                "message": "task_id already exists",
            }
        _TASKS[task_id] = {
            "task_id": task_id,
            "source_label": source_label,
            "received_at": time.time(),
            "status": "queued",
            "payload": {
                "canvas_b64":      inner.get("canvas_b64", ""),
                "selection_b64":   inner.get("selection_b64", ""),
                "context_b64":     inner.get("context_b64", ""),
                "prompt":          inner.get("prompt", ""),
                "workflow_name":   inner.get("workflow_name", ""),
                "params":          inner.get("params", {}) or {},
                "crop_bounds":     inner.get("crop_bounds"),
                "output_rotation": inner.get("output_rotation", 0.0),
                "paste_config":    dict(paste_config),
                "warnings":        inner.get("warnings", []) or [],
            },
            "multimask_url":   mm_url,
            "multimask_state": mm_state,
            "multimask_masks": mm_masks,
            "controlnets_url":   cn_url,
            "controlnets_state": cn_state,
            "controlnets_images": cn_images,
            "captured": [],
            "result":  None,
            "message": "",
            "auto_run": False,
        }
        # Read mode flags under the same lock that protects _TASKS so
        # auto_run_now and auto_capture are consistent with the
        # task's insertion.  get_modes() does not acquire _LOCK —
        # safe to call here.
        modes = state.get_modes()
        auto_run_now = modes["auto_run"]
        auto_capture = modes["capture_mode"]
        if auto_run_now:
            _TASKS[task_id]["auto_run"] = True

    _gc()
    _log(f"intake {task_id[:8]} from {source_label!r}"
         + (f" (multimask: {len((mm_state or {}).get('areas') or [])} area(s))"
            if mm_state is not None else "")
         + (f" (controlnets: {len((cn_state or {}).get('controlnets') or [])} entr(ies))"
            if cn_state is not None else "")
         + (" [auto-run]" if auto_run_now else ""))

    if auto_run_now:
        # Lazy import to keep the module import graph shallow; there
        # is no actual cycle (run → captured → state; intake → state
        # and intake → run; no reverse edges), but naming the
        # dependency at the call site documents it.
        from .interceptor_server_run import _run_async
        threading.Thread(
            target=_run_async,
            args=(task_id, None, {}, auto_capture),
            name=f"interceptor-autorun-{task_id[:8]}",
            daemon=True,
        ).start()

    return {"success": True, "task_id": task_id}


def handle_list(_payload):
    """Return a summary of every tracked task plus the current mode
    state.

    See the module docstring, "Task expiry".  The mode flags are
    included in the response so the client can mirror them via the
    same 2-second poll that keeps the task list fresh.
    """
    # Ask the daemon which intercept batches it still considers alive.
    daemon_responded = False
    daemon_ids: set = set()
    try:
        resp = krita_client.send({"type": "comfy_status"}, timeout=3.0)
        if krita_client.is_success(resp):
            daemon_responded = True
            data = resp.get("data") or {}
            for entry in (data.get("intercepted_batches") or []):
                if isinstance(entry, dict):
                    tid = entry.get("batch_id")
                    if isinstance(tid, str) and tid:
                        daemon_ids.add(tid)
    except Exception as e:
        _log(f"list: daemon probe failed: {e}")
        daemon_responded = False

    with _LOCK:
        if daemon_responded:
            for tid, t in list(_TASKS.items()):
                if t["status"] == "queued" and tid not in daemon_ids:
                    t["status"] = "expired"
                    t["message"] = (
                        "expired in daemon "
                        "(intercepted-batch timeout, 15 min)"
                    )
                    _log(f"expired {tid[:8]} "
                         f"(not in daemon's intercepted_batches)")

        tasks = [
            {
                "task_id":       t["task_id"],
                "source_label":  t["source_label"],
                "workflow_name": t["payload"].get("workflow_name", ""),
                "received_at":   t["received_at"],
                "status":        t["status"],
                "has_result":    t["result"] is not None,
                "has_multimask": t.get("multimask_state") is not None,
                "has_controlnets": t.get("controlnets_state") is not None,
                "captured_count": len(t.get("captured") or []),
                "auto_run":      bool(t.get("auto_run")),
            }
            for t in sorted(_TASKS.values(),
                            key=lambda x: -x["received_at"])
        ]

    return {
        "success": True,
        "tasks": tasks,
        **state.get_modes(),
    }


def handle_item(payload):
    task_id = (payload or {}).get("task_id")
    with _LOCK:
        t = _TASKS.get(task_id)
        if t is None:
            return {"success": False, "message": "unknown task"}
        item = {
            "task_id":      t["task_id"],
            "source_label": t["source_label"],
            "received_at":  t["received_at"],
            "status":       t["status"],
            "payload":      t["payload"],
            "result":       t["result"],
            "message":      t["message"],
            "auto_run":     bool(t.get("auto_run")),
        }
        if t.get("multimask_state") is not None:
            item["multimask"] = {
                "url":   t.get("multimask_url"),
                "state": t.get("multimask_state"),
                "masks": t.get("multimask_masks") or {},
            }
        else:
            item["multimask"] = None
        if t.get("controlnets_state") is not None:
            item["controlnets"] = {
                "url":    t.get("controlnets_url"),
                "state":  t.get("controlnets_state"),
                "images": t.get("controlnets_images") or {},
            }
        else:
            item["controlnets"] = None
        captured_public = []
        for entry in (t.get("captured") or []):
            captured_public.append({
                "hash":    entry.get("hash", ""),
                "width":   int(entry.get("width") or 0),
                "height":  int(entry.get("height") or 0),
                "name":    entry.get("name", ""),
                "node_id": entry.get("node_id", ""),
            })
        item["captured"] = captured_public
        return {"success": True, "task": item}