"""HTTP routes for the inpaint playground.

The playground is a state synchronizer and a pixel source.  It no
longer submits generation and no longer writes Krita scratch layers.

Routes
======

    POST /sync              update the playground's in-memory state
                            (canvas_b64, selection_b64, rotation,
                            context rect, dims).  No Krita writes.
    POST /resources         atomic fetch of the whole prepare-time
                            state: `{frame, canvas, selection,
                            rotation}` in one round-trip.
    POST /canvas_b64        return the cached canvas blob
                            (`{success, b64, width, height}`)
    POST /selection_b64     return the cached selection blob
                            (`{success, b64, width, height}` with
                            `b64` possibly null when no mask is
                            selected — the caller uses all-white)

    POST /version           liveness probe.  The daemon's playground
                            sweep (see `kritomatic_daemon/handlers/
                            playgrounds.py`) POSTs this every 300 s
                            and removes our registry entry if it does
                            not get an HTTP response.  Registered
                            here so the playground answers even on
                            older daemon builds that predate pgkit's
                            built-in `/version` route.  Response is
                            `{"success": true, "version": ""}` — we
                            have no version state worth advertising
                            (all mutable state is queried via
                            `/resources`, `/rotation`, and
                            `/crop_frame`).
    POST /playground_reregister  single-shot re-registration with
                            the daemon.  Called by `pg_autosync.js`
                            when it detects that the daemon has
                            removed our registry entry — the sweep
                            can misjudge liveness (see
                            `kritomatic_daemon/handlers/playgrounds.py`'s
                            SWEEP: WHAT "DEAD" MEANS), and the
                            browser's autosync is the fastest path to
                            recovery.  Response is `{"success": bool}`.
    POST /rotation          return the last rotation pushed via /sync
    POST /crop_frame        authoritative crop frame the daemon applies
                            to @thecanvas before submission; multimask
                            consumes the same frame to transform its
                            masks.  Everything downstream (canvas,
                            selection, context mask, multimask area
                            masks) ends up at the same cropW × cropH.
    POST /comfy/status      ComfyUI preflight
    POST /comfy/active_state  proxy the daemon's `comfy_status`

    POST /krita/status      kritomatic daemon reachable?
    POST /krita/import      fetch active document composite from Krita
    POST /krita/import_masks  fetch selected mask or paint layer(s)
    POST /krita/resource_image  resolve a `{source, layer_name}` spec
                                to a PNG data URL
    POST /rebind_document   clear the pinned target document and
                            re-capture from the daemon's activeDocument()

CANVAS_PUSH SUBSCRIBER (Slices D + E)
=====================================
Besides answering HTTP requests, this module runs a background thread
(`_canvas_subscriber_loop`) that connects to the daemon's event stream
(port 12347) and forwards two event types to every browser client
connected to the inpaint server's `/remote` WebSocket:

  · `paste_applied` (per paste, Slice E) — forwarded as a `patch` on
    the `paste.applied` field:

        {"type": "patch",
         "values": {"paste.applied": {hash, b64, paste_x, paste_y,
                                      width, height, doc_name}}}

    The browser's `applyPastedCanvas` composites the pasted PNG over
    its pre-paste canvas for optimistic display (~20-90 ms).  For the
    common inpaint case (checkbox off, no rotation) the pasted PNG
    IS the full new canvas, so the browser takes a fast-path that
    just replaces `board.imageEl` — ~20 ms, no compositing.

  · `canvas_update` (once at batch end, Slice D) — forwarded as a
    `patch` on the `canvas.pushed` field:

        {"type": "patch",
         "values": {"canvas.pushed": {hash, b64, width, height,
                                      doc_name}}}

    The browser's `applyPushedCanvas` replaces the optimistic
    composite with the authoritative `doc.projection()` output.  For
    inpaint this is visually identical to the optimistic version
    (same pixels, different PNG encoding), so no flicker; for edge
    cases (blend modes, user painting mid-batch) it corrects drift.

The two-event structure is what makes "playground updates at the
same time as Krita" possible without paying the `doc.projection()`
cost on the perceived-latency path.  See
`kritomatic_daemon/handlers/comfyui_generation.py`'s CANVAS_PUSH
module docstring section for the daemon side.

`set_browser_hub(hub)` must be called once, before
`start_canvas_subscriber()`, so the subscriber has somewhere to
forward to.  `inpaint_playground.py` does both — it creates a
`pgkit.remote_hub.Hub`, passes it to `kit_serve(hub=...)` so the
`/remote` WebSocket endpoint uses it, and calls `set_browser_hub`
with the same instance.

WHY NO KRITA SCRATCH LAYERS
===========================
The canvas and selection used to round-trip through Krita scratch
layers (`thecanvas`, `theselection`) via `comfy_set_layer_pixels` on
`/sync`, and the daemon read them from Krita.  That had three
problems:

  · On boot, autosync's first-canvas-arrival would write an
    all-white `theselection` paint layer onto the user's stack
    (visible garbage).
  · The round-trip was pure overhead; the daemon knows the doc and
    crop bounds already.
  · The scratch layers shadowed real Krita layers of the same name.

Now `/sync` is a pure memory write.  The daemon queries
`/resources` at `prepare_workflow` time and substitutes the pixels
into the graph directly (via the same `core/ASSET` rewrite
`controlnets_playground` uses) — no pull node, no Krita layer, no
boot-time artifact.

PINNED TARGET DOCUMENT
======================
Every `/krita/*` daemon call that touches Krita document state
(reading the composite, reading a named layer, reading mask layers)
falls back to `Krita.instance().activeDocument()` when no document is
named.  That fallback is fine for a single-client workflow, but breaks
when another playground steals the active tab — notably controlnets'
Push-to-Krita, which calls `create_new_with_dimensions` → `addView`,
activating `kritomatic_controlnets` mid-session.

This module pins the target document on the first daemon response
that reports one, and passes the pin on every subsequent call:

    · `_capture_document_from_response` pins once, from
      `data.document` (every doc-targeting command returns it).
    · `_send_with_pin` injects `command[doc_arg] = pin` on every
      subsequent call.
    · A "document … not found" response clears the pin and retries
      unpinned once, re-capturing from `activeDocument()` — the
      self-healing case: user closed the pinned doc, opened another.
    · `/rebind_document` is the manual escape hatch: user switched
      Krita tabs back to the doc they want inpaint to follow, clicks
      "⟲ Rebind doc", the pin re-captures.

Layer-missing errors ("Layer not found: …") do NOT trigger a rebind —
those are real content errors, not stale-doc errors, and rebinding on
them would mask them.

CROP FRAME
==========
`/crop_frame` returns `{theta, W, H, Wp, Hp, cropX, cropY, cropW,
cropH, inpaintEnabled, contextRect}`.  It is the definitive answer
to "what does the daemon crop @thecanvas to."  The math:

  · theta = 0: crop = the effective context rect clamped to the
    canvas.  The effective context rect is the user's drawn rect when
    the checkbox is on; when the checkbox is off, `handle_sync` has
    synthesized a full-canvas rect `(0, 0, W, H)`, so the crop is the
    whole canvas.

  · theta ≠ 0: rotate the frame to W'×H'; translate the effective
    context rect into the rotated frame by
    ((W'-W)//2 + cx, (H'-H)//2 + cy).  The translated rect's
    axis-aligned position in the rotated frame matches the *visual*
    position of the rect over the rotated image, so corners of the
    diamond are fully coverable by a crop that reaches them.  Crops
    that extend past the W'×H' frame are honoured — the daemon
    extends the canvas to cover them.  This is a pure translation,
    NOT a rotation of the context rect.

    When the checkbox is off, the effective context rect is the full
    canvas (0, 0, W, H), so the crop is the central W×H region of the
    W'×H' rotated frame — the same as if the user had drawn a
    context rect covering the whole canvas at θ=0 and rotated.

`inpaintEnabled` is always True once a canvas has been synced — the
synthesized full-canvas rect makes the "disabled" branch
structurally identical to the "enabled" branch.  Before any canvas
has been synced (empty state), `/crop_frame` returns
`{success: true, frame: null}` and the daemon falls back to its
legacy un-rotated path.

CONTEXT RECT QUERY
==================
The context rect used for cropping is:

  · The user's rect, when the checkbox is on.
  · A synthesized full-canvas rect (0, 0, W, H) when the checkbox
    is off — i.e. "inpaint the whole canvas."  This makes the
    checkbox a pure "restrict the inpaint area" toggle: off means
    "inpaint everything," not "fall back to whatever @thecontext
    layer happens to contain."
  · Before any canvas has been synced, W and H are 0, so no rect
    can be synthesized; `/crop_frame` returns None and the daemon
    falls back to its legacy path.

Both `/sync` and `/crop_frame` are liveness-gated: kill the playground
server, and the daemon's calls fail, falls back to legacy behavior
(no rotation, no context rect).

SYNC FAILURE LOGGING
====================
Every `handle_sync` failure path (bad payload, etc.) produces one
`[inpaint] sync error: <reason>` line on the server's stdout,
alongside the JSON error response that goes back to the browser.

The success path logs `sync: cached [...] rotation=...
context=...`.  Since `/sync` no longer contacts the daemon, the only
failure modes left are payload-shape errors; transport failures are
gone.  The browser mirrors any `/sync` failure via
`flashStatus(..., "bad")` in `pg_sync.js` on the first failure of a
streak, so both sides agree on what went wrong and neither side
depends on the other for observability.  See `pg_sync.py`'s module
docstring, FAILURE MIRRORING."""

from __future__ import annotations

import base64
import math
import struct
import threading
from io import BytesIO
from typing import Optional

from PIL import Image

from pgruntime import daemon_client as krita_client
from pgruntime import krita_pin
from pgruntime import standard_routes
from pgruntime.canvas_push import make as make_canvas_push
from pgruntime.daemon_registry import reregister_handler
from pgruntime.daemon_routes import daemon_route_handlers
from pgruntime.ports import port_for


COMFY_HOST = "127.0.0.1"
COMFY_PORT = 8188

SYNC_TIMEOUT = 30.0

# Playground identity, matching the daemon-side registration contract.
# These live here (not in inpaint_playground.py) because
# `handle_playground_reregister` needs them, and having the server
# import from its own entry point would create a cycle.
# `inpaint_playground.py` re-imports these for its own use — see the
# module docstring, PLAYGROUND IDENTITY.
PLAYGROUND_ID   = "inpaint"
PLAYGROUND_NAME = "Inpaint"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = [
    # User-editable via the docker's Playgrounds section.
    {"id": "@thecanvas"},
    # Managed internally by the playground.  Claimed from Resources
    # so the user cannot edit them out of sync with what the
    # playground derives; not shown in the Playgrounds section.
    {"id": "@thecontext", "managed_by_playground": True},
    {"id": "@theselection", "managed_by_playground": True},
]


def _log(msg: str) -> None:
    print(f"[inpaint] {msg}", flush=True)


# ---------------------------------------------------------------------------
#  State — rotation, context rect, canvas dims, selection b64,
#          pinned target document.
# ---------------------------------------------------------------------------

_state_lock = threading.Lock()
_rotation: float = 0.0
_context_state: dict = {
    "enabled": False, "x": 0, "y": 0, "w": 0, "h": 0,
}
_canvas_w: int = 0
_canvas_h: int = 0
_canvas_b64: str = ""
_selection_b64: str = ""

# ---------------------------------------------------------------------------
#  Canvas-push subscriber (Slices D + E)
# ---------------------------------------------------------------------------

_canvas_push = None

def set_browser_hub(hub) -> None:
    global _canvas_push
    _canvas_push = make_canvas_push(hub, log_prefix="inpaint")

def start_canvas_subscriber() -> None:
    if _canvas_push is not None:
        _canvas_push.start()


# ---------------------------------------------------------------------------
#  PNG helpers
# ---------------------------------------------------------------------------

def _decode_bbox(b64: str) -> Optional[tuple[int, int, int, int]]:
    """Return the tight bbox of non-zero pixels in a grayscale PNG."""
    try:
        raw = base64.b64decode(b64)
        img = Image.open(BytesIO(raw)).convert("L")
        bbox = img.getbbox()
        if bbox is None:
            return None
        x0, y0, x1, y1 = bbox
        return (x0, y0, x1 - x0, y1 - y0)
    except Exception:
        return None


# ---------------------------------------------------------------------------
#  /playground_reregister — recovery path when the sweep drops us
# ---------------------------------------------------------------------------

handle_playground_reregister = reregister_handler(
    PLAYGROUND_ID, PLAYGROUND_NAME, PLAYGROUND_PORT,
    layer_slots=LAYER_SLOTS,
)


# ---------------------------------------------------------------------------
#  /sync — pure memory write (no Krita round-trip)
# ---------------------------------------------------------------------------

def handle_sync(payload: dict) -> dict:
    global _rotation, _context_state, _canvas_w, _canvas_h
    global _canvas_b64, _selection_b64

    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}

    try:
        rotation = float(payload.get("rotation", 0.0)) % 360.0
    except (TypeError, ValueError):
        rotation = 0.0

    context_state = {
        "enabled": bool(payload.get("context_enabled", False)),
        "x": int(payload.get("context_x", 0)),
        "y": int(payload.get("context_y", 0)),
        "w": int(payload.get("context_w", 0)),
        "h": int(payload.get("context_h", 0)),
    }

    canvas_b64    = payload.get("canvas_b64")
    selection_b64 = payload.get("selection_b64")

    with _state_lock:
        _rotation = rotation
        if canvas_b64:
            _canvas_b64 = canvas_b64
            _canvas_w, _canvas_h = _png_dims_from_b64(canvas_b64)
        if selection_b64:
            _selection_b64 = selection_b64

        # Effective context state.
        #
        # When the checkbox is on, the user's rect is authoritative.
        # When it is off, synthesize a full-canvas rect (0, 0, W, H)
        # so the disabled branch behaves identically to "checkbox on
        # with a context rectangle covering the whole canvas."  This
        # makes the checkbox a pure "restrict the inpaint area"
        # toggle: off means "inpaint everything", not "fall back to
        # whatever @thecontext layer happens to contain".
        #
        # Before the first canvas has been synced, _canvas_w/_canvas_h
        # are 0, so no rect can be synthesized; _compute_crop_frame
        # returns None in that case and the daemon falls back to its
        # legacy path.
        if context_state["enabled"]:
            _context_state = context_state
        elif _canvas_w > 0 and _canvas_h > 0:
            _context_state = {
                "enabled": True,
                "x": 0, "y": 0,
                "w": _canvas_w, "h": _canvas_h,
            }
        else:
            _context_state = context_state

    cached = []
    if canvas_b64:
        cached.append("canvas")
    if selection_b64:
        cached.append("selection")

    _log(f"sync: cached {cached} rotation={rotation} "
         f"context={_context_state}")

    return {
        "success": True,
        "rotation": rotation,
        "context": _context_state,
        "cached": cached,
    }


# ---------------------------------------------------------------------------
#  /resources — atomic multi-field fetch (Slice C)
# ---------------------------------------------------------------------------

def handle_resources(_payload) -> dict:
    """Return every field `prepare_workflow` needs, atomically.

    One `_state_lock` acquisition covers the frame, canvas, selection,
    and rotation.  No torn reads between "read frame" and "read
    canvas": a rotate-between-calls race that the three-call sequence
    (Slice B) had is impossible here.

    Return shape (see the module docstring, /resources):

        {
          "success":   True,
          "rotation":  float,
          "frame":     {...} or None,
          "canvas":    {"b64": str, "width": int, "height": int} or None,
          "selection": {"b64": str, "width": int, "height": int} or None,
        }

    `frame` is `None` before the first canvas sync — the caller must
    fall back to the legacy un-rotated path in that case.  `canvas`
    is `None` under the same condition (see the docstring for the
    invariant that ties the two together).  `selection` is `None`
    when no mask has been selected; the caller uses all-white.
    """
    with _state_lock:
        rotation = _rotation
        # Build the frame inside the same lock so it cannot observe
        # a `_canvas_w` / `_context_state` / `_rotation` triple that
        # was not true at some single moment in time.
        frame = _compute_crop_frame_locked()
        canvas_b64 = _canvas_b64 or None
        canvas_w = _canvas_w
        canvas_h = _canvas_h
        selection_b64 = _selection_b64 or None

    canvas = None
    if canvas_b64 is not None:
        canvas = {
            "b64": canvas_b64,
            "width": canvas_w,
            "height": canvas_h,
        }

    selection = None
    if selection_b64 is not None:
        selection = {
            "b64": selection_b64,
            "width": canvas_w,
            "height": canvas_h,
        }

    return {
        "success": True,
        "rotation": rotation,
        "frame": frame,
        "canvas": canvas,
        "selection": selection,
    }


# ---------------------------------------------------------------------------
#  /rotation — liveness-gated value source for the daemon
# ---------------------------------------------------------------------------

def handle_rotation(_payload) -> dict:
    with _state_lock:
        rotation = _rotation
    return {"rotation": rotation}


# ---------------------------------------------------------------------------
#  /crop_frame — authoritative crop window
# ---------------------------------------------------------------------------

def _compute_crop_frame_locked() -> Optional[dict]:
    """Compute the crop frame assuming `_state_lock` is already held.

    Pulled out of `_compute_crop_frame` so `handle_resources` can
    capture the frame atomically with the canvas and selection blobs
    under a single `_state_lock` acquisition.  Everything below
    assumes the caller holds `_state_lock` and reads the module-level
    state directly.
    """
    W = _canvas_w
    H = _canvas_h
    theta = _rotation
    ctx = dict(_context_state)

    if W <= 0 or H <= 0:
        return None

    # The effective context is always populated after the first canvas
    # sync — handle_sync synthesizes a full-canvas rect when the
    # checkbox is off.  Defensive fallback: if it's somehow not set,
    # treat the whole canvas as the context, matching the synthesized
    # rect's semantics.
    if (ctx.get("enabled")
            and ctx.get("w", 0) > 0
            and ctx.get("h", 0) > 0):
        context_rect = (int(ctx["x"]), int(ctx["y"]),
                        int(ctx["w"]), int(ctx["h"]))
    else:
        context_rect = (0, 0, W, H)

    if theta == 0:
        x0 = max(0, context_rect[0])
        y0 = max(0, context_rect[1])
        x1 = min(W, context_rect[0] + context_rect[2])
        y1 = min(H, context_rect[1] + context_rect[3])
        if x1 > x0 and y1 > y0:
            return {
                "theta": 0, "W": W, "H": H, "Wp": W, "Hp": H,
                "cropX": x0, "cropY": y0,
                "cropW": x1 - x0, "cropH": y1 - y0,
                "inpaintEnabled": True,
                "contextRect": list(context_rect),
            }
        # Degenerate rect after clamping (shouldn't happen): fall back
        # to full canvas.
        return {
            "theta": 0, "W": W, "H": H, "Wp": W, "Hp": H,
            "cropX": 0, "cropY": 0, "cropW": W, "cropH": H,
            "inpaintEnabled": True,
            "contextRect": [0, 0, W, H],
        }

    rad = math.radians(theta)
    cos_a, sin_a = abs(math.cos(rad)), abs(math.sin(rad))
    Wp = max(1, round(W * cos_a + H * sin_a))
    Hp = max(1, round(W * sin_a + H * cos_a))

    cx, cy, cw, ch = context_rect
    cropX = round((Wp - W) / 2) + cx
    cropY = round((Hp - H) / 2) + cy
    cropW = cw
    cropH = ch

    return {
        "theta": theta, "W": W, "H": H, "Wp": Wp, "Hp": Hp,
        "cropX": cropX, "cropY": cropY, "cropW": cropW, "cropH": cropH,
        "inpaintEnabled": True,
        "contextRect": list(context_rect),
    }


def _compute_crop_frame() -> Optional[dict]:
    """Compute the crop frame under `_state_lock`.

    Thin wrapper that acquires the lock for callers that only need
    the frame (not the canvas or selection).  `handle_resources`
    calls `_compute_crop_frame_locked` directly so it can also read
    the blobs under the same lock.
    """
    with _state_lock:
        return _compute_crop_frame_locked()


def handle_crop_frame(_payload) -> dict:
    frame = _compute_crop_frame()
    return {"success": True, "frame": frame}


# ---------------------------------------------------------------------------
#  Shared daemon routes — adapted to inpaint's pinning contract
# ---------------------------------------------------------------------------
#
# The shared `daemon_route_handlers(send=...)` factory accepts a uniform
# `send(command, timeout=...)` callable.  Inpaint's `_send_with_pin`
# dispatches on command type:
#
#   · get_document_composite_b64  with an explicit `name`  → direct send,
#                                    then _capture_document_from_response
#   · get_document_composite_b64  without `name`          → _send_with_pin
#                                                              doc_arg="name"
#   · comfy_status                                        → direct send
#   · everything else                                     → _send_with_pin
#                                                              doc_arg="document"
#
# `_pinned_send` is that dispatch, wired to the shared handlers' uniform
# signature.  It exactly mirrors the behavior inpaint has always had:
# `_fetch_active_state` never pinned `comfy_status`; `handle_krita_import`
# took the `name`-branch direct; everything else went through
# `_send_with_pin`.  See the module docstring, PINNED TARGET DOCUMENT.

_pin = krita_pin.make(krita_client, log_prefix="inpaint")

_png_dims_from_b64 = standard_routes.png_dims_from_b64  # keep local alias

def _read_canvas_state():
    with _state_lock:
        return (_canvas_b64 or None, _canvas_w, _canvas_h)

handle_version     = standard_routes.handle_version
handle_canvas_b64  = standard_routes.make_canvas_b64_handler(_read_canvas_state)
handle_status      = standard_routes.handle_status
handle_rebind_document = _pin.rebind_handler

_h = daemon_route_handlers(send=_pin.send)


ROUTES = {
    "/version":              handle_version,
    "/playground_reregister": handle_playground_reregister,
    "/sync":                 handle_sync,
    "/resources":            handle_resources,
    "/canvas_b64":           handle_canvas_b64,
    "/rotation":             handle_rotation,
    "/crop_frame":           handle_crop_frame,
    "/comfy/status":         handle_status,
    "/comfy/active_state":   _h["active_state"],
    "/krita/status":         _h["krita_status"],
    "/krita/import":         _h["import_image"],
    "/krita/import_masks":   _h["import_masks"],
    "/krita/resource_image": _h["resource_image"],
    "/rebind_document":      handle_rebind_document,
}

RAW_ROUTES = {}
