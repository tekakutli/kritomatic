"""Discard and cancel handlers.  STABLE module.

These are the two ways a queued task transitions to a terminal state
without running:
  · discard — user-initiated (browser clicks Discard).
  · cancel  — daemon-initiated (user clicked Cancel-All in docker).

Both are idempotent.  Both only flip `queued` tasks.  Both leave
`running` and `done` tasks alone — including `done` tasks with
captures, which belong to the interceptor, not the daemon.

The semantics here have been stable since the first release and are
unlikely to grow: "the task didn't run, or was dropped before it
could" is a small, closed set of behaviors.
"""

from __future__ import annotations

from pgruntime import daemon_client as krita_client

from .interceptor_server_state import _TASKS, _LOCK, _log


def handle_discard(payload):
    """Discard a queued task, telling the daemon to drop its record.

    Idempotent from the daemon's perspective: it returns
    `{success: true}` even if the record was already gone, so this
    handler can always call it without checking.  No multimask or
    controlnets interaction — discard means "do not run", so no state
    is pushed.

    Auto-run tasks are typically not discardable (they flip from
    queued to running almost instantly), but the guard is the same as
    before — status must be exactly `queued`.
    """
    task_id = (payload or {}).get("task_id")
    with _LOCK:
        t = _TASKS.get(task_id)
        if t is None:
            return {"success": False, "message": "unknown task"}
        if t["status"] != "queued":
            return {"success": False,
                    "message": f"task is {t['status']}"}
        t["status"] = "cancelled"
        t["message"] = "discarded by user"

    krita_client.send({
        "type": "comfy_discard_intercepted",
        "batch_id": task_id,
    }, timeout=10.0)
    _log(f"discard {task_id[:8]}")
    return {"success": True}


def handle_cancel(payload):
    """Mark the task cancelled.  Called by the daemon when the user
    clicked Cancel-All in the docker.

    Idempotent: unknown tasks and already-non-queued tasks are treated
    as success.  A `{task_id: null}` broadcast cancels every queued
    task (used when the daemon cancel had no specific batch id in
    mind).

    Note: `done` tasks with captured entries are NOT affected by
    cancel.  The daemon has already popped the batch at resume time,
    so `comfy_cancel` never finds it and never invokes this handler
    for such a task.
    """
    task_id = (payload or {}).get("task_id")

    with _LOCK:
        if not task_id:
            # Cancel-all propagation.
            for tt in _TASKS.values():
                if tt["status"] == "queued":
                    tt["status"] = "cancelled"
                    tt["message"] = "cancelled by daemon"
            _log("cancel (all)")
            return {"success": True, "message": "cleared queued tasks"}

        t = _TASKS.get(task_id)
        if t is None:
            _log(f"cancel {task_id[:8]} (already gone)")
            return {"success": True,
                    "message": "unknown or already gone"}
        if t["status"] == "queued":
            t["status"] = "cancelled"
            t["message"] = "cancelled by daemon"
    _log(f"cancel {task_id[:8]}")
    return {"success": True}