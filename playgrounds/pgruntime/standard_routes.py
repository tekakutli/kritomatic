"""Small route handlers that are byte-identical across the two
canvas-push playgrounds (rmbg, inpaint).

    · `handle_version`           — liveness probe for the daemon
                                   registry sweep
    · `make_canvas_b64_handler`  — cached canvas blob fetcher
    · `handle_status`            — ComfyUI preflight
    · `png_dims_from_b64`        — IHDR-only PNG dimensions parse
                                   (used by /sync to populate the
                                   canvas cache's W/H without
                                   re-reading the blob)

`handle_status` imports `pg_comfy` — that's a top-level shim at the
same level as pgruntime, so the dependency is fine per the
Category 2 handoff (§11: pg_comfy stays where it is; pgruntime
importing from it is not a violation).
"""

from __future__ import annotations

import base64
import struct

from pg_comfy import ComfyError, get_client, reset_client


COMFY_HOST = "127.0.0.1"
COMFY_PORT = 8188


def handle_version(_payload) -> dict:
    """Liveness probe answered with no state worth versioning.

    The daemon's registry sweep POSTs this every 300 s to decide
    whether each registered playground is alive.  Any 2xx response
    keeps the registry entry alive.  See
    `kritomatic_daemon/handlers/playgrounds.py`'s SWEEP: WHAT "DEAD"
    MEANS.
    """
    return {"success": True, "version": ""}


def make_canvas_b64_handler(get_state):
    """Build a handler that returns the cached canvas blob.

    `get_state()` must return `(b64, width, height)` — the caller
    reads from its own `_canvas_*` module globals under whatever
    lock it uses.

    Returns `{"success": True, "b64": str|None, "width": int,
    "height": int}`.  `b64` is None when no canvas has been synced.
    """
    def _handle(_payload):
        b64, w, h = get_state()
        return {
            "success": True,
            "b64": b64 or None,
            "width": w,
            "height": h,
        }
    return _handle


def handle_status(_payload) -> dict:
    """ComfyUI preflight — reachability + tooling detection."""
    try:
        client = get_client(COMFY_HOST, COMFY_PORT)
        info = client.object_info()
    except ComfyError as e:
        reset_client()
        return {
            "success": True,
            "reachable": False,
            "message": (
                f"ComfyUI unreachable at {COMFY_HOST}:{COMFY_PORT}: {e}"
            ),
        }

    has_tooling = "ETN_LoadImageCache" in info
    return {
        "success": True,
        "reachable": True,
        "node_count": len(info),
        "has_tooling": has_tooling,
    }


def png_dims_from_b64(b64: str) -> tuple[int, int]:
    """Return (W, H) from a base64 PNG, using only the IHDR header."""
    try:
        raw = base64.b64decode(b64[:64] if len(b64) > 64 else b64)
        if len(raw) < 24 or raw[:8] != b"\x89PNG\r\n\x1a\n":
            return (0, 0)
        w, h = struct.unpack(">II", raw[16:24])
        return (int(w), int(h))
    except Exception:
        return (0, 0)