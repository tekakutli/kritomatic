"""HTTP routes for the kra_inspector playground.

The playground scans a directory for ``.kra`` / ``.krz`` files and, for
each one, returns its document dimensions and a small base64 preview
thumbnail.  The client lays out one card per file in a grid, each
showing the preview inside a canvas.

WHAT WE READ
============

A ``.kra`` is a zip archive.  We only touch two entries:

    maindoc.xml      — document width / height
    preview.png      — small thumbnail (fallback: mergedimage.png)

The preview is downscaled with Pillow to <= THUMBNAIL_MAX_DIM on its
long side and base64-encoded, keeping the JSON payload small.

PERFORMANCE
===========

Two layers, neither changes the wire format:

  · ``_info_cache`` — ``(path, st_mtime_ns, st_size)`` → scan result.
    Repeated scans of an unchanged directory are nearly free; editing
    a file invalidates only that one entry.  FIFO-capped so a
    long-lived process can't leak.
  · ``_scan_directory`` fans out per-file reads across a small
    ``ThreadPoolExecutor`` (I/O + Pillow release the GIL).  Order is
    restored before returning, so the result is identical to the
    sequential version.

DEFENSIVE
=========

  · A broken file yields an entry with ``error`` set — the scan
    doesn't abort on a single bad file.
  · If a thumbnail is still recovered, the error is cleared: a usable
    preview is what the grid cares about.
  · ``_compute_version`` hashes the directory path + the scan result so
    the client can cheaply detect external changes if needed.

STATE
=====

The persisted state is just the scanned directory path.  On load, if
the directory still exists it is rescanned (the client gets fresh
``kra_files`` in the response).  This keeps the save file tiny and
means a stale scan can never be served after a restart.
"""

import base64
import hashlib
import io
import json
import os
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pgruntime.daemon_registry import reregister_handler
from pgruntime.ports import port_for


PLAYGROUND_ID   = "kra_inspector"
PLAYGROUND_NAME = "KRA Inspector"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = []
PARAM_SLOTS = []

THUMBNAIL_MAX_DIM = 200

# Per-file scan cache.  Keyed by (path, mtime_ns, size) so a modified
# file always misses.  Bounded by _INFO_CACHE_MAX to keep long-lived
# processes from growing without bound.  Dict insertion order gives us
# FIFO eviction for free (py3.7+).
_INFO_CACHE_MAX = 512
_info_cache: dict[tuple[str, int, int], dict] = {}

# Per-scan fan-out width.  Enough to keep a modern disk busy without
# thrashing on tiny archives.
_SCAN_WORKERS = 8


def _log(msg):
    print(f"[kra_inspector] {msg}", flush=True)


# ---------------------------------------------------------------------------
#  State
# ---------------------------------------------------------------------------

_state_lock = threading.RLock()
_state = {
    "directory": "",
    "kra_files": [],
    "version":   "",
}


def _compute_version():
    canonical = json.dumps(
        {"directory": _state["directory"], "kra_files": _state["kra_files"]},
        sort_keys=True, separators=(",", ":"), default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _empty_state():
    return {"directory": "", "kra_files": [], "version": ""}


# ---------------------------------------------------------------------------
#  Thumbnail extraction
# ---------------------------------------------------------------------------

def _make_small_thumbnail(img_bytes, max_dim=THUMBNAIL_MAX_DIM):
    """Downscale a PNG to max_dim on its long side, return PNG bytes or None."""
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(img_bytes))
        img.thumbnail((max_dim, max_dim), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        return buf.getvalue()
    except ImportError:
        return None
    except Exception:
        return None


# ---------------------------------------------------------------------------
#  .kra reading
# ---------------------------------------------------------------------------

def _read_kra_info(path):
    """Open one .kra and return its dimensions and thumbnail.

    Results are memoized by (path, mtime_ns, size).  Callers receive a
    shallow copy so a future caller mutating a field can't poison the
    cache.  (The only large field, ``thumbnail_b64``, is an immutable
    string — copies share it, no duplication.)
    """
    try:
        st = os.stat(path)
    except OSError as e:
        return {
            "path":          str(path),
            "name":          Path(path).stem,
            "width":         0,
            "height":        0,
            "thumbnail_b64": None,
            "error":         f"stat failed: {e}",
        }

    cache_key = (str(path), st.st_mtime_ns, st.st_size)
    cached = _info_cache.get(cache_key)
    if cached is not None:
        return dict(cached)

    result = {
        "path":          str(path),
        "name":          Path(path).stem,
        "width":         0,
        "height":        0,
        "thumbnail_b64": None,
        "error":         None,
    }
    try:
        with zipfile.ZipFile(path) as zf:
            namelist = zf.namelist()

            # --- Document dimensions from maindoc.xml ---
            maindoc_name = None
            for n in namelist:
                if n == "maindoc.xml":
                    maindoc_name = n
                    break
                if n.endswith("/maindoc.xml") and maindoc_name is None:
                    maindoc_name = n

            if maindoc_name is None:
                result["error"] = "no maindoc.xml in archive"
            else:
                try:
                    with zf.open(maindoc_name) as f:
                        tree = ET.parse(f)
                    for elem in tree.getroot().iter():
                        if "width" in elem.attrib and "height" in elem.attrib:
                            try:
                                result["width"] = int(elem.attrib["width"])
                                result["height"] = int(elem.attrib["height"])
                            except (ValueError, TypeError):
                                pass
                            break
                except ET.ParseError as e:
                    result["error"] = f"maindoc.xml parse error: {e}"

            # --- Thumbnail ---
            for candidate in ("preview.png", "mergedimage.png"):
                if candidate in namelist:
                    try:
                        with zf.open(candidate) as f:
                            raw = f.read()
                        small = _make_small_thumbnail(raw)
                        if small:
                            result["thumbnail_b64"] = base64.b64encode(small).decode("ascii")
                    except Exception:
                        pass
                    break

            # A recoverable thumbnail makes the error moot for the grid.
            if result["error"] and result["thumbnail_b64"]:
                result["error"] = None

    except zipfile.BadZipFile as e:
        result["error"] = f"not a valid zip: {e}"
    except OSError as e:
        result["error"] = f"read failed: {e}"
    except Exception as e:
        result["error"] = f"unexpected: {e}"

    # Cache (FIFO evict when full).
    if len(_info_cache) >= _INFO_CACHE_MAX:
        _info_cache.pop(next(iter(_info_cache)))
    _info_cache[cache_key] = result

    return dict(result)


def _safe_read_kra_info(path):
    """Thread-safe wrapper for ThreadPoolExecutor.map — never raises."""
    try:
        return _read_kra_info(path)
    except Exception as e:
        return {
            "path":          str(path),
            "name":          Path(path).stem,
            "width":         0,
            "height":        0,
            "thumbnail_b64": None,
            "error":         f"unexpected: {e}",
        }


def _scan_directory(directory):
    """Walk ``directory`` recursively, return all .kra files' scan results."""
    if not directory:
        return {"success": False, "message": "directory required"}
    directory = os.path.abspath(os.path.expanduser(directory))
    if not os.path.exists(directory):
        return {"success": False, "message": f"path not found: {directory}"}
    if not os.path.isdir(directory):
        return {"success": False, "message": f"not a directory: {directory}"}

    # Collect candidate paths first — walk is sequential, that's fine.
    kra_paths = []
    try:
        for root, dirs, files in os.walk(directory):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for fname in sorted(files):
                if fname.startswith("."):
                    continue
                if not fname.lower().endswith((".kra", ".krz")):
                    continue
                kra_paths.append(os.path.join(root, fname))
    except OSError as e:
        return {"success": False, "message": f"scan failed: {e}"}

    # Fan out the per-file reads.  Results come back in input order
    # (Executor.map preserves order), so the final sort is a no-op for
    # already-sorted input — kept anyway for determinism.
    if kra_paths:
        workers = min(_SCAN_WORKERS, len(kra_paths))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            kra_files = list(pool.map(_safe_read_kra_info, kra_paths))
    else:
        kra_files = []

    kra_files.sort(key=lambda x: (x["name"].lower(), x["path"]))
    n_errors = sum(1 for f in kra_files if f["error"])

    _log(
        f"scan_directory: {len(kra_files)} file(s)"
        + (f", {n_errors} error(s)" if n_errors else "")
    )
    return {
        "success":   True,
        "kra_files": kra_files,
        "summary": {
            "files":  len(kra_files),
            "errors": n_errors,
        },
    }


# ---------------------------------------------------------------------------
#  Persistence
# ---------------------------------------------------------------------------

def _find_data_dir():
    p = Path(__file__).resolve().parent
    for _ in range(8):
        if (p / "data").is_dir():
            return p / "data"
        if p == p.parent:
            break
        p = p.parent
    return None


def _save_path():
    data_dir = _find_data_dir()
    if data_dir is None:
        return None
    return data_dir / "kra_inspector" / "state.json"


# ---------------------------------------------------------------------------
#  Route handlers
# ---------------------------------------------------------------------------

def handle_state(payload):
    with _state_lock:
        if isinstance(payload, dict) and payload.get("op") == "set":
            incoming = payload.get("state", {})
            if isinstance(incoming, dict) and "directory" in incoming:
                new_dir = str(incoming["directory"])
                if new_dir != _state["directory"]:
                    _state["directory"] = new_dir
                    _state["kra_files"] = []  # clear stale scan on dir change
                    _state["version"] = _compute_version()
            return {"success": True, "version": _state["version"]}
        return {
            "success": True,
            "version": _state["version"],
            "state": {
                "directory": _state["directory"],
                "kra_files": _state["kra_files"],
            },
        }


def handle_version(_payload):
    with _state_lock:
        return {"success": True, "version": _state["version"]}


def handle_scan_directory(payload):
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected JSON object"}
    directory = str(payload.get("directory", "")).strip()
    result = _scan_directory(directory)
    if not result.get("success"):
        return result

    with _state_lock:
        _state["directory"] = os.path.abspath(os.path.expanduser(directory))
        _state["kra_files"] = result["kra_files"]
        _state["version"] = _compute_version()

    return {
        "success":   True,
        "kra_files": result["kra_files"],
        "summary":   result["summary"],
        "version":   _state["version"],
    }


def handle_save_state(_payload):
    save_path = _save_path()
    if save_path is None:
        return {"success": False, "message": "no data/ directory found"}
    with _state_lock:
        directory = _state["directory"]
    out = {
        "version":  "1",
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "state":    {"directory": directory},
    }
    try:
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    except OSError as e:
        return {"success": False, "message": f"write failed: {e}"}
    return {"success": True, "path": str(save_path),
            "message": f"saved to {save_path}"}


def handle_load_state(_payload):
    save_path = _save_path()
    if save_path is None:
        return {"success": False, "message": "no data/ directory found"}
    if not save_path.is_file():
        return {"success": False, "message": f"no save file at {save_path}"}
    try:
        data = json.loads(save_path.read_text(encoding="utf-8"))
    except Exception as e:
        return {"success": False, "message": f"read failed: {e}"}

    directory = str(data.get("state", {}).get("directory", ""))
    if directory and os.path.isdir(directory):
        scan = _scan_directory(directory)
        if scan.get("success"):
            with _state_lock:
                _state["directory"] = directory
                _state["kra_files"] = scan["kra_files"]
                _state["version"] = _compute_version()
            return {
                "success":   True,
                "version":   _state["version"],
                "kra_files": scan["kra_files"],
                "summary":   scan["summary"],
                "message":   f"loaded and rescanned {directory}",
            }

    with _state_lock:
        _state["directory"] = directory
        _state["version"] = _compute_version()
    return {
        "success":   True,
        "version":   _state["version"],
        "kra_files": [],
        "message":   f"loaded path {directory!r} (not found, no rescan)",
    }


def handle_new_state(_payload):
    with _state_lock:
        new = _empty_state()
        _state["directory"] = new["directory"]
        _state["kra_files"] = new["kra_files"]
        _state["version"] = _compute_version()
    return {"success": True, "version": _state["version"]}


handle_playground_reregister = reregister_handler(
    PLAYGROUND_ID, PLAYGROUND_NAME, PLAYGROUND_PORT,
    layer_slots=LAYER_SLOTS, param_slots=PARAM_SLOTS,
)


def autoload():
    save_path = _save_path()
    if save_path is None or not save_path.is_file():
        _log("autoload: no save file; empty startup")
        return False
    try:
        data = json.loads(save_path.read_text(encoding="utf-8"))
    except Exception as e:
        _log(f"autoload: read failed: {e}")
        return False
    directory = str(data.get("state", {}).get("directory", ""))
    if directory and os.path.isdir(directory):
        scan = _scan_directory(directory)
        if scan.get("success"):
            with _state_lock:
                _state["directory"] = directory
                _state["kra_files"] = scan["kra_files"]
                _state["version"] = _compute_version()
            _log(f"autoload: loaded {directory}")
            return True
    _log(f"autoload: {save_path} — directory gone or empty")
    return False


ROUTES = {
    "/state":                 handle_state,
    "/version":               handle_version,
    "/scan_directory":        handle_scan_directory,
    "/save_state":            handle_save_state,
    "/load_state":            handle_load_state,
    "/new_state":             handle_new_state,
    "/playground_reregister": handle_playground_reregister,
}

RAW_ROUTES = {}