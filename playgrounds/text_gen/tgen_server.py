"""
tgen_server.py — server-side state + font serving for text_gen.

Nine routes:

    /state                    get (no op) / set ({op:"set", state:{...}})
    /version                  version only
    /save_state               write to <repo>/data/text_gen/state.json
    /load_state               read from default save file
    /load_state_from_content  {json: "...", filename: "..."}
    /export_state             return JSON as a downloadable string
    /new_state                reset to empty
    /fonts                    list available fonts
    /font_data                serve font file as base64

Font scanning uses `fc-list` (one subprocess call for all fonts),
falling back to a directory scan if `fc-list` is unavailable.  Only
.ttf and .otf are supported — .ttc (collections) are skipped because
the FontFace API doesn't let us pick a specific face from a collection.

Autoload runs from `tgen_playground.py` at startup.
"""

import base64
import hashlib
import json
import subprocess
import threading
import time
from pathlib import Path

from pgruntime.ports import port_for

PLAYGROUND_ID   = "text_gen"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

SAVE_FORMAT_VERSION = "1"

_EXTRA_FONT_DIRS = [
    Path.home() / ".local" / "share" / "fonts",
    Path("/usr/share/fonts"),
    Path("/usr/local/share/fonts"),
]

_lock    = threading.RLock()
_state   = None
_version = ""

_fonts_cache = None
_fonts_by_id = {}

_save_path_cache = None


def _save_path():
    global _save_path_cache
    if _save_path_cache is not None:
        return _save_path_cache
    p = Path(__file__).resolve().parent
    for _ in range(8):
        data_dir = p / "data"
        if data_dir.is_dir():
            _save_path_cache = data_dir / "text_gen" / "state.json"
            return _save_path_cache
        if p == p.parent:
            break
        p = p.parent
    _save_path_cache = (
        Path(__file__).resolve().parents[2]
        / "data" / "text_gen" / "state.json"
    )
    return _save_path_cache


def _empty_state():
    return {
        "text": "Hello, world!",
        "recentFonts": [],
        "cfg":  {},
    }


def _compute_version(state):
    canonical = json.dumps(state, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _merge(current, incoming):
    out = dict(current)
    for key in ("text", "recentFonts", "cfg"):
        if key in incoming:
            out[key] = incoming[key]
    return out


# ==========================================================================
# STATE HANDLERS
# ==========================================================================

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
    return {"success": True, "path": str(path),
            "message": f"saved to {path}"}


def _apply_loaded(data):
    global _state, _version
    if not isinstance(data, dict):
        return {"success": False, "message": "malformed save file"}
    if data.get("version") != SAVE_FORMAT_VERSION:
        return {"success": False,
                "message": f"unsupported save format version {data.get('version')!r}"}
    raw_state = data.get("state")
    if not isinstance(raw_state, dict):
        return {"success": False, "message": "missing state object"}
    new_state = _empty_state()
    new_state = _merge(new_state, raw_state)
    new_version = _compute_version(new_state)
    with _lock:
        _state = new_state
        _version = new_version
    return {"success": True, "version": new_version, "state": new_state}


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
    filename = f"text_gen_state_{timestamp}.json"
    return {
        "success": True,
        "json": json.dumps(payload_out, indent=2, sort_keys=False),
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


# ==========================================================================
# FONT SCANNING + SERVING
# ==========================================================================

def _scan_fonts():
    fonts = []
    seen_ids = set()

    def add_font(file_path, family, style):
        if not file_path:
            return
        ext = Path(file_path).suffix.lower()
        if ext not in (".ttf", ".otf"):
            return
        family = (family or "").split(",")[0].strip()
        if not family:
            return
        style = (style or "").split(",")[0].strip()
        font_id = hashlib.md5(file_path.encode("utf-8")).hexdigest()[:16]
        if font_id in seen_ids:
            return
        seen_ids.add(font_id)
        fonts.append({
            "id":     font_id,
            "family": family,
            "style":  style,
            "path":   file_path,
        })

    try:
        result = subprocess.run(
            ["fc-list", "--format=%{file}|%{family}|%{style}\n"],
            capture_output=True, text=True, timeout=10, check=False,
        )
        for line in result.stdout.splitlines():
            parts = line.split("|", 2)
            if len(parts) != 3:
                continue
            add_font(parts[0], parts[1], parts[2])
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    if not fonts:
        for font_dir in _EXTRA_FONT_DIRS:
            if not font_dir.exists():
                continue
            for ext in ("*.ttf", "*.otf"):
                for font_file in font_dir.rglob(ext):
                    path_str = str(font_file.resolve())
                    stem = font_file.stem.replace("-", " ").replace("_", " ")
                    add_font(path_str, stem, "")

    fonts.sort(key=lambda f: (f["family"].lower(), f["style"].lower()))
    return fonts


def get_fonts():
    global _fonts_cache, _fonts_by_id
    with _lock:
        if _fonts_cache is None:
            _fonts_cache = _scan_fonts()
            _fonts_by_id = {f["id"]: f for f in _fonts_cache}
        return _fonts_cache


def handle_fonts(_payload):
    fonts = get_fonts()
    return {
        "success": True,
        "fonts": [
            {"id": f["id"], "family": f["family"], "style": f["style"]}
            for f in fonts
        ],
        "count": len(fonts),
    }


def handle_font_data(payload):
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected JSON object"}
    font_id = payload.get("id")
    if not font_id:
        return {"success": False, "message": "id required"}

    get_fonts()
    with _lock:
        font = _fonts_by_id.get(font_id)
    if not font:
        return {"success": False, "message": f"font not found: {font_id}"}

    path = Path(font["path"])
    if not path.is_file():
        return {"success": False, "message": f"font file missing: {path}"}

    try:
        data = path.read_bytes()
    except OSError as e:
        return {"success": False, "message": f"read failed: {e}"}

    ext = path.suffix.lower()
    mime = {".ttf": "font/ttf", ".otf": "font/otf"}.get(ext, "application/octet-stream")

    return {
        "success":  True,
        "data":     base64.b64encode(data).decode("ascii"),
        "mimeType": mime,
        "filename": path.name,
        "size":     len(data),
    }


def autoload():
    path = _save_path()
    if not path.is_file():
        print(f"[text_gen] autoload: no save file at {path}; empty startup",
              flush=True)
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"[text_gen] autoload: cannot read {path}: {e}", flush=True)
        return False
    result = _apply_loaded(data)
    if result.get("success"):
        print(f"[text_gen] autoload: loaded from {path}", flush=True)
        return True
    print(f"[text_gen] autoload: {path} rejected: "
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
    "/fonts":                   handle_fonts,
    "/font_data":               handle_font_data,
}
RAW_ROUTES = {}