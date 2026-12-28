"""
slides_server.py — HTTP routes for the slides playground.

NOTE: Requires "slides" to be registered in `pgruntime/ports.py`'s
PLAYGROUND_PORTS.  Suggested entry (port 8796 — next free port):

    "slides": 8796,

State machinery lives in `pgruntime.tagged_state.TaggedStateStore`.
Slides-specific routes:

    POST /scan_directory  {path} -> {success, slots}
        Scan a directory for .kra files, parse text shapes, REPLACE all
        slots with the results.  Uses the Krita daemon for accurate
        pixel-based bounds when available; falls back to SVG parsing.

    POST /refresh_slots  -> {success, slots}
        Re-read every existing slot's .kra file.  Preserves tag/order.
"""

from pgruntime.daemon_registry import reregister_handler
from pgruntime.ports import port_for
from pgruntime.tagged_state import TaggedStateStore

from . import sl_kra
from . import sl_daemon


PLAYGROUND_ID   = "slides"
PLAYGROUND_NAME = "Slides"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = []


def _log(msg):
    print(f"[slides] {msg}", flush=True)


def _normalize_shapes(raw_shapes):
    out = []
    for s in (raw_shapes or []):
        if not isinstance(s, dict):
            continue
        text = s.get("text")
        if not isinstance(text, str):
            text = ""
        out.append({
            "text":       text,
            "x":          float(s.get("x", 0) or 0),
            "y":          float(s.get("y", 0) or 0),
            "w":          float(s.get("w", 1) or 1),
            "h":          float(s.get("h", 1) or 1),
            "fontSize":   float(s.get("fontSize", 12) or 12),
            "fontFamily": str(s.get("fontFamily", "sans-serif")
                              or "sans-serif"),
            "color":      str(s.get("color", "#000000") or "#000000"),
        })
    return out


def _normalize_slots(raw_slots):
    slots = []
    for s in (raw_slots or []):
        if not isinstance(s, dict):
            continue
        slots.append({
            "tag":    str(s.get("tag") or ""),
            "path":   str(s.get("path") or ""),
            "width":  max(0, int(s.get("width") or 0)),
            "height": max(0, int(s.get("height") or 0)),
            "shapes": _normalize_shapes(s.get("shapes")),
            "error":  s.get("error"),
        })
    return slots


store = TaggedStateStore(
    save_subdir     = "slides",
    normalize_slots = _normalize_slots,
    on_log          = _log,
)


def autoload_state_if_present():
    return store.autoload()


# ---------------------------------------------------------------------------
#  SVG fallback helpers — fill in dims, and take over on daemon error
# ---------------------------------------------------------------------------

def _fill_dims_via_svg(slot):
    """If a slot has no dims (daemon returned 0x0), try SVG parsing
    for dims only."""
    if slot.get("width") and slot.get("height"):
        return
    path = slot.get("path")
    if not path:
        return
    try:
        svg_parsed = sl_kra.parse_kra_text_shapes(path)
        if svg_parsed.get("width") and svg_parsed.get("height"):
            slot["width"] = int(svg_parsed["width"])
            slot["height"] = int(svg_parsed["height"])
    except Exception:
        pass


def _fallback_svg_shape_data(slot):
    """Replace a daemon-errored slot's shape data with SVG estimates.

    Used only when the daemon specifically errored on a file (e.g.,
    couldn't open it).  Dimension-only fallbacks use _fill_dims_via_svg
    instead.
    """
    path = slot.get("path")
    if not path:
        return
    try:
        svg_parsed = sl_kra.parse_kra_text_shapes(path)
    except Exception as e:
        _log(f"  fallback failed for {path}: {e}")
        return

    if svg_parsed.get("error"):
        _log(f"  fallback also errored for {path}: "
             f"{svg_parsed['error']}")
        return

    slot["width"] = int(svg_parsed.get("width", 0) or 0)
    slot["height"] = int(svg_parsed.get("height", 0) or 0)
    slot["shapes"] = svg_parsed.get("shapes", [])
    slot["error"] = None
    _log(f"  SVG fallback for {path}: "
         f"{len(slot['shapes'])} shape(s)")


# ---------------------------------------------------------------------------
#  Scan directory
# ---------------------------------------------------------------------------

def handle_scan_directory(payload):
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}

    path = payload.get("path")
    if not path or not isinstance(path, str):
        return {"success": False, "message": "path required"}

    _log(f"scan_directory: {path!r}")

    daemon_ok = sl_daemon.check_daemon_available()
    _log(f"  daemon available: {daemon_ok}")

    if daemon_ok:
        result = sl_daemon.scan_directory(path)
    else:
        result = sl_kra.scan_directory(path)

    if not result.get("success"):
        _log(f"scan_directory FAILED: {result.get('message')}")
        return result

    slots = result.get("slots", [])

    # Per-file fallback — daemon errors → SVG, missing dims → SVG dims.
    if daemon_ok:
        for slot in slots:
            if slot.get("error"):
                _fallback_svg_shape_data(slot)
            else:
                _fill_dims_via_svg(slot)

    state_resp = store.handle_state({"op": "set", "state": {"slots": slots}})
    if not state_resp.get("success"):
        return {"success": False, "message": "state update failed"}

    total_shapes = sum(len(s.get("shapes", [])) for s in slots)
    _log(f"scan_directory ok: {len(slots)} file(s), "
         f"{total_shapes} shape(s)")
    return {"success": True, "slots": slots}


# ---------------------------------------------------------------------------
#  Refresh slots
# ---------------------------------------------------------------------------

def handle_refresh_slots(payload):
    state_response = store.handle_state({})
    if not state_response.get("success"):
        return {"success": False, "message": "could not read state"}
    current = state_response.get("state", {}).get("slots", [])

    daemon_ok = sl_daemon.check_daemon_available()
    _log(f"refresh_slots: {len(current)} file(s), "
         f"daemon={daemon_ok}")

    new_slots = []
    for slot in current:
        path = slot.get("path", "")
        if not path:
            new_slots.append(slot)
            continue

        if daemon_ok:
            parsed = sl_daemon.parse_kra_via_daemon(path)
            if parsed.get("error"):
                # Fall back to SVG for this file
                fb = sl_kra.parse_kra_text_shapes(path)
                if not fb.get("error"):
                    parsed = fb
        else:
            parsed = sl_kra.parse_kra_text_shapes(path)

        new_slot = {
            "tag":    slot.get("tag", ""),
            "path":   path,
            "width":  parsed.get("width", 0),
            "height": parsed.get("height", 0),
            "shapes": parsed.get("shapes", []),
            "error":  parsed.get("error"),
        }
        _fill_dims_via_svg(new_slot)
        new_slots.append(new_slot)

    store.handle_state({"op": "set", "state": {"slots": new_slots}})

    total_shapes = sum(len(s.get("shapes", [])) for s in new_slots)
    _log(f"refresh_slots ok: {len(new_slots)} file(s), "
         f"{total_shapes} shape(s)")
    return {"success": True, "slots": new_slots}


# ---------------------------------------------------------------------------
#  Daemon registration + ROUTES
# ---------------------------------------------------------------------------

handle_playground_reregister = reregister_handler(
    PLAYGROUND_ID, PLAYGROUND_NAME, PLAYGROUND_PORT,
    layer_slots=LAYER_SLOTS,
)


ROUTES = {
    "/state":                    store.handle_state,
    "/version":                  store.handle_version,
    "/new_state":                store.handle_new_state,
    "/save_state":               store.handle_save_state,
    "/export_state":             store.handle_export_state,
    "/load_state":               store.handle_load_state,
    "/load_state_from_content":  store.handle_load_state_from_content,
    "/scan_directory":           handle_scan_directory,
    "/refresh_slots":            handle_refresh_slots,
    "/playground_reregister":    handle_playground_reregister,
}

RAW_ROUTES = {}