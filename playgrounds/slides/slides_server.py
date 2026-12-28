"""
slides_server.py — HTTP routes for the slides playground.

NOTE: Requires "slides" to be registered in `pgruntime/ports.py`'s
PLAYGROUND_PORTS.  Suggested entry (port 8796 — next free port):

    "slides": 8796,

STATELESS
=========
The previous version used `TaggedStateStore` (state.json at
`data/slides/state.json`) to persist slots across restarts.  That
machinery is gone — the playground is now fully stateless on the
server.  The only persistence is the per-file render cache at
`data/slides/render_cache.json` (managed by `sl_cache.py`).

Client → server interaction:
    · POST /scan_directory { path, cache_only? }
        → list .kra files in `path`
        · cache_only=True: return only cached entries; skip uncached
          files silently.  For boot-time auto-restore.
        · cache_only=False: cache hit → use cache; miss → parse via
          sl_kra (Qt metrics, no Krita involvement); cache the result.
    · POST /version            — health check stub
    · POST /playground_reregister — daemon registration

NO DAEMON, NO FILES OPENED
==========================
Files are read with `zipfile`; text is measured with Qt font metrics
inside sl_kra.py.  No `open_document` calls, no leaked tabs.

CACHE
=====
`sl_cache.lookup` is keyed on the file's realpath and gated by
(mtime, size).  `sl_cache.store_many` batches one atomic write per
scan.

To force re-processing: delete `data/slides/render_cache.json`.
"""

from pathlib import Path

from pgruntime.daemon_registry import reregister_handler
from pgruntime.ports import port_for

from . import sl_kra
from . import sl_cache


PLAYGROUND_ID   = "slides"
PLAYGROUND_NAME = "Slides"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = []


def _log(msg):
    print(f"[slides] {msg}", flush=True)


# ---------------------------------------------------------------------------
#  File listing
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
#  Per-file processing
# ---------------------------------------------------------------------------

def _cached_slot_for(kra_path):
    """Return a slot dict if the file is cached, else None."""
    cached = sl_cache.lookup(kra_path)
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
    """Cache hit → slot; cache miss → parse with sl_kra, return slot.

    Returns (slot_dict, source) where source is "cache" or "svg".
    """
    slot = _cached_slot_for(kra_path)
    if slot is not None:
        return (slot, "cache")

    parsed = sl_kra.parse_kra_text_shapes(kra_path)
    return ({
        "tag":    Path(kra_path).stem,
        "path":   kra_path,
        "width":  int(parsed.get("width", 0) or 0),
        "height": int(parsed.get("height", 0) or 0),
        "shapes": parsed.get("shapes", []) or [],
        "error":  parsed.get("error"),
    }, "svg")


# ---------------------------------------------------------------------------
#  Scan directory — two modes
# ---------------------------------------------------------------------------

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
            # Boot-time restore must fail silently — no error toast.
            _log(f"  cache_only list failed (silent): {list_err}")
            return {"success": True, "slots": []}
        _log(f"scan_directory FAILED: {list_err}")
        return {"success": False, "message": list_err}

    # ---- cache_only: return only hits, skip uncached ----
    if cache_only:
        slots = []
        for kra_path in kra_files:
            slot = _cached_slot_for(kra_path)
            if slot is not None:
                slots.append(slot)
        _log(f"scan_directory (cache_only) ok: {len(slots)} "
             f"cached slot(s) out of {len(kra_files)} file(s)")
        return {"success": True, "slots": slots}

    # ---- normal: cache hit or parse ----
    _log(f"  cache: {sl_cache.describe()}")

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
        sl_cache.store_many(to_cache)

    total_shapes = sum(len(s.get("shapes", [])) for s in slots)
    _log(f"scan_directory ok: {len(slots)} file(s), "
         f"{total_shapes} shape(s) "
         f"({cache_hits} cached, {cache_misses} fresh)")
    return {"success": True, "slots": slots}


# ---------------------------------------------------------------------------
#  Health check + daemon registration
# ---------------------------------------------------------------------------

def handle_version(_payload):
    return {"success": True, "version": ""}


handle_playground_reregister = reregister_handler(
    PLAYGROUND_ID, PLAYGROUND_NAME, PLAYGROUND_PORT,
    layer_slots=LAYER_SLOTS,
)


ROUTES = {
    "/version":               handle_version,
    "/scan_directory":        handle_scan_directory,
    "/playground_reregister": handle_playground_reregister,
}

RAW_ROUTES = {}