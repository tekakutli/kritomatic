"""
pattern_gen_server.py — server-side JSON state for pattern_gen.

Seven routes, matching taggedimages' shape:

    /state                    get (no op) / set ({op:"set", state:{...}})
    /version                  version only
    /save_state               write to <repo>/data/pattern_gen/state.json
    /load_state               read from default save file
    /load_state_from_content  {json: "...", filename: "..."}
    /export_state             return JSON as a downloadable string
    /new_state                reset to empty

Client-side sync merges partial state: `set` payloads may carry any
subset of {mode, cfg, images, imageNames}; missing keys preserve the
server's current value.  That lets the client avoid re-uploading
base64 image data on every config change.

Autoload runs from `pattern_gen_playground.py` at startup — if a save
file exists, it's loaded before the HTTP server starts serving.
"""

import hashlib
import json
import threading
import time
from pathlib import Path

from pgruntime.ports import port_for

PLAYGROUND_ID   = "pattern_gen"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

SAVE_FORMAT_VERSION = "1"

_lock    = threading.RLock()
_state   = None          # None until set/load/autoload
_version = ""

_save_path_cache = None


def _save_path():
    global _save_path_cache
    if _save_path_cache is not None:
        return _save_path_cache
    p = Path(__file__).resolve().parent
    for _ in range(8):
        data_dir = p / "data"
        if data_dir.is_dir():
            _save_path_cache = data_dir / "pattern_gen" / "state.json"
            return _save_path_cache
        if p == p.parent:
            break
        p = p.parent
    _save_path_cache = (
        Path(__file__).resolve().parents[2]
        / "data" / "pattern_gen" / "state.json"
    )
    return _save_path_cache


def _empty_state():
    return {
        "mode":       "single",
        "cfg":        {},
        "images":     [None, None, None],
        "imageNames": ["", "", ""],
    }


def _compute_version(state):
    canonical = json.dumps(state, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _merge(current, incoming):
    """Return a new state dict merged with the incoming partial state."""
    out = dict(current)
    for key in ("mode", "cfg", "images", "imageNames"):
        if key in incoming:
            out[key] = incoming[key]
    return out


def handle_state(payload):
    global _state, _version
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected JSON object"}

    if payload.get("op") == "set":
        incoming = payload.get("state")
        if not isinstance(incoming, dict):
            return {"success": False, "message": "state must be an object"}
        with _lock:
            current = _state if _state is not None else _empty_state()
            new_state = _merge(current, incoming)
            _state = new_state
            _version = _compute_version(new_state)
        return {"success": True, "version": _version}

    with _lock:
        v = _version
        s = _state if _state is not None else _empty_state()
    return {"success": True, "version": v, "state": s}


def handle_version(_payload):
    with _lock:
        return {"success": True, "version": _version}


def handle_save_state(_payload):
    path = _save_path()
    with _lock:
        state_snapshot = _state if _state is not None else _empty_state()
    payload_out = {
        "version":  SAVE_FORMAT_VERSION,
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "state":    state_snapshot,
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload_out, indent=2, sort_keys=False),
            encoding="utf-8",
        )
    except OSError as e:
        return {"success": False, "message": f"write failed: {e}"}
    return {
        "success":  True,
        "path":     str(path),
        "message":  f"saved to {path}",
    }


def _apply_loaded(data):
    global _state, _version
    if not isinstance(data, dict):
        return {"success": False, "message": "malformed save file"}
    if data.get("version") != SAVE_FORMAT_VERSION:
        return {
            "success": False,
            "message": (
                f"unsupported save format version "
                f"{data.get('version')!r} "
                f"(expected {SAVE_FORMAT_VERSION!r})"
            ),
        }
    raw_state = data.get("state")
    if not isinstance(raw_state, dict):
        return {"success": False, "message": "missing state object"}
    new_state = _empty_state()
    new_state = _merge(new_state, raw_state)
    new_version = _compute_version(new_state)
    with _lock:
        _state = new_state
        _version = new_version
    return {
        "success": True,
        "version": new_version,
        "state":   new_state,
    }


def handle_load_state(_payload):
    path = _save_path()
    if not path.is_file():
        return {"success": False, "message": f"no save file at {path}"}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        return {"success": False, "message": f"read failed: {e}"}
    result = _apply_loaded(data)
    if result.get("success"):
        result["path"] = str(path)
        result["message"] = f"loaded from {path}"
    return result


def handle_load_state_from_content(payload):
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected JSON object"}
    raw = payload.get("json")
    if not isinstance(raw, str) or not raw:
        return {"success": False, "message": "json content required"}
    filename = payload.get("filename") or "(uploaded)"
    try:
        data = json.loads(raw)
    except Exception as e:
        return {"success": False, "message": f"invalid JSON: {e}"}
    result = _apply_loaded(data)
    if result.get("success"):
        result["message"] = f"loaded from {filename}"
    return result


def handle_export_state(_payload):
    with _lock:
        state_snapshot = _state if _state is not None else _empty_state()
    payload_out = {
        "version":  SAVE_FORMAT_VERSION,
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "state":    state_snapshot,
    }
    timestamp = time.strftime("%Y%m%d_%H%M%S", time.gmtime())
    filename = f"pattern_gen_state_{timestamp}.json"
    return {
        "success":  True,
        "json":     json.dumps(payload_out, indent=2, sort_keys=False),
        "filename": filename,
    }


def handle_new_state(_payload):
    global _state, _version
    new_state = _empty_state()
    new_version = _compute_version(new_state)
    with _lock:
        _state = new_state
        _version = new_version
    return {"success": True, "version": new_version}


def autoload():
    """Load `data/pattern_gen/state.json` into memory if present."""
    path = _save_path()
    if not path.is_file():
        print(f"[pattern_gen] autoload: no save file at {path}; empty startup",
              flush=True)
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"[pattern_gen] autoload: cannot read {path}: {e}",
              flush=True)
        return False
    result = _apply_loaded(data)
    if result.get("success"):
        print(f"[pattern_gen] autoload: loaded from {path}", flush=True)
        return True
    print(f"[pattern_gen] autoload: {path} rejected: "
          f"{result.get('message', '?')}", flush=True)
    return False


ROUTES = {
    "/state":                   handle_state,
    "/version":                 handle_version,
    "/save_state":              handle_save_state,
    "/load_state":              handle_load_state,
    "/load_state_from_content": handle_load_state_from_content,
    "/export_state":            handle_export_state,
    "/new_state":               handle_new_state,
}
RAW_ROUTES = {}