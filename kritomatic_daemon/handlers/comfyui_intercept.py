"""comfyui_intercept.py — intercept mode: prepare-and-hand-off branch,
resume / discard / list commands, and the multimask + controlnets
snapshot helpers.

Intercept mode is the newest surface in the `comfyui` handler family
and the most likely to be edited as the interceptor playground
evolves.  It is grouped here so all of its moving parts live in one
place:

  · Multimask snapshot — `_get_multimask_url_from_graph`,
    `_fetch_multimask_snapshot`.
  · Controlnets snapshot — `_get_controlnets_url_from_graph`,
    `_fetch_controlnets_snapshot`.
  · The prepare-and-hand-off branch — `generate_intercepted` (what
    `comfy_generate` calls when the intercept toggle is on).
  · Batch building + intake POST — `_make_intercepted_batch`,
    `_post_intake`, `notify_interceptor_cancel`.
  · The `InterceptCommands` handler with `comfy_set_intercept`,
    `comfy_resume_intercepted`, `comfy_discard_intercepted`,
    `comfy_list_intercepted`, `comfy_paste_captured`.
  · `_poll_job_for_resume` — the standalone poll loop the resume path
    uses (no `_BatchRecord`, no cancellation event).

Output download and paste live in `comfyui_paste.py`; both branches
import from there.  This module does not import from
`comfyui_generation.py`, so the two stay acyclic.

Dependency direction:

    comfyui_paste.py
        ←  comfyui_intercept.py
    comfyui_generation.py
        ←  imports InterceptCommands, generate_intercepted,
           notify_interceptor_cancel from this module.

CONTROLNETS SNAPSHOT — DISPLAY-ONLY
===================================
When the intercepted workflow contains a `ControlNetsConditioning`
node, the daemon fetches the controlnets playground's `/state` and,
for each entry with an image hash, its `/controlnet_image` (which is
the same rotate+crop transform the node will see at ComfyUI
execution time).  The snapshot rides to the interceptor as a
`controlnets` sibling of `payload`, alongside the existing
`multimask` sibling.

Unlike multimask, the interceptor does NOT push any state back to the
controlnets playground before resume.  Controlnet chain
configuration lives in the workflow file plus `/state.apply_enabled`;
the interceptor treats them as read-only — what the reviewer sees is
what runs.  Users who want to disable an apply node do so in the
controlnets playground *before* intercepting.  This asymmetry with
multimask is intentional: multimask's per-area prompts are
intrinsically per-run user intent ("I want THIS area to say THIS"),
while a controlnet apply toggle is workflow configuration (whether
this checkpoint uses ControlNet X at all).

CAPTURE MODE
============
`comfy_resume_intercepted` accepts a `capture_mode` flag.  When true,
the daemon does NOT paste into Krita and does NOT publish an
outpaint_result event.  Instead it returns the raw downloaded images
as `data.captured` — a list of `{hash, b64, width, height, name,
node_id}` entries.  The interceptor playground stores them and lets
the user Send each entry individually via `comfy_paste_captured`
(repeatable — the interceptor never pops the stored entry on Send).
Captured entries the user never sends simply live in the interceptor's
task state until the interceptor's GC sweeps the task (30 min).

`comfy_paste_captured` runs `paste_result` under `_paste_lock`, same
as the batch pipeline.  It does NOT publish `paste_applied` or
`canvas_update` events — those belong to the batch pipeline, and the
interceptor (which is the only caller) has no browser-side subscriber
for them.  If a running inpaint playground tab is open when a capture
is sent, its canvas will be stale until it next queries `comfy_status`;
this matches the behavior of the direct `comfy_paste_image_b64`
command.

The `paste_config` used at Send time comes from the interceptor's
task payload (snapshotted at intake time via the new `paste_config`
field `_post_intake` now carries).  A change to the workflow's paste
settings between intake and Send does not retroactively affect an
existing capture — same "what you reviewed is what runs" contract
that applies to the prompt override.

OUTPAINT ROUTING
================
`comfy_resume_intercepted` reads DESTINATION (or legacy OUTPAINT)
from the batch's `params_snapshot` after download, before paste —
same routing as the non-intercept path in
`comfyui_generation._comfy_generate_impl`.  When the routing is
"playground", the downloaded images are published as
`outpaint_result` events and pasted into Krita is skipped.  The
controlnets snapshot handling runs BEFORE this branch, so a
controlnet workflow with outpaint destination still carries the
snapshot through intake / item / display; only the paste step is
skipped.

Capture mode takes precedence over both branches: when
`capture_mode=True`, neither paste NOR outpaint publish happens.
"""

from __future__ import annotations

import base64
import hashlib
import json
import time
import urllib.error
import urllib.request
import uuid
from typing import Optional

from ..decorators import command, AutoDispatchHandler
from ..utils.comfy_apply import prepare_workflow
from ..utils.comfyui_krita import invalidate_asset_cache
from ..utils.comfyui_proxy_client import (
    ProxyHTTPError,
    ProxyUnreachable,
    ProxyV2,
)
from .comfyui_document import (
    _check_color_mode,
    _get_live_active_document,
    _png_dimensions,
)
from .comfyui_paste import (
    download_outputs,
    paste_result,
    _publish_outpaint_result,
    _explicit_primary_output_node_id,
)
from .comfyui_inspect import (
    extract_output_nodes,
)
from .comfyui_types import (
    _DEFAULT_CONTROLNETS_URL,
    _DEFAULT_MULTIMASK_URL,
    InterceptedBatch,
)


_POLL_INTERVAL_S = 0.25

# Timeout for the resume command's internal poll loop.  Longer than a
# normal generate's --timeout because the interceptor user has just
# clicked Run and there is no separate cancel path once the poll
# starts.
_RESUME_POLL_TIMEOUT_S = 180.0

# Timeout for the intake POST.  The interceptor's intake handler is
# lightweight (just queues the task); 5 s is generous.  The payload
# size grows with the number of controlnet images and multimask areas
# — on localhost even a several-MB POST completes in well under a
# second.
_INTAKE_TIMEOUT_S = 5.0

# Timeouts for the multimask snapshot fetch.  /state is metadata-only
# (sub-100 ms); /mask triggers a transform per area (still fast on
# localhost, but give it room for a few areas).
_MULTIMASK_STATE_TIMEOUT_S = 5.0
_MULTIMASK_MASK_TIMEOUT_S = 10.0

# Timeouts for the controlnets snapshot fetch.  Same shape: /state
# is metadata-only; /controlnet_image triggers a per-hash transform.
_CONTROLNETS_STATE_TIMEOUT_S = 5.0
_CONTROLNETS_IMAGE_TIMEOUT_S = 10.0


# ---------------------------------------------------------------------------
#  Multimask helpers (module-level, no state)
# ---------------------------------------------------------------------------

def _get_multimask_url_from_graph(graph: dict) -> Optional[str]:
    """Return the multimask playground URL if `graph` uses
    `MultiAreaConditioning`, else None.

    The URL comes from that node's `playground_url` widget value.  An
    empty/blank value falls back to `_DEFAULT_MULTIMASK_URL`, matching
    the node's own default.  A workflow with two `MultiAreaConditioning`
    nodes picks the first one — they always share one multimask URL in
    practice, and picking deterministically is better than picking "last
    one wins".
    """
    if not isinstance(graph, dict):
        return None
    for _node_id, node in graph.items():
        if not isinstance(node, dict):
            continue
        if node.get("class_type") != "MultiAreaConditioning":
            continue
        url = (node.get("inputs") or {}).get("playground_url")
        if isinstance(url, str) and url.strip():
            return url.strip()
        return _DEFAULT_MULTIMASK_URL
    return None


def _post_json(url: str, body: dict, timeout: float = 5.0) -> dict:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw else {}


def _fetch_multimask_snapshot(url: str) -> Optional[dict]:
    """Fetch multimask's state and per-area transformed masks.

    Returns `{"url": str, "state": {...}, "masks": {hash: b64}}`, or
    `None` on unrecoverable failure (multimask unreachable, `/state`
    rejected, or returned non-JSON).  A partial mask-fetch failure is
    tolerated — the affected areas are simply absent from `masks`, and
    the interceptor draws the ones that made it.

    `/mask?hash=…` returns the mask transformed to the prepared frame
    (rotate+crop per `/crop_frame`) at the moment of the call.  Since
    `_fetch_multimask_snapshot` runs before the prepare loop, the crop
    frame it sees is the same one `prepare_workflow` will use for
    `@thecanvas` on the immediately-following iteration — unless the
    user rotates inpaint during the microsecond between the two calls,
    in which case the caller's warning list will already note the
    multimask fetch succeeded and the prepare is per-run consistent.
    """
    base = url.rstrip("/")
    try:
        state = _post_json(
            base + "/state", {}, timeout=_MULTIMASK_STATE_TIMEOUT_S,
        )
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"[comfyui] multimask /state failed at {url!r}: {e}",
              flush=True)
        return None

    if not isinstance(state, dict) or not state.get("success", False):
        print(f"[comfyui] multimask /state rejected at {url!r}",
              flush=True)
        return None

    areas = list(state.get("areas") or [])
    masks: dict = {}
    for area in areas:
        mask_meta = area.get("mask") or {}
        h = mask_meta.get("hash")
        if not h:
            continue
        try:
            mr = _post_json(
                base + "/mask", {"hash": h},
                timeout=_MULTIMASK_MASK_TIMEOUT_S,
            )
        except (urllib.error.URLError, OSError, ValueError) as e:
            print(f"[comfyui] multimask /mask {h[:8]} failed: {e}",
                  flush=True)
            continue
        if mr.get("success") and mr.get("b64"):
            masks[h] = mr["b64"]

    return {
        "url": url,
        "state": {
            "globals": state.get("globals") or {},
            "areas": areas,
        },
        "masks": masks,
    }


# ---------------------------------------------------------------------------
#  Controlnets helpers (module-level, no state)
# ---------------------------------------------------------------------------

def _get_controlnets_url_from_graph(graph: dict) -> Optional[str]:
    """Return the controlnets playground URL if `graph` uses
    `ControlNetsConditioning`, else None.

    Same discovery shape as `_get_multimask_url_from_graph`: reads
    the node's `playground_url` widget; blank falls back to
    `_DEFAULT_CONTROLNETS_URL`.  Multiple `ControlNetsConditioning`
    nodes pick the first deterministically.
    """
    if not isinstance(graph, dict):
        return None
    for _node_id, node in graph.items():
        if not isinstance(node, dict):
            continue
        if node.get("class_type") != "ControlNetsConditioning":
            continue
        url = (node.get("inputs") or {}).get("playground_url")
        if isinstance(url, str) and url.strip():
            return url.strip()
        return _DEFAULT_CONTROLNETS_URL
    return None


def _fetch_controlnets_snapshot(url: str) -> Optional[dict]:
    """Fetch controlnets' state and per-entry transformed images.

    Returns `{"url": str, "state": {...}, "images": {hash: b64}}`, or
    `None` on unrecoverable failure (controlnets unreachable,
    `/state` rejected, non-JSON).

    Partial image-fetch failure is tolerated: entries whose
    `/controlnet_image` call failed are simply absent from `images`.
    The interceptor renders placeholder text for those entries.

    `/controlnet_image?hash=…` returns the image transformed to the
    prepared frame (rotate+crop per `/crop_frame`) at the moment of
    the call — same shape as multimask's `/mask`.  Since this runs
    before the prepare loop, the crop frame it sees matches what
    `prepare_workflow` will use on the immediately-following
    iteration.
    """
    base = url.rstrip("/")
    try:
        state = _post_json(
            base + "/state", {}, timeout=_CONTROLNETS_STATE_TIMEOUT_S,
        )
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"[comfyui] controlnets /state failed at {url!r}: {e}",
              flush=True)
        return None

    if not isinstance(state, dict) or not state.get("success", False):
        print(f"[comfyui] controlnets /state rejected at {url!r}",
              flush=True)
        return None

    controlnets = list(state.get("controlnets") or [])
    images: dict = {}
    for c in controlnets:
        if not isinstance(c, dict):
            continue
        img_meta = c.get("image") or {}
        h = img_meta.get("hash")
        if not h:
            continue
        try:
            r = _post_json(
                base + "/controlnet_image", {"hash": h},
                timeout=_CONTROLNETS_IMAGE_TIMEOUT_S,
            )
        except (urllib.error.URLError, OSError, ValueError) as e:
            print(f"[comfyui] controlnets /controlnet_image {h[:8]} "
                  f"failed: {e}", flush=True)
            continue
        if r.get("success") and r.get("b64"):
            images[h] = r["b64"]

    return {
        "url": url,
        "state": {
            "controlnets": controlnets,
            "apply_enabled": state.get("apply_enabled") or {},
            "version": state.get("version") or "",
        },
        "images": images,
    }


# ---------------------------------------------------------------------------
#  Intercept branch — prepare and hand off
# ---------------------------------------------------------------------------

def generate_intercepted(
    *,
    parent,
    doc,
    proxy: ProxyV2,
    requested_count: int,
    base_seed: int,
    workflow_name: str,
    graph: dict,
    resource_slots: dict,
    param_slots: dict,
    config: dict,
    interceptor_url: str,
) -> dict:
    """Prepare N workflows and hand them to the interceptor.

    All inputs come from `_comfy_generate_impl`'s entry-time snapshot.
    This is what makes intercepted runs safe under concurrent clicks:
    two intercepted runs each read the same handler state at their
    own entry, and neither reads `parent._active_config` /
    `parent._active_workflow_param_slots` / `parent._intercept_url` at
    prepare time.

    `interceptor_url` is used both in the log message and in every
    `InterceptedBatch.interceptor_url`, so a concurrent
    `comfy_set_intercept --url` cannot result in a batch that is
    half-registered against one URL and half against another.

    `param_slots` is passed to `_make_intercepted_batch` for the
    prompt-node lookup.  Without it, a concurrent `comfy_load` could
    swap the param tables between entry-time snapshot and batch
    construction, causing the prompt node id to point at a
    nonexistent node in the prepared graph; the later prompt override
    would then silently no-op.

    Unlike the normal path, this function never enters `parent._batches`:
    it builds `InterceptedBatch` records and stores them in
    `parent._intercepted_batches`.  No poll loop runs here; the
    interceptor's `comfy_resume_intercepted` runs the
    submit/poll/download/paste half later, on the user's schedule.

    Both the multimask snapshot (when the graph uses
    `MultiAreaConditioning`) and the controlnets snapshot (when it
    uses `ControlNetsConditioning`) are fetched once, before the
    prepare loop, so all runs share them and the crop frames they
    use match what `prepare_workflow` will use on the first
    iteration.

    Partial failures are tolerated.  A failed `prepare_workflow` or
    `POST intake` for run i is recorded in `errors` and the loop
    continues; the runs that succeeded are still handed to the
    interceptor.  If every run fails, the call returns
    `success: False`.
    """
    has_seed_slot = "seed" in param_slots
    if requested_count > 1 and not has_seed_slot:
        count = 1
        warnings_list = [
            f"count={requested_count} clamped to 1: the workflow "
            f"has no Primitive titled 'seed'."
        ]
    else:
        count = requested_count
        warnings_list = []

    # ---- Multimask snapshot, fetched once before the prepare loop ----
    multimask_url = _get_multimask_url_from_graph(graph)
    multimask_snapshot: Optional[dict] = None
    if multimask_url:
        print(f"[comfyui] intercept: fetching multimask snapshot "
              f"from {multimask_url}", flush=True)
        multimask_snapshot = _fetch_multimask_snapshot(multimask_url)
        if multimask_snapshot is None:
            warnings_list.append(
                f"multimask unreachable at {multimask_url}; "
                f"workflow may fail at MultiAreaConditioning"
            )
            print(f"[comfyui] intercept: multimask unreachable; "
                  f"workflow's MultiAreaConditioning node may fail",
                  flush=True)
        else:
            n_areas = len(
                (multimask_snapshot.get("state") or {}).get("areas") or []
            )
            n_masks = len(multimask_snapshot.get("masks") or {})
            print(f"[comfyui] intercept: multimask snapshot "
                  f"fetched ({n_areas} area(s), {n_masks} mask(s))",
                  flush=True)

    # ---- Controlnets snapshot, fetched once before the prepare loop ----
    controlnets_url = _get_controlnets_url_from_graph(graph)
    controlnets_snapshot: Optional[dict] = None
    if controlnets_url:
        print(f"[comfyui] intercept: fetching controlnets snapshot "
              f"from {controlnets_url}", flush=True)
        controlnets_snapshot = _fetch_controlnets_snapshot(controlnets_url)
        if controlnets_snapshot is None:
            warnings_list.append(
                f"controlnets unreachable at {controlnets_url}; "
                f"workflow may fail at ControlNetsConditioning"
            )
            print(f"[comfyui] intercept: controlnets unreachable; "
                  f"workflow's ControlNetsConditioning node may fail",
                  flush=True)
        else:
            n_cn = len(
                (controlnets_snapshot.get("state") or {})
                .get("controlnets") or []
            )
            n_imgs = len(controlnets_snapshot.get("images") or {})
            print(f"[comfyui] intercept: controlnets snapshot "
                  f"fetched ({n_cn} entr(ies), {n_imgs} image(s))",
                  flush=True)

    intercepted_ids: list = []
    errors: list = []

    for i in range(count):
        seed_i = (base_seed + i) & 0xFFFFFFFF
        print(
            f"[comfyui] intercept {i + 1}/{count}: preparing "
            f"seed {seed_i}", flush=True,
        )

        try:
            prepared = prepare_workflow(
                doc,
                graph,
                resource_slots,
                param_slots,
                config,
                proxy,
                seed=seed_i,
            )
        except ProxyUnreachable as e:
            parent.invalidate_proxy_client()
            errors.append(f"prepare[{i}]: proxy unreachable: {e}")
            continue
        except ValueError as e:
            errors.append(f"prepare[{i}]: {e}")
            continue

        blobs = prepared.blobs or {}
        if "@thecanvas" not in blobs:
            errors.append(
                f"prepare[{i}]: workflow has no @thecanvas; "
                f"intercept mode cannot display anything to review. "
                f"Turn off intercept mode for this workflow."
            )
            continue

        try:
            record = _make_intercepted_batch(
                index=i,
                count=count,
                workflow_name=workflow_name,
                prepared=prepared,
                seed=seed_i,
                base_seed=base_seed,
                multimask_snapshot=multimask_snapshot,
                controlnets_snapshot=controlnets_snapshot,
                config=config,
                param_slots=param_slots,
                interceptor_url=interceptor_url,
            )
        except Exception as e:
            errors.append(f"batch_build[{i}]: {e}")
            continue

        ok, err = _post_intake(record)
        if not ok:
            # The record never reached the interceptor; nothing can
            # resume it.  Drop it and record the error.
            errors.append(f"intake[{i}]: {err}")
            continue

        with parent._intercepted_lock:
            parent._intercepted_batches[record.batch_id] = record
        intercepted_ids.append(record.batch_id)

    if intercepted_ids:
        parent._publish_state_change()

    if not intercepted_ids:
        msg = "All intercept attempts failed"
        if warnings_list:
            msg += "; " + "; ".join(warnings_list)
        if errors:
            msg += "; " + "; ".join(errors)
        return {
            "success": False,
            "message": msg,
            "data": {
                "intercepted": False,
                "errors": errors,
                "warnings": warnings_list,
            },
        }

    msg = (f"Intercepted {len(intercepted_ids)} of "
           f"{requested_count} run(s) at {interceptor_url}")
    combined = list(warnings_list) + list(errors)
    if combined:
        msg += " \u2014 " + "; ".join(combined)

    return {
        "success": True,
        "message": msg,
        "data": {
            "intercepted": True,
            "batch_ids": intercepted_ids,
            "count": len(intercepted_ids),
            "requested_count": requested_count,
            "interceptor_url": interceptor_url,
            "warnings": warnings_list,
            "errors": errors,
            "multimask_url": multimask_url,
            "multimask_areas": (
                len((multimask_snapshot.get("state") or {}).get("areas") or [])
                if multimask_snapshot else 0
            ),
            "controlnets_url": controlnets_url,
            "controlnets_entries": (
                len((controlnets_snapshot.get("state") or {})
                    .get("controlnets") or [])
                if controlnets_snapshot else 0
            ),
        },
    }


def _make_intercepted_batch(
    *,
    index: int,
    count: int,
    workflow_name: str,
    prepared,
    seed: int,
    base_seed: int,
    multimask_snapshot: Optional[dict],
    controlnets_snapshot: Optional[dict],
    config: dict,
    param_slots: dict,
    interceptor_url: str,
) -> InterceptedBatch:
    """Build one InterceptedBatch from a prepared workflow.

    Snapshots everything the resume path will need: the prepared
    graph (for submit), crop bounds + paste config + rotation (for
    paste), the prompt node id (for the override), the three
    `@`-resource blobs (for display in the interceptor's canvas),
    the primary-output node id (for the download filter), and —
    when present — the multimask and controlnets snapshots (for
    display in the interceptor's panel).

    The `paste_config` snapshot is what makes capture-mode Sends
    correct: `comfy_paste_captured` uses it verbatim, so a change to
    the workflow's paste settings between intake and Send does not
    retroactively affect the batch.
    """
    # batch_id: suffix per-run index when count > 1 so ids are
    # distinct across runs of the same comfy_generate call.
    token = uuid.uuid4().hex[:12]
    batch_id = (
        f"intercept_{token}"
        if count == 1 else
        f"intercept_{token}_{index}"
    )

    # Resolve the prompt node.  The workflow's `prompt` Primitive slot,
    # if it has one, is where the override goes.  Look it up in the
    # load-time param_slots snapshot; the node is guaranteed to exist
    # in prepared.graph because the same snapshot was passed to
    # prepare_workflow.
    prompt_slot = param_slots.get("prompt") or {}
    prompt_node_id = prompt_slot.get("node_id")
    prompt_original = ""
    if prompt_node_id:
        node = prepared.graph.get(prompt_node_id) or {}
        v = (node.get("inputs") or {}).get("value", "")
        prompt_original = str(v) if v is not None else ""

    # Resolve the primary-output node id from the *prepared* graph so
    # the snapshot is consistent with what will actually run.  Any
    # `@`-titled SaveImage node in the graph wins; extraction is
    # wrapped in try/except because a workflow that failed slot
    # extraction at `comfy_load` time (duplicate @-titles) is still
    # interceptable — in that case we simply skip the filter and
    # fall back to "download every output" (pre-fix behaviour).
    primary_output_node_id: Optional[str] = None
    try:
        prepared_output_nodes = extract_output_nodes(prepared.graph)
        primary_output_node_id = _explicit_primary_output_node_id(
            prepared_output_nodes
        )
    except ValueError:
        pass

    # Pull the three resource blobs.
    blobs = prepared.blobs or {}
    canvas_bytes = blobs.get("@thecanvas", b"")
    sel_bytes = blobs.get("@theselection", b"")
    ctx_bytes = blobs.get("@thecontext", b"")

    def _b64(b: bytes) -> str:
        return base64.b64encode(b).decode("ascii") if b else ""

    warnings = list(prepared.warnings or [])
    if not prompt_node_id:
        warnings.append(
            "workflow has no 'prompt' Primitive slot; the interceptor "
            "prompt override will have no effect."
        )

    # Multimask snapshot fields, flattened from the optional dict.
    mm_url = None
    mm_state = None
    mm_masks: dict = {}
    if multimask_snapshot:
        mm_url = multimask_snapshot.get("url")
        mm_state = multimask_snapshot.get("state")
        mm_masks = multimask_snapshot.get("masks") or {}

    # Controlnets snapshot fields, flattened from the optional dict.
    cn_url = None
    cn_state = None
    cn_images: dict = {}
    if controlnets_snapshot:
        cn_url = controlnets_snapshot.get("url")
        cn_state = controlnets_snapshot.get("state")
        cn_images = controlnets_snapshot.get("images") or {}

    return InterceptedBatch(
        batch_id=batch_id,
        workflow_name=workflow_name,
        prepared_graph=prepared.graph,
        prompt_node_id=prompt_node_id,
        prompt_original=prompt_original,
        crop_bounds=tuple(prepared.crop_bounds),
        output_rotation=float(prepared.rotation),
        paste_config=dict(config["paste"]),
        base_seed=int(base_seed),
        seed=int(seed),
        canvas_b64=_b64(canvas_bytes),
        selection_b64=_b64(sel_bytes),
        context_b64=_b64(ctx_bytes),
        params_snapshot=dict(config.get("params") or {}),
        warnings=warnings,
        interceptor_url=interceptor_url,
        multimask_url=mm_url,
        multimask_state=mm_state,
        multimask_masks=mm_masks,
        controlnets_url=cn_url,
        controlnets_state=cn_state,
        controlnets_images=cn_images,
        primary_output_node_id=primary_output_node_id,
    )


def _post_intake(record) -> tuple:
    """POST one InterceptedBatch to the interceptor's intake endpoint.

    Returns `(ok, error_message)`.  On success `error_message` is an
    empty string.  Any failure (connection refused, timeout, non-JSON
    body, `{success: false}` response) is returned as
    `(False, reason)` so the caller can accumulate it in the
    batch-level errors list.

    The multimask and controlnets snapshots ride as SIBLINGS of
    `payload`, not inside it — `payload` is conceptually the inpaint
    data, and the two snapshot fields are a different concern the
    interceptor stores in its own state.

    `paste_config` is included in `payload` so the interceptor's
    capture-mode Send path has everything it needs to call
    `comfy_paste_captured` later without any further round-trip to
    the daemon.  See the module docstring, CAPTURE MODE.
    """
    url = record.interceptor_url
    body = {
        "task_id": record.batch_id,
        "source_label": record.workflow_name,
        "payload": {
            "canvas_b64":      record.canvas_b64,
            "selection_b64":   record.selection_b64,
            "context_b64":     record.context_b64,
            "prompt":          record.prompt_original,
            "workflow_name":   record.workflow_name,
            "params":          record.params_snapshot,
            "crop_bounds":     list(record.crop_bounds),
            "output_rotation": record.output_rotation,
            "paste_config":    dict(record.paste_config),
            "warnings":        list(record.warnings),
        },
    }
    if record.multimask_state is not None:
        body["multimask"] = {
            "url": record.multimask_url,
            "state": record.multimask_state,
            "masks": record.multimask_masks or {},
        }
    if record.controlnets_state is not None:
        body["controlnets"] = {
            "url": record.controlnets_url,
            "state": record.controlnets_state,
            "images": record.controlnets_images or {},
        }

    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(
            req, timeout=_INTAKE_TIMEOUT_S,
        ) as r:
            raw = r.read()
        parsed = json.loads(raw) if raw else {}
    except urllib.error.URLError as e:
        return False, f"unreachable: {e.reason}"
    except OSError as e:
        return False, f"io error: {e}"
    except ValueError as e:
        return False, f"bad response: {e}"

    if not isinstance(parsed, dict):
        return False, "response not an object"
    if not parsed.get("success", False):
        return False, str(
            parsed.get("message") or "rejected by interceptor"
        )
    return True, ""


def notify_interceptor_cancel(url: str,
                              batch_id: Optional[str]) -> None:
    """Best-effort POST to the interceptor's `/cancel` sibling.

    Called by `comfy_cancel` (in `comfyui_generation.py`) when it
    drops an intercepted batch, so the interceptor's own task list can
    mark the item cancelled before the user tries to run it and gets
    "batch expired or unknown".  Failure is swallowed: the
    interceptor's resume path handles a missing batch gracefully.

    Note: this is only meaningful BEFORE `comfy_resume_intercepted`
    has run.  After it runs (regardless of capture_mode), the batch
    is gone from `_intercepted_batches`, `comfy_cancel` finds nothing,
    and no cancel notification is sent — which is correct: the
    generation has already finished and the images are in the
    interceptor's captured store.
    """
    if not url:
        return
    cancel_url = None
    try:
        from urllib.parse import urlparse, urlunparse
        p = urlparse(url)
        path_parts = p.path.rstrip("/").rsplit("/", 1)
        if len(path_parts) == 2 and path_parts[1] == "intake":
            cancel_url = urlunparse(
                p._replace(path=path_parts[0] + "/cancel")
            )
        else:
            if len(path_parts) == 2:
                cancel_url = urlunparse(
                    p._replace(path=path_parts[0] + "/cancel")
                )
            else:
                cancel_url = urlunparse(
                    p._replace(path="/intercept/cancel")
                )
    except Exception:
        return

    body: dict = {}
    if batch_id:
        body["task_id"] = batch_id
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        cancel_url, data=data, method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=5.0) as r:
            r.read()
    except Exception as e:
        print(
            f"[comfyui] interceptor cancel notify "
            f"({cancel_url}) failed: {e}",
            flush=True,
        )


# ---------------------------------------------------------------------------
#  Resume poll loop
# ---------------------------------------------------------------------------

def poll_job_for_resume(
    proxy: ProxyV2, job_id: str, *, timeout: float,
) -> Optional[dict]:
    """Poll one proxy job to terminal.  Standalone helper for the
    resume path (no `_BatchRecord` available — the resume runs
    outside a batch)."""
    deadline = time.monotonic() + timeout
    last_error: Optional[str] = None

    while time.monotonic() < deadline:
        try:
            job = proxy.get_job(job_id)
        except ProxyUnreachable as e:
            last_error = str(e)
            time.sleep(_POLL_INTERVAL_S)
            continue
        except ProxyHTTPError as e:
            if e.status == 404:
                return {
                    "id": job_id,
                    "status": "expired",
                    "outputs": [],
                    "error": {
                        "code": "not_found",
                        "message": "job unknown to proxy",
                    },
                }
            last_error = str(e)
            time.sleep(_POLL_INTERVAL_S)
            continue

        status = job.get("status")
        if status in ("succeeded", "failed", "canceled", "expired"):
            return job

        time.sleep(_POLL_INTERVAL_S)

    if last_error:
        print(
            f"[comfyui] resume poll {job_id[:8]} timed out; "
            f"last error: {last_error}",
            flush=True,
        )
    return None


# ---------------------------------------------------------------------------
#  Intercept commands
# ---------------------------------------------------------------------------

class InterceptCommands(AutoDispatchHandler):

    def __init__(self, parent):
        self.parent = parent
        super().__init__()

    @command(
        category="comfyui",
        help_text="Enable or disable interceptor routing of "
                  "comfy_generate. When enabled, comfy_generate "
                  "prepares the workflow and hands it to the "
                  "interceptor playground; the interceptor resumes "
                  "generation when the user clicks Run. Pass only "
                  "--url to change the URL without touching the "
                  "enabled flag.",
        args={
            "--enabled": {"type": "bool", "default": None,
                          "help": "True to enable, False to disable. "
                                  "Omit to leave unchanged."},
            "--url":     {"type": "str", "default": None,
                          "help": "Interceptor intake URL. Omit to "
                                  "leave unchanged."},
        },
    )
    def comfy_set_intercept(self, enabled=None, url=None):
        from .comfyui_types import _save_intercept_config

        parent = self.parent
        changed = False
        if enabled is not None:
            parent._intercept_enabled = bool(enabled)
            changed = True
        if url is not None:
            parent._intercept_url = str(url)
            changed = True
        if changed:
            _save_intercept_config(
                parent._intercept_enabled, parent._intercept_url,
            )

        state = "enabled" if parent._intercept_enabled else "disabled"
        return {
            "success": True,
            "message": (
                f"intercept {state}; url={parent._intercept_url}"
            ),
            "data": {
                "enabled": parent._intercept_enabled,
                "url": parent._intercept_url,
            },
        }

    @command(
        category="comfyui",
        help_text="Resume an intercepted batch: apply the prompt "
                  "override (if any) in-place on the prepared graph, "
                  "then submit / poll / download / route-or-paste. "
                  "Returns the same shape as comfy_generate's success "
                  "path. The batch record is removed from the daemon "
                  "on entry — a second call on the same batch_id "
                  "returns 'expired or unknown'.  The interceptor is "
                  "expected to have pushed an updated multimask state "
                  "before calling this; the daemon does not push "
                  "multimask state itself.  Controlnets state is NOT "
                  "pushed back — controlnet configuration is "
                  "workflow-authority, not per-run intent.  When "
                  "--capture_mode is True, the daemon does NOT paste "
                  "into Krita and does NOT publish an outpaint_result "
                  "event; instead it returns the raw downloaded "
                  "images as data.captured (see the module docstring, "
                  "CAPTURE MODE).",
        args={
            "--batch_id":         {"type": "str", "required": True,
                                   "help": "batch id from the intake "
                                           "response."},
            "--prompt_override":  {"type": "str", "default": None,
                                   "help": "New prompt to substitute "
                                           "into the workflow's "
                                           "'prompt' Primitive. "
                                           "No-op if the workflow has "
                                           "no such slot."},
            "--capture_mode":     {"type": "bool", "default": False,
                                   "help": "If True, return the raw "
                                           "downloaded images to the "
                                           "caller instead of pasting "
                                           "into Krita.  The interceptor "
                                           "stores them and lets the "
                                           "user Send individually via "
                                           "comfy_paste_captured."},
        },
    )
    def comfy_resume_intercepted(self, batch_id,
                                 prompt_override=None,
                                 capture_mode=False):
        parent = self.parent

        # Sweep first so an expired record cannot be resumed.
        parent._sweep_expired_intercepts()

        with parent._intercepted_lock:
            record = parent._intercepted_batches.pop(batch_id, None)
        if record is None:
            return {
                "success": False,
                "message": (
                    f"batch {batch_id!r} expired or unknown"
                ),
            }

        # Apply the prompt override in-place on the prepared graph.
        prompt_override_applied = False
        if prompt_override is not None:
            if record.prompt_node_id:
                node = record.prepared_graph.get(record.prompt_node_id)
                if node is not None and "inputs" in node:
                    node["inputs"]["value"] = str(prompt_override)
                    prompt_override_applied = True

        # Notify the docker the batch is gone from the review queue.
        parent._publish_state_change()

        # ---- resolve resources for the resume ----
        try:
            proxy = parent.get_proxy_client()
        except (ProxyUnreachable, ImportError) as e:
            return {"success": False,
                    "message": f"proxy unavailable: {e}"}

        doc = _get_live_active_document()
        if doc is None:
            return {"success": False,
                    "message": "No active document in Krita"}
        ok, msg = _check_color_mode(doc)
        if not ok:
            return {"success": False, "message": msg}

        started = time.time()

        # ---- submit ----
        try:
            job = proxy.submit_job(record.prepared_graph)
        except ProxyHTTPError as e:
            if proxy.pid:
                invalidate_asset_cache(proxy.pid)
            return {
                "success": False,
                "message": f"submit failed: {e} (code={e.code})",
                "data": {
                    "batch_id": record.batch_id,
                    "prompt_override_applied": prompt_override_applied,
                },
            }
        except ProxyUnreachable as e:
            parent.invalidate_proxy_client()
            return {
                "success": False,
                "message": f"submit failed: {e}",
                "data": {
                    "batch_id": record.batch_id,
                    "prompt_override_applied": prompt_override_applied,
                },
            }

        job_id = job["id"]

        # ---- poll ----
        terminal = poll_job_for_resume(
            proxy, job_id, timeout=_RESUME_POLL_TIMEOUT_S,
        )
        if terminal is None:
            return {
                "success": False,
                "message": "poll timed out",
                "data": {
                    "batch_id": record.batch_id,
                    "job_id": job_id,
                },
            }

        status = terminal.get("status")
        if status != "succeeded":
            err = (terminal.get("error") or {}).get("message") or status
            return {
                "success": False,
                "message": f"job {status}: {err}",
                "data": {
                    "batch_id": record.batch_id,
                    "job_id": job_id,
                    "status": status,
                },
            }

        # ---- download ----
        downloaded = download_outputs(
            proxy, terminal,
            primary_node_id=record.primary_output_node_id,
        )
        if not downloaded:
            return {
                "success": False,
                "message": "job succeeded but produced no "
                           "retrievable outputs",
                "data": {
                    "batch_id": record.batch_id,
                    "job_id": job_id,
                },
            }

        # ---- CAPTURE MODE — skip paste and outpaint, return raw images ----
        #
        # Capture mode is the "review before applying" path: the user
        # gets the raw images back and decides later (via Send in the
        # interceptor's Captured section) whether to paste any of
        # them, and to which document.  Repeats of the same Send are
        # allowed — the interceptor never pops the stored entry.
        #
        # No paste means the user's original document is untouched.
        # No outpaint_result event means an open outpaint tab will
        # not auto-update; that is intentional (the user has not yet
        # decided where the image belongs).
        #
        # See the module docstring, CAPTURE MODE.
        if capture_mode:
            captured = []
            for out in downloaded:
                png_bytes = out.get("png_bytes") or b""
                if not png_bytes:
                    continue
                try:
                    w, h = _png_dimensions(png_bytes)
                except Exception:
                    w, h = 0, 0
                h_hex = hashlib.sha256(png_bytes).hexdigest()[:16]
                captured.append({
                    "hash":    h_hex,
                    "b64":     base64.b64encode(png_bytes).decode("ascii"),
                    "width":   int(w),
                    "height":  int(h),
                    "name":    out.get("name", ""),
                    "node_id": out.get("node_id", ""),
                })
            elapsed = time.time() - started
            return {
                "success": True,
                "message": (
                    f"Captured {len(captured)} image(s) \u2014 "
                    f"not yet sent"
                ),
                "data": {
                    "batch_id": record.batch_id,
                    "job_id": job_id,
                    "workflow": record.workflow_name,
                    "capture_mode": True,
                    "image_count": len(captured),
                    "timing": round(elapsed, 3),
                    "prompt_override_applied": prompt_override_applied,
                    "captured": captured,
                },
            }

        # ---- routing: DESTINATION (control param) first, OUTPAINT fallback ----
        #
        # Mirrors the routing in
        # comfyui_generation._comfy_generate_impl.  The snapshot was
        # captured at intake time (in _make_intercepted_batch) from
        # config["params"], which had already been merged with the
        # playground registry's control-param values before the
        # intercept branch ran.  So record.params_snapshot carries
        # the DESTINATION that was in effect at intercept, not at
        # resume time — a change to the registry value between
        # intercept and resume does not retroactively change which
        # way this batch runs.  That matches "what you reviewed is
        # what runs."
        destination = record.params_snapshot.get("DESTINATION")
        if destination is not None:
            is_outpaint = (destination == "playground")
        else:
            is_outpaint = (
                record.params_snapshot.get("OUTPAINT") is True
            )

        if is_outpaint:
            # Skip paste.  The outpaint result is larger than the
            # source canvas and pasting would either fail the layer
            # bounds check or require resize_canvas=true.  Publish
            # each raw output as an `outpaint_result` event instead;
            # the outpaint playground's subscriber picks it up and
            # displays it in the browser, where Send to Krita
            # materializes it as a new doc on explicit user action.
            #
            # The Krita document is untouched — the interceptor's
            # `result` data reports `outpaint: True` and no layer
            # names so the UI can render "result published" instead
            # of "pasted N layer(s)."
            for out in downloaded:
                _publish_outpaint_result(out, doc)
            elapsed = time.time() - started
            return {
                "success": True,
                "message": (
                    f"Outpaint result published to playground "
                    f"({len(downloaded)} image(s))"
                ),
                "data": {
                    "batch_id": record.batch_id,
                    "job_id": job_id,
                    "workflow": record.workflow_name,
                    "outpaint": True,
                    "image_count": len(downloaded),
                    "timing": round(elapsed, 3),
                    "prompt_override_applied": prompt_override_applied,
                },
            }

        # ---- paste ----
        seed_suffix = (
            record.seed if record.base_seed != record.seed else None
        )

        with parent._paste_lock:
            try:
                paste_result_dict = paste_result(
                    doc,
                    downloaded,
                    crop_bounds=record.crop_bounds,
                    paste_config=record.paste_config,
                    job_id=job_id,
                    seed_suffix=seed_suffix,
                    output_rotation=record.output_rotation,
                )
            except Exception as e:
                import traceback
                print("[comfyui] resume paste raised:", flush=True)
                traceback.print_exc()
                return {
                    "success": False,
                    "message": f"paste raised: {e}",
                    "data": {
                        "batch_id": record.batch_id,
                        "job_id": job_id,
                    },
                }

            if not paste_result_dict.get("success"):
                return paste_result_dict

            pdata = paste_result_dict.get("data") or {}
            elapsed = time.time() - started

            return {
                "success": True,
                "message": paste_result_dict.get("message") or "Pasted",
                "data": {
                    "batch_id": record.batch_id,
                    "job_id": job_id,
                    "workflow": record.workflow_name,
                    "layer_names": list(pdata.get("layer_names") or []),
                    "output_count": int(pdata.get("output_count", 0)),
                    "image_count": len(downloaded),
                    "timing": round(elapsed, 3),
                    "prompt_override_applied": prompt_override_applied,
                },
            }

    @command(
        category="comfyui",
        help_text="Discard an intercepted batch without running it. "
                  "Idempotent; returns success even if the batch was "
                  "already gone.",
        args={
            "--batch_id": {"type": "str", "required": True},
        },
    )
    def comfy_discard_intercepted(self, batch_id):
        parent = self.parent
        parent._sweep_expired_intercepts()

        with parent._intercepted_lock:
            existed = (
                parent._intercepted_batches.pop(batch_id, None)
                is not None
            )

        if existed:
            return {
                "success": True,
                "message": f"discarded {batch_id!r}",
                "data": {"batch_id": batch_id, "discarded": True},
            }
        return {
            "success": True,
            "message": f"batch {batch_id!r} was already gone",
            "data": {"batch_id": batch_id, "discarded": False},
        }

    @command(
        category="comfyui",
        help_text="List intercepted batches currently awaiting review.",
        args={},
    )
    def comfy_list_intercepted(self, params):
        parent = self.parent
        parent._sweep_expired_intercepts()

        with parent._intercepted_lock:
            entries = [
                {
                    "batch_id":       r.batch_id,
                    "workflow_name":  r.workflow_name,
                    "created_at":     r.created_at,
                    "expiry_at":      r.expiry_at,
                    "interceptor_url": r.interceptor_url,
                    "multimask_url":  r.multimask_url,
                    "has_multimask":  r.multimask_state is not None,
                    "controlnets_url": r.controlnets_url,
                    "has_controlnets": r.controlnets_state is not None,
                }
                for r in parent._intercepted_batches.values()
            ]
        entries.sort(key=lambda e: e["created_at"])

        return {
            "success": True,
            "message": f"{len(entries)} intercepted batch(es)",
            "data": {
                "batches": entries,
                "interceptor_url": parent._intercept_url,
                "enabled": parent._intercept_enabled,
            },
        }

    @command(
        category="comfyui",
        help_text="Paste a single captured image (from a prior "
                  "capture_mode resume) into the active Krita document. "
                  "Called by the interceptor's Send action.  Repeatable "
                  "— the same image can be sent multiple times, each "
                  "creating a new layer.  Does NOT publish "
                  "paste_applied or canvas_update events; those are "
                  "reserved for the batch pipeline.",
        args={
            "--image_b64":      {"type": "str",   "required": True,
                                 "help": "Base64 PNG of the captured "
                                         "image."},
            "--crop_bounds":    {"type": "json",  "required": True,
                                 "help": "[x, y, w, h] in document "
                                         "coordinates — usually the "
                                         "source's crop_bounds."},
            "--output_rotation": {"type": "float", "default": 0.0,
                                  "help": "Rotation in degrees that "
                                          "the batch ran under, from "
                                          "the source's "
                                          "output_rotation."},
            "--paste_config":   {"type": "json",  "required": False,
                                 "help": "Dict of paste_config "
                                         "(name, x, y, batch_mode, "
                                         "resize_canvas) from the "
                                         "source's paste_config. "
                                         "The 'name' key (if set) "
                                         "controls the layer name."},
        },
    )
    def comfy_paste_captured(self, params):
        parent = self.parent

        image_b64 = params.get("image_b64") or ""
        if not image_b64:
            return {"success": False, "message": "image_b64 is required"}

        try:
            png = base64.b64decode(image_b64)
        except Exception as e:
            return {"success": False, "message": f"bad base64: {e}"}

        crop_bounds_raw = params.get("crop_bounds")
        if not crop_bounds_raw:
            return {"success": False, "message": "crop_bounds is required"}
        try:
            if isinstance(crop_bounds_raw, str):
                crop_bounds_raw = json.loads(crop_bounds_raw)
            crop_bounds = tuple(int(x) for x in crop_bounds_raw)
            if len(crop_bounds) != 4:
                raise ValueError("crop_bounds must be 4 ints")
        except (TypeError, ValueError) as e:
            return {"success": False,
                    "message": f"bad crop_bounds: {e}"}

        try:
            output_rotation = float(params.get("output_rotation") or 0.0)
        except (TypeError, ValueError):
            output_rotation = 0.0

        paste_config_raw = params.get("paste_config") or {}
        try:
            if isinstance(paste_config_raw, str):
                paste_config_raw = json.loads(paste_config_raw)
            paste_config = dict(paste_config_raw)
        except (TypeError, ValueError) as e:
            return {"success": False,
                    "message": f"bad paste_config: {e}"}

        if not paste_config.get("name"):
            paste_config["name"] = "Interceptor captured"

        doc = _get_live_active_document()
        if doc is None:
            return {"success": False,
                    "message": "No active document in Krita"}

        with parent._paste_lock:
            try:
                result = paste_result(
                    doc,
                    [{
                        "png_bytes": png,
                        "name":      paste_config["name"],
                        "node_id":   "_captured",
                        "type":      "output",
                    }],
                    crop_bounds=crop_bounds,
                    paste_config=paste_config,
                    job_id="captured",
                    seed_suffix=None,
                    output_rotation=output_rotation,
                )
            except Exception as e:
                import traceback
                print("[comfyui] comfy_paste_captured raised:", flush=True)
                traceback.print_exc()
                return {
                    "success": False,
                    "message": f"paste raised: {e}",
                }

        print(f"[comfyui] comfy_paste_captured: "
              f"{result.get('message', '')}", flush=True)
        return result