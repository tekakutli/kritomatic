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

Two modes determine what happens to the downloaded images:

  · **Normal mode** (capture_mode=False).  For **inpaint** workflows,
    the interceptor always requests the daemon's capture path
    (capture_mode=True on `comfy_resume_intercepted`), stores the raw
    images as captured entries, then immediately auto-Sends each
    captured entry — resulting in the same visible outcome as the
    old (pre-capture) paste path: layers pasted into the active Krita
    document, result line "pasted N layer(s)".  The Captured section
    also populates, so the user can preview or re-Send at will.  For
    **outpaint** workflows (DESTINATION=playground or legacy
    OUTPAINT=True), the interceptor passes capture_mode=False to the
    daemon, which publishes the raw output to the outpaint playground
    via `outpaint_result` events — preserving the old outpaint
    behavior.  Outpaint workflows therefore do NOT populate the
    Captured section in normal mode.

  · **Capture mode** (capture_mode=True).  Regardless of workflow
    type, the interceptor requests capture from the daemon and does
    NOT auto-Send.  The user reviews the captures in the Captured
    section and Sends individually (repeatable, each Send creates a
    new layer).  Captures the user never sends simply live in the
    interceptor's task state until the 30-min GC sweeps the task.

The `paste_config` used for Sends (both auto and manual) comes from
the interceptor's task payload (snapshotted at intake time via
`_post_intake`'s `paste_config` field).  A change to the workflow's
paste settings between intake and Send does not retroactively affect
an existing capture — same "what you reviewed is what runs" contract
that applies to the prompt override.

Routes
======
    POST /intercept/intake            daemon → here: new intercepted task
    POST /intercept/list              browser poll: summary of all tasks.
                                      Also cross-references the daemon's
                                      live `intercepted_batches` registry
                                      to mark locally-queued tasks as
                                      `expired` when the daemon's 15-min
                                      intercept timeout has swept them.
                                      See "Task expiry" below.
    POST /intercept/item              browser: full task body incl. payload
    POST /intercept/run               browser → daemon: push multimask state,
                                      then resume generation (capture or
                                      capture-and-auto-send per mode)
    POST /intercept/discard           browser → daemon: drop the batch
    POST /intercept/cancel            daemon → here (best-effort): user
                                      clicked Cancel-All in the docker;
                                      drop the task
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
originating workflow declared them, which is how `handle_run`
detects an outpaint workflow at Run time.

`paste_config` is used by the capture-mode Send path and by the
normal-mode auto-send path; it snapshots the workflow's `[paste]`
block at intake time so a Send later on uses exactly the config the
reviewer saw.

Multimask push-on-run
=====================
The only piece of state the interceptor pushes to a service OTHER
than the daemon is the multimask area prompts.  On `/intercept/run`:

    1. Build an updated state from the snapshot with the browser's
       per-area prompt edits applied.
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

If step 2 fails (multimask unreachable, `/state` rejected), the run
aborts before the daemon is called.  The local task flips to `error`
so the user can retry.  This is safer than submitting a run whose
multimask state disagrees with what was displayed.

Capture mode
============
When `/intercept/run` carries `capture_mode: true`, the interceptor
always asks the daemon for captures and does NOT auto-Send.  When
`capture_mode: false`, it asks the daemon for captures (for inpaint
workflows) or lets the daemon handle outpaint publishes (for
outpaint workflows), and — for inpaint — auto-Sends every captured
entry immediately.

Captured entries are stored on the task (`_TASKS[tid]["captured"]`)
as a list of `{hash, b64, width, height, name, node_id}`.  Only the
metadata fields are returned to the browser on `/intercept/item` —
the b64s are fetched lazily via `/intercept/captured_image`.  This
avoids shipping several megabytes of base64 on every 2-second poll
and every task switch.

The user's captured entries are property of the interceptor, NOT the
daemon: the daemon has already popped the batch at resume time, so
`comfy_cancel` cannot touch them, and the 15-minute daemon sweep is
irrelevant.  The interceptor's own `_gc` removes them after 30 min
of terminal status, which is the only way a captured image is lost
(other than the user clicking ×).

Controlnets — DISPLAY ONLY
==========================
Unlike multimask, the controlnets snapshot is **read-only**.  The
interceptor does NOT push any state back to the controlnets
playground before resume: controlnet chain configuration (which
ControlNets, strength, start, end) and enable flags live in the
workflow file plus `/state.apply_enabled`, and are treated as
workflow authority, not per-run intent.  A user who wants to change
them does so in the controlnets playground before intercepting.

The `controlnets` sibling is stored on intake and returned as part of
`/intercept/item`, so the panel can display the list of preprocessed
images with their titles, dimensions, and thumbnail previews.  This
is the "what will the workflow consume" review that makes intercept
mode useful for controlnet workflows.

Timeouts
========
`handle_run` blocks for the full generation duration — the daemon's
`comfy_resume_intercepted` internally polls the proxy to completion,
typically 20–60 s but potentially up to the poll timeout (180 s).
The browser's fetch long-polls against this handler, so the pgkit
server's socket stays open the whole time.  In normal mode, the
auto-send loop adds one `comfy_paste_captured` call per captured
image (each a fast localhost round-trip, ~10–50 ms); the total for a
4-image run is well under a second.

Failure modes
=============
- Daemon unreachable at resume: `handle_run` returns `{success:
  false, message: "<error>"}`; the local task flips to `error`.
- Daemon says "batch expired or unknown" (swept between intake and
  resume): same — local task flips to `error`.
- Multimask push fails: same — local task flips to `error` with the
  push error as the message.  The daemon is not called.
- Individual auto-send failure in normal mode: the captures are
  stored, so the task is `done` with a partial-success message
  ("Pasted M/N"); the user can re-Send the failed captures from the
  Captured section.
- All auto-sends fail in normal mode: the task is `done` (captures
  are safe) with the message "Captured N but none pasted — check
  Captured section".
- Capture-mode Send fails (`comfy_paste_captured` raises, active
  document is None): `handle_send_captured` returns
  `{success: false, message: "<error>"}`.  The captured entry is
  NOT removed — the user can retry, or fix the active document and
  retry.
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


def _log(msg):
    print(f"[interceptor] {msg}", flush=True)


def _gc():
    """Remove terminal-state tasks older than `_GC_MAX_AGE_SEC`.

    Terminal states are `done`, `error`, `cancelled`, and `expired`.
    `expired` was added when `handle_list` started cross-referencing
    the daemon's live `intercepted_batches` registry (see the module
    docstring, "Task expiry") — a task that the daemon has swept gets
    flipped to `expired` locally and is then eligible for the same
    time-based collection the other terminal states use.

    `queued` and `running` are never collected here: the only path to
    a terminal state for a queued task is Run, Discard, Cancel, or
    the daemon's own 15-minute sweep (surfaced via the flip in
    `handle_list`).  Collecting a still-queued task would delete the
    only record of it before the user has any chance to act on it.

    `done` tasks that still have captured entries are collected like
    any other `done` task — the captures live on the task itself, so
    they go with it.  The interceptor's UI never promises permanence
    for captures; the user's opportunity window is 30 min after Run,
    matching the normal intercept task lifetime.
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

    The `multimask` sibling (when present) carries the snapshot the
    daemon captured at intercept time: URL, state metadata, and the
    transformed mask b64s per area.  Stored as-is so `/intercept/item`
    can return it to the browser and `/intercept/run` can push edited
    prompts back to `<url>/state`.

    The `controlnets` sibling (when present) carries the same shape
    for controlnet workflows: URL, state metadata, and transformed
    image b64s per entry.  Stored as-is so `/intercept/item` can
    return it to the browser.  Unlike multimask, no push-back happens
    on Run — controlnet config is workflow authority.

    `payload.params` includes `DESTINATION` / `OUTPAINT` when the
    workflow declared them; `handle_run` reads these to decide
    whether an inpaint run should auto-send captures or an outpaint
    run should defer to the daemon's publish path.

    `payload.paste_config` is stored verbatim so the capture-mode
    Send path and the normal-mode auto-send path can pass it to
    `comfy_paste_captured` later without any daemon round-trip.

    `captured` starts empty for every new task; capture mode appends
    to it on a successful `/intercept/run`.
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
        }
    _gc()
    _log(f"intake {task_id[:8]} from {source_label!r}"
         + (f" (multimask: {len((mm_state or {}).get('areas') or [])} area(s))"
            if mm_state is not None else "")
         + (f" (controlnets: {len((cn_state or {}).get('controlnets') or [])} entr(ies))"
            if cn_state is not None else ""))
    return {"success": True, "task_id": task_id}


# ---------------------------------------------------------------------------
#  List / item
# ---------------------------------------------------------------------------

def handle_list(_payload):
    """Return a summary of every tracked task.

    Cross-references the daemon's live `intercepted_batches` registry
    to detect tasks the daemon has swept (15-minute intercept timeout)
    and marks them `expired` locally.  Without this, the panel would
    show a stale `queued` status for a task the daemon has forgotten,
    and the user would only discover the expiry when clicking Run
    failed with `"batch expired or unknown"` — accurate but 15-minutes-
    late and confusing.

    Only `queued` tasks are flipped.  `done` tasks with captured
    entries are NEVER flipped to `expired`, even though the daemon
    has already forgotten them by design (the batch was popped at
    resume time).  Captures belong to the interceptor; the daemon's
    registry has never known about them.

    `comfy_status` internally calls the daemon's
    `_sweep_expired_intercepts`, so each interceptor poll also keeps
    the daemon's own sweep current within the interceptor's 2-second
    poll cadence, much tighter than the daemon's 300-second sweep
    thread.

    A daemon-unreachable response is treated as "unknown" and does
    NOT mass-expire tasks — a transient blip must not falsely retire
    every queued task.  The next poll after the daemon comes back
    will detect real expiry.
    """
    # Ask the daemon which intercept batches it still considers alive.
    # The daemon's `intercepted_batches` field is the authoritative
    # list; any local `queued` task whose `task_id` is not in it has
    # been swept.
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
            }
            for t in sorted(_TASKS.values(),
                            key=lambda x: -x["received_at"])
        ]
    return {"success": True, "tasks": tasks}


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
        # Controlnets snapshot, same pattern.  Display-only —
        # interceptor never pushes state back to controlnets.
        if t.get("controlnets_state") is not None:
            item["controlnets"] = {
                "url":    t.get("controlnets_url"),
                "state":  t.get("controlnets_state"),
                "images": t.get("controlnets_images") or {},
            }
        else:
            item["controlnets"] = None
        # Captured images — strip b64s from the response.  The client
        # fetches b64s one at a time via /intercept/captured_image
        # when rendering thumbnails, and only when the user previews
        # one.  This keeps /intercept/item lightweight even for
        # tasks with many captures.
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
#  Paste-captured helper (shared by handle_run's auto-send and
#  handle_send_captured)
# ---------------------------------------------------------------------------

def _do_paste_captured(task, entry):
    """Call the daemon's comfy_paste_captured for one captured entry.

    Used by both `handle_send_captured` (explicit user Send) and
    `handle_run`'s auto-send path (normal mode).  Takes the task dict
    and one captured entry directly, so it works without holding the
    task lock and without an index.

    The layer name is set to `"{paste_config.name or 'Interceptor'}
    ({hash[:8]})"` — the hash suffix disambiguates different captures
    from the same task while keeping multiple sends of the same
    capture identifiably related in the layer tree.

    Failure modes:
      · No `crop_bounds` on the task (should never happen — the
        daemon's intake payload always carries them).  Returns
        `success: false` with a clear message.
      · Daemon rejects the paste (no active doc, bad b64, paste
        raises inside `paste_result`).  Returns `success: false`
        with the daemon's message.

    Returns `{success, message, layer_names, output_count}` — same
    shape as the daemon's `comfy_paste_captured` response, plus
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


# ---------------------------------------------------------------------------
#  Run — push multimask state, then resume daemon (capture + optional
#  auto-send)
# ---------------------------------------------------------------------------

def handle_run(payload):
    """Push updated multimask state (if any), then resume the daemon.

    Blocks for the full generation duration.  The browser's fetch is a
    long-poll against this handler.

    Multimask state push happens FIRST and is FATAL on failure: if the
    workflow uses `MultiAreaConditioning`, its node pulls from
    multimask at ComfyUI execution time.  If we cannot make multimask's
    state match the snapshot the user reviewed, we must not submit
    anything — the alternative is a run with mismatched masks or
    prompts.

    `area_prompts` in the request payload is `{area_id: prompt}`.  If
    an area's prompt is not present, the snapshot's original is used.
    The updated state is always pushed (even with no edits) so that
    drift between intake and Run does not silently override the
    reviewer's intent.

    `capture_mode` (the user's global toggle) determines what happens
    to the downloaded images:

      · capture_mode=True  — always capture from the daemon, store
                             the captures, do NOT auto-Send.  The
                             user Sends from the Captured section.

      · capture_mode=False, inpaint workflow
                           — also capture from the daemon, then
                             auto-Send every captured entry
                             immediately.  Visible outcome matches
                             the old paste path; the Captured section
                             also populates so the user can preview
                             or re-Send.

      · capture_mode=False, outpaint workflow
                           — do NOT capture; let the daemon publish
                             to the outpaint playground (old
                             behavior).  No captures stored; the
                             Captured section stays empty.

    The inpaint/outpaint distinction is read from the task's
    `payload.params` (`DESTINATION` wins if present; else `OUTPAINT`).
    This is the same routing logic the daemon uses for its paste-vs-
    outpaint branch; mirroring it here means the two stay in sync
    without the interceptor having to know more about the workflow
    than the intake payload tells it.

    The `expired` status is rejected here just like `done` and
    `error`: the daemon has already dropped the batch, so calling
    `comfy_resume_intercepted` would fail with the same message.
    Surfacing the rejection at `handle_run` keeps the panel's status
    consistent with the daemon's state without a round trip.
    """
    payload = payload or {}
    task_id = payload.get("task_id")
    area_prompts = payload.get("area_prompts") or {}
    capture_mode = bool(payload.get("capture_mode", False))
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

    prompt_override = payload.get("prompt")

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
    _log(f"run {task_id[:8]} user_capture={capture_mode} "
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
#  Discard
# ---------------------------------------------------------------------------

def handle_discard(payload):
    """Discard a queued task, telling the daemon to drop its record.

    Idempotent from the daemon's perspective: it returns
    `{success: true}` even if the record was already gone, so this
    handler can always call it without checking.  No multimask or
    controlnets interaction — discard means "do not run", so no state
    is pushed.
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
    for such a task.  Captures are the interceptor's property; the
    user must delete them via the panel.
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

    Thin wrapper over `_do_paste_captured`, which is also used by
    `handle_run`'s auto-send path.  The wrapper exists to do the
    index lookup and logging under the lock; the actual daemon call
    happens outside the lock.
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
    they are entirely interceptor-side state (created by
    `handle_run` when captures are returned).  The deletion is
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
    "/intercept/send_captured":    handle_send_captured,
    "/intercept/delete_captured":  handle_delete_captured,
    "/intercept/captured_image":   handle_captured_image,
}

RAW_ROUTES = {}