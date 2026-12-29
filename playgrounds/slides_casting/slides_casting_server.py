"""
slides_casting_server.py — HTTP routes for the slides_casting playground.

Identical to slides_server.py except for the playground ID / name /
port lookup.  The slides-side scan logic is unchanged (cache-aware
.kra text-shape extraction).  The source dropzone and canvas area are
entirely client-side — no additional server routes.
"""

from pathlib import Path

from pgruntime.daemon_registry import reregister_handler
from pgruntime.ports import port_for

from . import sc_kra
from . import sc_cache
from . import sc_generate


PLAYGROUND_ID   = "slides_casting"
PLAYGROUND_NAME = "Slides Casting"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = []


def _log(msg):
    print(f"[slides_casting] {msg}", flush=True)


def _list_kra_files(dir_path, max_files=100):
    p = Path(dir_path).expanduser()
    if not p.exists():
        return None, f"directory not found: {dir_path}"
    if not p.is_dir():
        return None, f"not a directory: {dir_path}"

    try:
        p = p.resolve()
    except OSError as e:
        return None, f"resolve failed: {e}"

    files = []
    try:
        for entry in sorted(p.iterdir()):
            if entry.is_file() and entry.suffix.lower() in (".kra", ".krz"):
                files.append(str(entry))
                if len(files) >= max_files:
                    break
    except OSError as e:
        return None, f"read directory failed: {e}"

    return files, None


def _cached_slot_for(kra_path):
    cached = sc_cache.lookup(kra_path)
    if cached is None:
        return None
    return {
        "tag":    Path(kra_path).stem,
        "path":   kra_path,
        "width":  int(cached["width"]),
        "height": int(cached["height"]),
        "shapes": cached["shapes"],
        "error":  cached["error"],
    }


def _process_one_kra(kra_path):
    slot = _cached_slot_for(kra_path)
    if slot is not None:
        return (slot, "cache")
    parsed = sc_kra.parse_kra_text_shapes(kra_path)
    return ({
        "tag":    Path(kra_path).stem,
        "path":   kra_path,
        "width":  int(parsed.get("width", 0) or 0),
        "height": int(parsed.get("height", 0) or 0),
        "shapes": parsed.get("shapes", []) or [],
        "error":  parsed.get("error"),
    }, "svg")


def handle_scan_directory(payload):
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}
    path = payload.get("path")
    if not path or not isinstance(path, str):
        return {"success": False, "message": "path required"}

    cache_only = bool(payload.get("cache_only", False))
    _log(f"scan_directory: {path!r} (cache_only={cache_only})")

    kra_files, list_err = _list_kra_files(path)
    if list_err:
        if cache_only:
            _log(f"  cache_only list failed (silent): {list_err}")
            return {"success": True, "slots": []}
        _log(f"scan_directory FAILED: {list_err}")
        return {"success": False, "message": list_err}

    if cache_only:
        slots = []
        for kra_path in kra_files:
            slot = _cached_slot_for(kra_path)
            if slot is not None:
                slots.append(slot)
        _log(f"scan_directory (cache_only) ok: {len(slots)} "
             f"cached slot(s) out of {len(kra_files)} file(s)")
        return {"success": True, "slots": slots}

    _log(f"  cache: {sc_cache.describe()}")

    slots = []
    cache_hits = 0
    cache_misses = 0
    to_cache = []

    for kra_path in kra_files:
        slot, source = _process_one_kra(kra_path)
        slots.append(slot)
        if source == "cache":
            cache_hits += 1
        else:
            cache_misses += 1
            to_cache.append((kra_path, {
                "width":  slot["width"],
                "height": slot["height"],
                "shapes": slot["shapes"],
                "error":  slot["error"],
            }))

    if to_cache:
        sc_cache.store_many(to_cache)

    total_shapes = sum(len(s.get("shapes", [])) for s in slots)
    _log(f"scan_directory ok: {len(slots)} file(s), "
         f"{total_shapes} shape(s) "
         f"({cache_hits} cached, {cache_misses} fresh)")
    return {"success": True, "slots": slots}


def handle_generate_kra(payload):
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected JSON object"}

    shapes = payload.get("shapes", [])
    if not isinstance(shapes, list) or len(shapes) == 0:
        return {"success": False, "message": "shapes list required"}

    try:
        canvas_w = int(payload.get("canvas_width", 0) or 0)
        canvas_h = int(payload.get("canvas_height", 0) or 0)
    except (TypeError, ValueError):
        return {"success": False,
                "message": "canvas_width / canvas_height must be integers"}
    if canvas_w <= 0 or canvas_h <= 0:
        return {"success": False,
                "message": "canvas_width and canvas_height required"}

    output_path = str(payload.get("output_path", "")).strip()
    if not output_path:
        return {"success": False, "message": "output_path required"}

    source_kind = str(payload.get("source_kind", "") or "")
    source_b64  = str(payload.get("source_b64", "") or "")

    _log(f"generate_kra: {len(shapes)} shape(s) → {output_path!r} "
         f"(canvas {canvas_w}×{canvas_h}, source={source_kind or 'none'})")

    ok, msg = sc_generate.generate_kra(
        shapes=shapes,
        canvas_w=canvas_w,
        canvas_h=canvas_h,
        output_path=output_path,
        source_kind=source_kind,
        source_b64=source_b64,
    )
    if ok:
        _log(f"generate_kra OK: {msg}")
        return {"success": True, "message": msg,
                "output_path": str(Path(output_path).expanduser().resolve())}
    _log(f"generate_kra FAILED: {msg}")
    return {"success": False, "message": msg}


def handle_version(_payload):
    return {"success": True, "version": ""}


handle_playground_reregister = reregister_handler(
    PLAYGROUND_ID, PLAYGROUND_NAME, PLAYGROUND_PORT,
    layer_slots=LAYER_SLOTS,
)


ROUTES = {
    "/version":               handle_version,
    "/scan_directory":        handle_scan_directory,
    "/generate_kra":          handle_generate_kra,
    "/playground_reregister": handle_playground_reregister,
}

RAW_ROUTES = {}
