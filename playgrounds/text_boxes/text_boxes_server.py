"""
text_boxes_server.py — route handlers for text_boxes's HTTP endpoints.

Built on the same shared pgruntime modules rmbg uses:

    · `krita_pin`         — pinned target document state machine
    · `standard_routes`   — version / comfy_status handlers
    · `daemon_routes`     — daemon_route_handlers
    · `daemon_registry`   — reregister_handler
    · `ports`             — port_for

DOCUMENT DISPLAY
================
The server no longer decides which document the canvas shows.  It
returns *every* text shape across all open documents (plus a
best-effort `active_document` field), and the client picks one to
display.  Client-side state lives in `board.displayedDocumentPath`
and `board.availableDocuments`.

REBIND DOC
==========
`/rebind_document` calls `krita_pin`'s rebind handler, then tries
independently to detect the active document via
`text_boxes_krita.get_active_document()`.  If either path finds the
active doc, it is returned in the response as `active_document` and
the client sets `board.displayedDocumentPath` to it.

This makes rebind work even when krita_pin's internal pin state stays
empty (`rebind: was '', now ''` in the terminal) — the fallback query
is what actually finds the active document.
"""

from __future__ import annotations

import os
import socket

from pgruntime import daemon_client as krita_client
from pgruntime import krita_pin
from pgruntime import standard_routes
from pgruntime.daemon_registry import reregister_handler
from pgruntime.daemon_routes import daemon_route_handlers
from pgruntime.ports import port_for

from . import text_boxes_krita


PLAYGROUND_ID   = "text_boxes"
PLAYGROUND_NAME = "Text boxes"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = []
PARAM_SLOTS = []


def _log(msg: str) -> None:
    print(f"[text_boxes] {msg}", flush=True)


# ---------------------------------------------------------------------------
#  Shared pieces: pinned sender
# ---------------------------------------------------------------------------

_pin = krita_pin.make(krita_client, log_prefix="text_boxes")
_h = daemon_route_handlers(send=_pin.send)


# ---------------------------------------------------------------------------
#  Handlers assembled from shared modules
# ---------------------------------------------------------------------------

handle_version = standard_routes.handle_version
handle_status  = standard_routes.handle_status

handle_playground_reregister = reregister_handler(
    PLAYGROUND_ID, PLAYGROUND_NAME, PLAYGROUND_PORT,
    layer_slots=LAYER_SLOTS,
    param_slots=PARAM_SLOTS,
)


def handle_rebind_document(payload):
    """Re-pin to whatever is active in Krita.

    Tries `krita_pin`'s rebind handler first, then falls back to
    `text_boxes_krita.get_active_document()` which tries multiple
    daemon commands.  If either finds the active doc, it is returned
    in the response so the client can update its displayed document.
    """
    result = _pin.rebind_handler(payload)
    active = text_boxes_krita.get_active_document()
    if active:
        result["active_document"] = active
        result["success"] = True
        result["message"] = f"rebound to {active}"
    return result


# ---------------------------------------------------------------------------
#  text_boxes-specific handlers
# ---------------------------------------------------------------------------

def handle_log(payload):
    tag = payload.get("tag", "js")
    msg = payload.get("message", "")
    print(f"[text_boxes] js/{tag}: {msg}", flush=True)
    return {"success": True}


def handle_debug(payload):
    info = {
        "success": True,
        "cwd":     os.getcwd(),
        "routes":  sorted(ROUTES.keys()),
    }
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(1.0)
        s.connect(("127.0.0.1", 12346))
        s.close()
        info["daemon_reachable"] = True
    except OSError as e:
        info["daemon_reachable"] = False
        info["daemon_error"]     = str(e)
    return info


def handle_dump_text(payload):
    """Pull *every* text shape across every open Krita document.

    The client filters to one document.  `active_document` is a
    best-effort query — may be None.
    """
    _log("dump_text")
    result = text_boxes_krita.dump_text_shapes()
    if not result.get("success"):
        _log(f"dump_text FAILED: {result.get('message')}")
        return result

    shapes = result.get("shapes", [])
    active = result.get("active_document") or text_boxes_krita.get_active_document()
    n_docs = len(set(s.get("document_path") for s in shapes if s.get("document_path")))
    _log(f"dump_text ok: {len(shapes)} shape(s) across {n_docs} doc(s)"
         + (f", active={active!r}" if active else ""))
    return {
        "success":         True,
        "shapes":          shapes,
        "active_document": active,
    }


def handle_patch_text(payload):
    doc   = payload.get("document_path", "")
    layer = payload.get("layer_name", "")
    idx   = int(payload.get("text_index", 0))
    patch = payload.get("patch", {})
    _log(f"patch_text: doc={doc!r} layer={layer!r} "
         f"idx={idx} keys={sorted(patch.keys())}")
    result = text_boxes_krita.patch_text_shape(doc, layer, idx, patch)
    if not result.get("success"):
        _log(f"patch_text FAILED: {result.get('message')}")
    return result


def handle_activate(payload):
    name = payload.get("name", "")
    _log(f"activate: {name!r}")
    return text_boxes_krita.activate_document(name)


def handle_pick_files(payload):
    _log("pick_files: opening native dialog")
    result = text_boxes_krita.pick_files()
    if not result.get("success"):
        _log(f"pick_files FAILED: {result.get('message')}")
    else:
        _log(f"pick_files ok: {len(result.get('paths', []))} path(s)")
    return result


def handle_open(payload):
    path     = payload.get("path", "")
    add_view = bool(payload.get("add_view", True))
    if not path:
        return {"success": False, "message": "no path"}
    _log(f"open: {path!r} add_view={add_view}")
    result = text_boxes_krita.open_file(path, add_view)
    if not result.get("success"):
        _log(f"open FAILED: {result.get('message')}")
    else:
        _log(f"open ok: name={result.get('name', '?')}")
    return result


# ---------------------------------------------------------------------------
#  Route table
# ---------------------------------------------------------------------------

ROUTES = {
    "/version":               handle_version,
    "/playground_reregister": handle_playground_reregister,
    "/rebind_document":       handle_rebind_document,
    "/log":                   handle_log,
    "/debug":                 handle_debug,
    "/krita/dump_text":       handle_dump_text,
    "/krita/patch_text":      handle_patch_text,
    "/krita/activate":        handle_activate,
    "/krita/pick_files":      handle_pick_files,
    "/krita/open":            handle_open,
    "/krita/status":          _h["krita_status"],
    "/comfy/status":          handle_status,
}

RAW_ROUTES = {}