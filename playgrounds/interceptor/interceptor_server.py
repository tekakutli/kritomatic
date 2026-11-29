"""HTTP routes for the interceptor playground.

The interceptor sits between the daemon's `comfy_generate` (in
intercept mode) and the user.  When intercept mode is on, the daemon
prepares the workflow — reads the canvas / selection / context pixels
out of Krita, uploads them as assets, substitutes the graph — and then,
instead of submitting to ComfyUI, POSTs the prepared snapshot to this
playground's `/intercept/intake`.  The user reviews the snapshot in
the browser, optionally edits the prompt and (when the workflow uses
multimask) the per-area prompts, and clicks Run.  This playground
calls `comfy_resume_intercepted` on the daemon, which submits the
prepared graph, polls to completion, and downloads the result.

Two independent modes determine what happens to the downloaded
images AND when the generation is triggered:

  · **Auto-run** (`_AUTO_RUN`).  When enabled, incoming tasks are
    processed immediately on intake by a background thread — no
    manual Run click needed.  When disabled (default), tasks sit
    queued until the user clicks Run.

  · **Capture mode** (`_CAPTURE_MODE`).  When enabled, the daemon
    returns raw images to be stored in the Captured section, and the
    user Sends them individually (repeatable).  When disabled, the
    server auto-Sends every capture immediately (visible outcome
    matches the old paste path).  Outpaint workflows ignore capture
    mode and always publish to the outpaint playground in normal
    mode — see "Capture mode" below.

Both modes are server-owned.  The client mirrors them via the poll
loop and toggles them via `/intercept/set_modes`.  This is required
for auto-run (the server needs to know the mode without any client
input at intake time) and simplifies capture-mode state to a single
source of truth.

Routes
======
    POST /intercept/intake            daemon → here: new intercepted task
                                      (auto-runs immediately if enabled)
    POST /intercept/list              browser poll: summary of all tasks,
                                      plus current mode state
                                      (`auto_run`, `capture_mode`).
                                      Also cross-references the daemon's
                                      live `intercepted_batches` registry
                                      to mark locally-queued tasks as
                                      `expired` when the daemon's 15-min
                                      intercept timeout has swept them.
    POST /intercept/item              browser: full task body incl. payload
    POST /intercept/run               browser → daemon: push multimask state,
                                      then resume generation
    POST /intercept/discard           browser → daemon: drop the batch
    POST /intercept/cancel            daemon → here (best-effort): user
                                      clicked Cancel-All in the docker;
                                      drop the task
    POST /intercept/set_modes         browser: toggle auto_run and/or
                                      capture_mode (server state)
    POST /intercept/send_captured     browser → daemon: paste a single
                                      captured image into the active doc
    POST /intercept/delete_captured   browser: remove one entry from the
                                      local captured list (no daemon call)
    POST /intercept/captured_image    browser: fetch the b64 of one
                                      captured image (for thumbnails
                                      and preview)

The `/intercept/cancel` route is idempotent: unknown tasks (already
resumed, already discarded, never seen) return `{success: true}` so
the daemon's best-effort POST never has to care about ordering.

Task identity
=============
`task_id` **is** the daemon's `InterceptedBatch.batch_id` (e.g.
`intercept_a1b2c3d4e5f6`).  This makes the interceptor's local task
list and the daemon's `_intercepted_batches` dict the same set of
keys: reconciliation is a key-set comparison, not a content match.

Task expiry
===========
The daemon sweeps `_intercepted_batches` every 300 s and drops
entries older than `INTERCEPT_TIMEOUT_SEC` (900 s, 15 min).  Before
this cross-reference existed, an intercepted task that sat idle for
15+ min without being run or discarded would remain visible in the
interceptor's panel as `queued` forever.  Clicking Run would then
fail with the daemon's `"batch expired or unknown"` — accurate but
15-minutes-late and confusing.

`handle_list` now polls the daemon's `comfy_status` on every
browser 2-second tick and, when the daemon answered successfully,
marks any locally-`queued` task whose `task_id` is not in the
daemon's `intercepted_batches` list as `expired`.  The panel renders
`expired` with its own status colour and a
`"re-intercept from the docker"` message.

Only tasks whose status is exactly `queued` are flipped — a task
that is already `running`, `done`, or `error` is left alone.  In
particular, a task that has been captured (status `done`,
`captured` non-empty) is left intact even though the daemon no
longer lists its batch: captured images are the interceptor's
property, not the daemon's, and they survive the daemon's sweep.
A daemon-unreachable response is treated as "unknown" and does NOT
mass-expire tasks — a transient blip must not falsely retire every
queued task.  The next poll after the daemon comes back will detect
real expiry.

`comfy_status` internally calls the daemon's
`_sweep_expired_intercepts`, so each interceptor poll also keeps the
daemon's own sweep current within the interceptor's 2-second cadence
— much tighter than the daemon's default 300-second sweep tick.

Payload shape
=============
The daemon sends one `payload` dict per task plus OPTIONAL
`multimask` and `controlnets` siblings:

    {
      "payload": {
        "canvas_b64":      <base64 PNG>,
        "selection_b64":   <base64 PNG, grayscale mask>,
        "context_b64":     <base64 PNG, grayscale mask>,
        "prompt":          <current prompt>,
        "workflow_name":   <slug>,
        "params":          {<param title>: <value>, ...},
        "crop_bounds":     [x, y, w, h],
        "output_rotation": <float>,
        "paste_config":    {<paste config dict from workflow>},
        "warnings":        [<string>, ...],
      },
      "multimask": {                # omitted when workflow has no
                                    # MultiAreaConditioning node
        "url": "<multimask base url>",
        "state": {
          "globals": {...},
          "areas": [                # each area has id, name, prompt,
                                    # strength, use_tagger, mask: {hash,
                                    # width, height}, ...
            ...
          ],
        },
        "masks": {<hash>: <b64>},   # transformed PNG per area
      },
      "controlnets": {              # omitted when workflow has no
                                    # ControlNetsConditioning node
        "url": "<controlnets base url>",
        "state": {
          "controlnets": [
            {"id": str, "name": str,
             "image": {"hash": str, "width": int, "height": int}},
            ...
          ],
          "apply_enabled": {<apply_title>: bool},
          "version":       str,
        },
        "images": {<hash>: <b64>},  # transformed PNG per entry
      },
    }

`canvas_b64` is what the model sees as input (rotated + cropped for
theta≠0, raw when the inpaint playground was not running at prepare
time).  `selection_b64` and `context_b64` are the two masks the
workflow will consume.

`multimask.masks` and `controlnets.images` are in the SAME frame as
`canvas_b64` — the daemon fetched them via the respective
playground's per-hash route, which auto-transforms to the prepared
crop.  Overlaying them on `canvas_b64` at 1:1 is aligned.

`payload.params` includes `DESTINATION` (and/or `OUTPAINT`) when the
originating workflow declared them, which is how the run path
detects an outpaint workflow.

`paste_config` is used by the capture-mode Send path and by the
normal-mode auto-send path; it snapshots the workflow's `[paste]`
block at intake time so a Send later on uses exactly the config the
reviewer saw.

Multimask push-on-run
=====================
The only piece of state the interceptor pushes to a service OTHER
than the daemon is the multimask area prompts.  On every run
(manual or auto), the flow is:

    1. Build an updated state from the snapshot with any per-area
       prompt edits applied.
    2. POST `{"op": "set", "state": <updated>}` to `<multimask_url>/state`.
       **No `masks` field** — multimask's `_masks` dict keeps its
       originals, so `/mask` re-transforms correctly at ComfyUI
       execution time.
    3. Call the daemon's `comfy_resume_intercepted`.

Step 2 runs UNCONDITIONALLY when a snapshot exists, even if the user
made no edits.  The snapshot is the source of truth for this run — if
the user (or another tab) changed multimask between intercept and
Run, the snapshot still wins, matching "what you reviewed is what
runs".

For auto-run, there ARE no per-area prompt edits (the user never got
a chance to review), so `area_prompts` is empty and step 2 pushes
the snapshot back unchanged.  Same rationale — the snapshot is
authoritative.

If step 2 fails (multimask unreachable, `/state` rejected), the run
aborts before the daemon is called.  The local task flips to `error`
so the user can retry.

Capture mode
============
When capture mode is on, the daemon returns the raw images as
`data.captured`.  The interceptor stores them on the task and does
NOT auto-Send.  The user Sends from the Captured section.

When capture mode is off:
  · For inpaint workflows, the interceptor still requests captures
    from the daemon, then auto-Sends every captured entry
    immediately (visible outcome matches the old paste path).
  · For outpaint workflows, the interceptor passes capture_mode=False
    to the daemon and lets it publish to the outpaint playground
    via `outpaint_result` events.  No captures stored; the Captured
    section stays empty.

The inpaint/outpaint distinction is read from the task's
`payload.params` (`DESTINATION` wins if present; else `OUTPAINT`).
Mirroring the daemon's routing logic here keeps the two in sync
without the interceptor needing to know more about the workflow
than the intake payload tells it.

Captured entries are stored on the task (`_TASKS[tid]["captured"]`)
as a list of `{hash, b64, width, height, name, node_id}`.  Only the
metadata fields are returned to the browser on `/intercept/item` —
the b64s are fetched lazily via `/intercept/captured_image`.  This
avoids shipping several megabytes of base64 on every 2-second poll
and every task switch.

Controlnets — DISPLAY ONLY
==========================
Unlike multimask, the controlnets snapshot is **read-only**.  The
interceptor does NOT push any state back to the controlnets
playground before resume: controlnet chain configuration (which
ControlNets, strength, start, end) and enable flags live in the
workflow file plus `/state.apply_enabled`, and are treated as
workflow authority, not per-run intent.

The `controlnets` sibling is stored on intake and returned as part of
`/intercept/item`, so the panel can display the list of preprocessed
images with their titles, dimensions, and thumbnail previews.

Auto-run
========
`_AUTO_RUN` is a server-owned boolean toggled by the client's
auto-run checkbox via `/intercept/set_modes`.  When true, every
`handle_intake` spawns a background thread calling `_do_run` with
default parameters (no prompt override, no area-prompt edits, and
capture_mode = current `_CAPTURE_MODE`).

The thread is daemon-scoped and joined to the pgkit server's
lifetime (module-level, dies with the process).  It logs at start
and finish; failures are caught and reflected in the task status
(the same failure modes as manual Run).

Only NEW intakes auto-run.  Existing queued tasks stay queued — the
user must Run or Discard them manually.  This is intentional: the
toggle's effect is per-intake, and the user can flip it off without
stranding in-flight batches.

Timeouts
========
The manual `/intercept/run` handler blocks for the full generation
duration — the daemon's `comfy_resume_intercepted` internally polls
the proxy to completion, typically 20–60 s but potentially up to the
poll timeout (180 s).  The browser's fetch long-polls against this
handler.

Auto-run does not long-poll: `handle_intake` returns immediately
after queueing the task and spawning the thread.  The client's
2-second poll sees the status flip queued → running → done as the
thread progresses.

In normal mode, the auto-send loop adds one `comfy_paste_captured`
call per captured image (each a fast localhost round-trip, ~10–50 ms);
the total for a 4-image run is well under a second.

Failure modes
=============
- Daemon unreachable at resume: local task flips to `error`.
- Daemon says "batch expired or unknown": same — local task flips
  to `error`.
- Multimask push fails: same — local task flips to `error` with the
  push error as the message.  The daemon is not called.
- Individual auto-send failure in normal mode: captures are stored,
  task is `done` with "Pasted M/N"; user can re-Send the failed
  ones.
- All auto-sends fail: task is `done` (captures are safe) with
  "Captured N but none pasted".
- Capture-mode Send fails (`comfy_paste_captured` raises, active
  document is None): `handle_send_captured` returns
  `{success: false, message}`.  The captured entry is NOT removed
  — the user can retry.
- Auto-run thread crashes unexpectedly: caught in `_run_async`'s
  try/except, task flips to `error` with a diagnostic message.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request

from pgruntime import daemon_client as krita_client

from pgruntime.ports import port_for

PLAYGROUND_PORT = port_for("interceptor")

_TASKS: dict = {}
_LOCK = threading.Lock()
_GC_MAX_AGE_SEC = 1800   # 30 min

# Server-owned mode state.  Client mirrors both via the poll loop and
# toggles them via /intercept/set_modes.  Read/written under _LOCK.
_AUTO_RUN = False
_CAPTURE_MODE = False


def _log(msg):
    print(f"[interceptor] {msg}", flush=True)


def _gc():
    """Remove terminal-state tasks older than `_GC_MAX_AGE_SEC`.

    Terminal states are `done`, `error`, `cancelled`, and `expired`.
    `expired` was added when `handle_list` started cross-referencing
    the daemon's live `intercepted_batches` registry (see the module
    docstring, "Task expiry").

    `queued` and `running` are never collected here: the only path to
    a terminal state for a queued task is Run, Discard, Cancel, or
    the daemon's own 15-minute sweep (surfaced via the flip in
    `handle_list`).  Collecting a still-queued task would delete the
    only record of it before the user has any chance to act on it.

    `done` tasks that still have captured entries are collected like
    any other `done` task — the captures live on the task itself, so
    they go with it.  The interceptor's UI never promises permanence
    for captures; the user's opportunity window is 30 min after Run.
    """
    now = time.time()
    with _LOCK:
        stale = [
            tid for tid, t in _TASKS.items()
            if (now - t["received_at"]) > _GC_MAX_AGE_SEC
            and t["status"] in ("done", "error", "cancelled", "expired")
        ]
        for tid in stale:
            del _TASKS[tid]


def _post_json(url, body, timeout=5.0):
    """POST a JSON body and parse a JSON response.  Raises on any
    transport or parse failure.  Used for the multimask push."""
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw else {}


# ---------------------------------------------------------------------------
#  Intake
# ---------------------------------------------------------------------------

def handle_intake(payload):
    """Receive one intercepted task from the daemon.

    Called by `comfy_generate` in intercept mode.  The task_id is the
    daemon's batch_id; storing it verbatim here means the two task
    lists are the same set of keys and reconciliation is trivial.

    If `_AUTO_RUN` is on, this handler spawns a background thread to
    process the task immediately, and returns without waiting.  The
    client's poll sees status flip queued → running → done.  Otherwise
    the task sits `queued` until the user clicks Run.

    The `multimask` and `controlnets` siblings (when present) are
    stored verbatim so `/intercept/item` can return them to the
    browser and `/intercept/run` can push edited multimask prompts
    back to `<url>/state`.

    `payload.params` includes `DESTINATION` / `OUTPAINT` when the
    workflow declared them; `_do_run` reads these to decide whether
    to auto-send captures or defer to the daemon's outpaint publish.

    `payload.paste_config` is stored verbatim so the capture-mode
    Send path and the normal-mode auto-send path can pass it to
    `comfy_paste_captured` later without any daemon round-trip.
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
        state = mm.get("state")
        if isinstance(state, dict):
            mm_state = state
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
        state = cn.get("state")
        if isinstance(state, dict):
            cn_state = state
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
        auto_run_now = _AUTO_RUN
        auto_capture = _CAPTURE_MODE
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
        threading.Thread(
            target=_run_async,
            args=(task_id, None, {}, auto_capture),
            name=f"interceptor-autorun-{task_id[:8]}",
            daemon=True,
        ).start()

    return {"success": True, "task_id": task_id}


# ---------------------------------------------------------------------------
#  List / item
# ---------------------------------------------------------------------------

def handle_list(_payload):
    """Return a summary of every tracked task plus the current mode
    state.

    Cross-references the daemon's live `intercepted_batches` registry
    to detect tasks the daemon has swept (15-minute intercept timeout)
    and marks them `expired` locally.  Only `queued` tasks are
    flipped — `done` tasks with captured entries are NEVER flipped to
    `expired` (captures belong to the interceptor).

    `auto_run` / `capture_mode` are the server-owned mode flags.  The
    client mirrors them via the poll loop; toggles go through
    `/intercept/set_modes`.

    A daemon-unreachable response is treated as "unknown" and does
    NOT mass-expire tasks — a transient blip must not falsely retire
    every queued task.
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
            "auto_run": _AUTO_RUN,
            "capture_mode": _CAPTURE_MODE,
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
        # Multimask snapshot is a sibling, mirroring the intake shape.
        if t.get("multimask_state") is not None:
            item["multimask"] = {
                "url":   t.get("multimask_url"),
                "state": t.get("multimask_state"),
                "masks": t.get("multimask_masks") or {},
            }
        else:
            item["multimask"] = None
        # Controlnets snapshot, same pattern.  Display-only.
        if t.get("controlnets_state") is not None:
            item["controlnets"] = {
                "url":    t.get("controlnets_url"),
                "state":  t.get("controlnets_state"),
                "images": t.get("controlnets_images") or {},
            }
        else:
            item["controlnets"] = None
        # Captured images — strip b64s from the response.  The client
        # fetches b64s one at a time via /intercept/captured_image.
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


# ---------------------------------------------------------------------------
#  Mode toggle
# ---------------------------------------------------------------------------

def handle_set_modes(payload):
    """Toggle auto_run and/or capture_mode (server-owned state).

    Both fields are optional; omitted fields leave the current value
    unchanged.  The response echoes the resulting state so the client
    can update its mirror without waiting for the next poll (though
    the poll also returns the state, so a missed echo self-heals).

    No side effects on existing tasks.  Auto-run only affects future
    intakes; existing queued tasks stay queued.  Capture mode affects
    future runs (manual or auto).
    """
    global _AUTO_RUN, _CAPTURE_MODE
    payload = payload or {}
    with _LOCK:
        if "auto_run" in payload:
            _AUTO_RUN = bool(payload["auto_run"])
        if "capture_mode" in payload:
            _CAPTURE_MODE = bool(payload["capture_mode"])
        state = {"auto_run": _AUTO_RUN, "capture_mode": _CAPTURE_MODE}
    _log(f"set_modes: {state}")
    return {"success": True, **state}


# ---------------------------------------------------------------------------
#  Paste-captured helper (shared by _do_run's auto-send and
#  handle_send_captured)
# ---------------------------------------------------------------------------

def _do_paste_captured(task, entry):
    """Call the daemon's comfy_paste_captured for one captured entry.

    Used by both `handle_send_captured` (explicit user Send) and
    `_do_run`'s auto-send path.  Takes the task dict and one captured
    entry directly, so it works without holding the task lock and
    without an index.

    The layer name is `"{paste_config.name or 'Interceptor'}
    ({hash[:8]})"` — the hash suffix disambiguates different captures
    from the same task while keeping multiple sends of the same
    capture identifiably related in the layer tree.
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


# ---------------------------------------------------------------------------
#  Core run logic (shared by manual Run and auto-run)
# ---------------------------------------------------------------------------

def _do_run(task_id, prompt_override, area_prompts, capture_mode):
    """Execute one intercepted task end-to-end.

    Called from two places:
      · `handle_run` — the browser's manual Run (blocking; the fetch
        long-polls until this returns).
      · `_run_async` — the auto-run background thread (fire-and-forget;
        the intake handler already returned).

    `prompt_override`, `area_prompts`, and `capture_mode` are explicit
    parameters (not read from a payload) so the two callers can supply
    them however they want — manual Run reads them from the browser's
    request, auto-run uses defaults (`None`, `{}`, and `_CAPTURE_MODE`
    respectively).

    Pushes multimask state (FATAL on failure), calls the daemon's
    `comfy_resume_intercepted`, handles the response per mode (capture
    vs normal vs outpaint), and stores the task's terminal state.

    Returns a `{success, data, message}` dict — same shape as the
    daemon's response (with `captured` stripped, `sent` and
    `auto_sent` added for normal-mode runs, and `capture_mode` stripped
    for capture-mode runs).

    The `expired` status is rejected just like `done` and `error`: the
    daemon has already dropped the batch, so calling
    `comfy_resume_intercepted` would fail with the same message.
    Surfacing the rejection here keeps the panel's status consistent
    with the daemon's state without a round trip.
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
        # Outpaint workflow in normal mode — daemon published to
        # the outpaint playground.  No captures to store; pass the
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


# ---------------------------------------------------------------------------
#  Manual Run — blocking wrapper around _do_run
# ---------------------------------------------------------------------------

def handle_run(payload):
    """Browser's manual Run — long-polls `_do_run`.

    `capture_mode` is still read from the request (not from
    `_CAPTURE_MODE`) so that a toggle-then-Run race resolves in the
    client's favour: the client sends whatever state the checkbox was
    in when the user clicked.  Auto-run uses the server-side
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


# ---------------------------------------------------------------------------
#  Auto-run thread
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
#  Discard
# ---------------------------------------------------------------------------

def handle_discard(payload):
    """Discard a queued task, telling the daemon to drop its record.

    Idempotent from the daemon's perspective: it returns
    `{success: true}` even if the record was already gone, so this
    handler can always call it without checking.  No multimask or
    controlnets interaction — discard means "do not run", so no state
    is pushed.

    Auto-run tasks are typically not discardable (they flip from
    queued to running almost instantly), but the guard is the same
    as before — status must be exactly `queued`.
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


# ---------------------------------------------------------------------------
#  Cancel (from the daemon)
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
#  Captured-image actions
# ---------------------------------------------------------------------------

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


ROUTES = {
    "/intercept/intake":           handle_intake,
    "/intercept/list":             handle_list,
    "/intercept/item":             handle_item,
    "/intercept/run":              handle_run,
    "/intercept/discard":          handle_discard,
    "/intercept/cancel":           handle_cancel,
    "/intercept/set_modes":        handle_set_modes,
    "/intercept/send_captured":    handle_send_captured,
    "/intercept/delete_captured":  handle_delete_captured,
    "/intercept/captured_image":   handle_captured_image,
}

RAW_ROUTES = {}