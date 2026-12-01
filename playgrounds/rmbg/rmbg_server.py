"""HTTP routes for the rmbg playground.

Uses three new shared pgruntime modules (extracted alongside
inpaint):

    · `krita_pin`         — pinned target document state machine
    · `canvas_push`       — daemon event-bus → browser hub forwarder
    · `standard_routes`   — version / canvas_b64 / comfy_status
                            handlers, PNG dims helper

The rest of the module — state, /sync, /params, /resources,
/crop_frame — stays local: those encode rmbg-specific shapes
(alpha boundary, `rmbg_mask_*` param stealing, `boundary ∩
context` crop logic) that inpaint does not share.
"""

from __future__ import annotations

import threading
from typing import Optional

from pgruntime import daemon_client as krita_client
from pgruntime import krita_pin
from pgruntime import standard_routes
from pgruntime.canvas_push import make as make_canvas_push
from pgruntime.daemon_registry import reregister_handler
from pgruntime.daemon_routes import daemon_route_handlers
from pgruntime.ports import port_for


PLAYGROUND_ID   = "rmbg"
PLAYGROUND_NAME = "RMBG"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = [{"id": "@thecanvas"}]
PARAM_SLOTS = [
    "rmbg_mask_x",
    "rmbg_mask_y",
    "rmbg_mask_w",
    "rmbg_mask_h",
]


def _log(msg: str) -> None:
    print(f"[rmbg] {msg}", flush=True)


# ---------------------------------------------------------------------------
#  State
# ---------------------------------------------------------------------------

_state_lock = threading.Lock()

_canvas_b64:    str = ""
_canvas_w:      int = 0
_canvas_h:      int = 0
_boundary_state: dict = {"x": 0, "y": 0, "w": 0, "h": 0}
_context_state:  dict = {
    "enabled": False, "x": 0, "y": 0, "w": 0, "h": 0,
}


# ---------------------------------------------------------------------------
#  Shared pieces: pinned sender + canvas push subscriber
# ---------------------------------------------------------------------------

_pin = krita_pin.make(krita_client, log_prefix="rmbg")

_canvas_push = None


def set_browser_hub(hub) -> None:
    """Install the canvas-push subscriber for this hub.

    Called from the entry point before `_on_ready`.  Idempotent — a
    second call with the same hub is a no-op; a second call with a
    different hub replaces the subscriber.
    """
    global _canvas_push
    _canvas_push = make_canvas_push(hub, log_prefix="rmbg")


def start_canvas_subscriber() -> None:
    if _canvas_push is not None:
        _canvas_push.start()


# ---------------------------------------------------------------------------
#  Canvas b64 — small helper to share the state read with the factory
# ---------------------------------------------------------------------------

def _read_canvas_state():
    with _state_lock:
        return (_canvas_b64 or None, _canvas_w, _canvas_h)


# ---------------------------------------------------------------------------
#  Handlers assembled from shared modules
# ---------------------------------------------------------------------------

handle_version  = standard_routes.handle_version
handle_canvas_b64 = standard_routes.make_canvas_b64_handler(_read_canvas_state)
handle_status   = standard_routes.handle_status
handle_rebind_document = _pin.rebind_handler


handle_playground_reregister = reregister_handler(
    PLAYGROUND_ID, PLAYGROUND_NAME, PLAYGROUND_PORT,
    layer_slots=LAYER_SLOTS,
    param_slots=PARAM_SLOTS,
)


# ---------------------------------------------------------------------------
#  /params — rmbg-specific
# ---------------------------------------------------------------------------

def handle_params(_payload) -> dict:
    with _state_lock:
        canvas_w = _canvas_w
        canvas_h = _canvas_h
        ctx = dict(_context_state)

    use_ctx = (
        bool(ctx.get("enabled"))
        and int(ctx.get("w", 0)) > 0
        and int(ctx.get("h", 0)) > 0
    )
    if use_ctx:
        values = {
            "rmbg_mask_x": int(ctx["x"]),
            "rmbg_mask_y": int(ctx["y"]),
            "rmbg_mask_w": int(ctx["w"]),
            "rmbg_mask_h": int(ctx["h"]),
        }
    else:
        values = {
            "rmbg_mask_x": 0,
            "rmbg_mask_y": 0,
            "rmbg_mask_w": int(canvas_w),
            "rmbg_mask_h": int(canvas_h),
        }
    return {"success": True, "values": values}


# ---------------------------------------------------------------------------
#  /sync — rmbg-specific
# ---------------------------------------------------------------------------

def handle_sync(payload: dict) -> dict:
    global _canvas_b64, _canvas_w, _canvas_h
    global _boundary_state, _context_state

    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}

    canvas_b64 = payload.get("canvas_b64")

    try:
        boundary = {
            "x": int(payload.get("boundary_x", 0)),
            "y": int(payload.get("boundary_y", 0)),
            "w": int(payload.get("boundary_w", 0)),
            "h": int(payload.get("boundary_h", 0)),
        }
    except (TypeError, ValueError):
        boundary = {"x": 0, "y": 0, "w": 0, "h": 0}

    try:
        context_state = {
            "enabled": bool(payload.get("context_enabled", False)),
            "x": int(payload.get("context_x", 0)),
            "y": int(payload.get("context_y", 0)),
            "w": int(payload.get("context_w", 0)),
            "h": int(payload.get("context_h", 0)),
        }
    except (TypeError, ValueError):
        context_state = {
            "enabled": False, "x": 0, "y": 0, "w": 0, "h": 0,
        }

    with _state_lock:
        if canvas_b64:
            _canvas_b64 = canvas_b64
            _canvas_w, _canvas_h = standard_routes.png_dims_from_b64(canvas_b64)

        _boundary_state = boundary
        _context_state  = context_state

    cached = []
    if canvas_b64: cached.append("canvas")

    _log(f"sync: cached {cached} "
         f"boundary={_boundary_state} context={_context_state}")

    return {
        "success": True,
        "boundary": _boundary_state,
        "context": _context_state,
        "cached": cached,
    }


# ---------------------------------------------------------------------------
#  /resources — rmbg-specific
# ---------------------------------------------------------------------------

def handle_resources(_payload) -> dict:
    with _state_lock:
        frame = _compute_crop_frame_locked()
        canvas_b64 = _canvas_b64 or None
        canvas_w = _canvas_w
        canvas_h = _canvas_h

    canvas = None
    if canvas_b64 is not None:
        canvas = {
            "b64": canvas_b64,
            "width": canvas_w,
            "height": canvas_h,
        }

    return {
        "success": True,
        "frame": frame,
        "canvas": canvas,
    }


# ---------------------------------------------------------------------------
#  /crop_frame — rmbg-specific
# ---------------------------------------------------------------------------

def _frame_from_rect(x: int, y: int, w: int, h: int) -> dict:
    return {
        "theta": 0,
        "W": _canvas_w,
        "H": _canvas_h,
        "Wp": _canvas_w,
        "Hp": _canvas_h,
        "cropX": int(x),
        "cropY": int(y),
        "cropW": int(w),
        "cropH": int(h),
        "inpaintEnabled": True,
        "boundary": dict(_boundary_state),
        "contextRect": [
            _context_state.get("x", 0),
            _context_state.get("y", 0),
            _context_state.get("w", 0),
            _context_state.get("h", 0),
        ],
    }


def _compute_crop_frame_locked() -> Optional[dict]:
    W = _canvas_w
    H = _canvas_h
    if W <= 0 or H <= 0:
        return None

    b = dict(_boundary_state)
    if b["w"] <= 0 or b["h"] <= 0:
        b = {"x": 0, "y": 0, "w": W, "h": H}

    ctx = dict(_context_state)
    use_ctx = (
        ctx.get("enabled")
        and ctx.get("w", 0) > 0
        and ctx.get("h", 0) > 0
    )

    if not use_ctx:
        return _frame_from_rect(b["x"], b["y"], b["w"], b["h"])

    x0 = max(b["x"], ctx["x"])
    y0 = max(b["y"], ctx["y"])
    x1 = min(b["x"] + b["w"], ctx["x"] + ctx["w"])
    y1 = min(b["y"] + b["h"], ctx["y"] + ctx["h"])

    if x1 <= x0 or y1 <= y0:
        return _frame_from_rect(b["x"], b["y"], b["w"], b["h"])

    return _frame_from_rect(x0, y0, x1 - x0, y1 - y0)


def handle_crop_frame(_payload) -> dict:
    with _state_lock:
        frame = _compute_crop_frame_locked()
    return {"success": True, "frame": frame}


# ---------------------------------------------------------------------------
#  Route table
# ---------------------------------------------------------------------------

_h = daemon_route_handlers(send=_pin.send)


ROUTES = {
    "/version":               handle_version,
    "/playground_reregister": handle_playground_reregister,
    "/params":                handle_params,
    "/sync":                  handle_sync,
    "/resources":             handle_resources,
    "/canvas_b64":            handle_canvas_b64,
    "/crop_frame":            handle_crop_frame,
    "/comfy/status":          handle_status,
    "/comfy/active_state":    _h["active_state"],
    "/krita/status":          _h["krita_status"],
    "/krita/import":          _h["import_image"],
    "/krita/import_masks":    _h["import_masks"],
    "/krita/resource_image":  _h["resource_image"],
    "/rebind_document":       handle_rebind_document,
}

RAW_ROUTES = {}