"""Core run logic.  FLUID module.

`_do_run` is the single function that executes an intercepted task
end-to-end: pushes multimask state, calls the daemon's
`comfy_resume_intercepted`, handles the response per mode (capture /
normal / outpaint), and stores the task's terminal state.

Two entry points:

  · `handle_run`  — browser's manual Run (long-polls `_do_run`).
  · `_run_async`  — auto-run background thread (fire-and-forget;
                    spawned by `handle_intake`).

The `expired` status is rejected just like `done` and `error`: the
daemon has already dropped the batch, so calling
`comfy_resume_intercepted` would fail with the same message.

All the "interesting" branching — capture vs paste vs outpaint,
auto-send vs store-for-later, failure-vs-success handling — lives
here.  It is the file most likely to be edited as the interceptor
gains new run modes or new paste behaviors.
"""

from __future__ import annotations

from pgruntime import daemon_client as krita_client

from .interceptor_server_state import (
    _TASKS, _LOCK, _log, _post_json,
)
from .interceptor_server_captured import _do_paste_captured


def _do_run(task_id, prompt_override, area_prompts, capture_mode):
    """Execute one intercepted task end-to-end.

    See the module docstring.  Called by both `handle_run` and
    `_run_async`.

    Returns a `{success, data, message}` dict.
    """
    if not isinstance(area_prompts, dict):
        area_prompts = {}

    # ---- Snapshot state, decide capture behavior, mark running ----
    with _LOCK:
        t = _TASKS.get(task_id)
        if t is None:
            return {"success": False, "message": "unknown task"}
        if t["status"] not in ("queued", "done", "error"):
            return {"success": False,
                    "message": f"task is {t['status']}"}
        t["status"] = "running"

        # Outpaint detection: mirror the daemon's routing logic so we
        # agree with it about which branch the workflow would take.
        params = t["payload"].get("params") or {}
        destination = params.get("DESTINATION")
        if destination is not None:
            is_outpaint = (destination == "playground")
        else:
            is_outpaint = params.get("OUTPAINT") is True

        # Always capture for inpaint and for capture mode; only defer
        # to the daemon's publish path for outpaint + normal mode.
        should_capture_in_daemon = capture_mode or not is_outpaint

        mm_url = t.get("multimask_url")
        mm_state = t.get("multimask_state")
        if isinstance(mm_state, dict):
            mm_state = {
                "globals": dict(mm_state.get("globals") or {}),
                "areas": [dict(a) for a in (mm_state.get("areas") or [])],
            }

    # ---- Multimask push (before resume) ----
    if mm_url and mm_state is not None:
        areas = mm_state.get("areas") or []
        for area in areas:
            aid = area.get("id")
            if aid and aid in area_prompts:
                area["prompt"] = str(area_prompts[aid])
        updated_state = {
            "globals": mm_state.get("globals") or {},
            "areas": areas,
        }
        try:
            _post_json(
                mm_url.rstrip("/") + "/state",
                {
                    "op": "set",
                    "state": updated_state,
                    # masks intentionally omitted — multimask's _masks
                    # dict keeps its originals; /mask re-transforms
                    # correctly at ComfyUI execution time.
                },
                timeout=10.0,
            )
        except Exception as e:
            _log(f"multimask push failed for {task_id[:8]}: {e}")
            with _LOCK:
                tt = _TASKS.get(task_id)
                if tt is not None:
                    tt["status"] = "error"
                    tt["message"] = f"multimask push failed: {e}"
            return {
                "success": False,
                "message": f"multimask push failed: {e}",
            }
        _log(f"multimask state pushed for {task_id[:8]} "
             f"({len(areas)} area(s))")

    # ---- Resume daemon ----
    _log(f"run {task_id[:8]} capture={capture_mode} "
         f"is_outpaint={is_outpaint} "
         f"daemon_capture={should_capture_in_daemon} "
         f"prompt={(prompt_override or '')[:40]!r}")

    resp = krita_client.send({
        "type": "comfy_resume_intercepted",
        "batch_id": task_id,
        "prompt_override": prompt_override,
        "capture_mode": should_capture_in_daemon,
    }, timeout=600.0)

    # ---- Handle daemon failure ----
    if not krita_client.is_success(resp):
        msg = resp.get("message")
        if not msg:
            data = resp.get("data")
            if isinstance(data, dict):
                msg = data.get("message")
        msg = msg or "unknown"
        with _LOCK:
            t = _TASKS.get(task_id)
            if t is not None:
                t["status"] = "error"
                t["message"] = msg
        return {"success": False, "message": msg}

    # ---- Daemon succeeded ----
    data = resp.get("data") or {}
    captured = list(data.get("captured") or [])

    # Snapshot payload for auto-send (needs paste_config + crop_bounds
    # + output_rotation).  Doing this under the lock, then releasing
    # before the network sends, keeps the lock uncontended during the
    # ~10-50 ms per-entry paste calls.
    with _LOCK:
        t = _TASKS.get(task_id)
        if t is None:
            return {"success": False, "message": "task was removed"}
        task_payload_snapshot = dict(t["payload"])

    # ---- Branch on mode ----
    if capture_mode:
        # User capture mode: store captures, no auto-send.
        msg = f"Captured {len(captured)} image(s)"
        data_public = dict(data)
        data_public.pop("captured", None)

    elif not should_capture_in_daemon:
        # Outpaint workflow in normal mode — daemon published to the
        # outpaint playground.  No captures to store; pass the
        # response through.
        msg = resp.get("message", "") or "Outpaint published"
        data_public = data

    else:
        # Inpaint workflow in normal mode: capture then auto-send.
        send_results = []
        all_layer_names = []
        for i, entry in enumerate(captured):
            res = _do_paste_captured(
                {"payload": task_payload_snapshot}, entry,
            )
            send_results.append({
                "index":        i,
                "success":      bool(res.get("success")),
                "layer_names":  list(res.get("layer_names") or []),
                "message":      res.get("message", ""),
            })
            if res.get("success"):
                all_layer_names.extend(res.get("layer_names") or [])

        sent_count = sum(1 for s in send_results if s["success"])
        total = len(captured)

        data_public = dict(data)
        data_public.pop("captured", None)
        data_public["auto_sent"] = True
        data_public["sent"] = send_results
        data_public["layer_names"] = all_layer_names
        data_public["output_count"] = len(all_layer_names)

        if total == 0:
            msg = "Captured 0 image(s)"
        elif sent_count == total:
            msg = f"Pasted {len(all_layer_names)} layer(s)"
        elif sent_count > 0:
            msg = f"Pasted {sent_count}/{total}"
        else:
            msg = f"Captured {total} but none pasted"

        _log(f"run {task_id[:8]} auto-send {sent_count}/{total}")

    # ---- Store final state ----
    with _LOCK:
        t = _TASKS.get(task_id)
        if t is not None:
            if captured:
                t["captured"] = captured
            t["status"] = "done"
            t["message"] = msg
            t["result"] = data_public

    return {"success": True, "data": data_public, "message": msg}


def handle_run(payload):
    """Browser's manual Run — long-polls `_do_run`.

    `capture_mode` is still read from the request (not from
    `_CAPTURE_MODE`) so that a toggle-then-Run race resolves in the
    client's favour: the client sends whatever state the checkbox
    was in when the user clicked.  Auto-run uses the server-side
    `_CAPTURE_MODE` (see `_run_async`) because there is no client
    input at intake time.
    """
    payload = payload or {}
    task_id = payload.get("task_id")
    area_prompts = payload.get("area_prompts") or {}
    capture_mode = bool(payload.get("capture_mode", False))
    if not isinstance(area_prompts, dict):
        area_prompts = {}
    prompt_override = payload.get("prompt")
    return _do_run(task_id, prompt_override, area_prompts, capture_mode)


def _run_async(task_id, prompt_override, area_prompts, capture_mode):
    """Auto-run thread target — fire-and-forget wrapper around _do_run.

    Catches any exception so a bug in `_do_run` cannot crash the
    thread silently; on exception, the task flips to error with a
    diagnostic message.  (Normally `_do_run` handles its own failures
    and sets status appropriately — this is defense in depth.)
    """
    try:
        res = _do_run(task_id, prompt_override, area_prompts, capture_mode)
        _log(f"auto-run {task_id[:8]} finished: "
             f"{res.get('message', '') or '(no message)'}")
    except Exception as e:
        import traceback
        print("[interceptor] auto-run raised:", flush=True)
        traceback.print_exc()
        _log(f"auto-run {task_id[:8]} raised: {e}")
        with _LOCK:
            t = _TASKS.get(task_id)
            if t is not None:
                t["status"] = "error"
                t["message"] = f"auto-run raised: {e}"