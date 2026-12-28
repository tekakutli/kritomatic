"""
glyphforge_server.py — route handlers for Glyphforge's HTTP endpoints.

Built on the same shared pgruntime modules rmbg uses.  Also carries a
server-side state store (mirroring text_gen's pattern): the client
syncs its board state (board settings, view, item overlays, format
bundles) into the server's `_state`, which can be persisted to
`<repo>/data/glyphforge/state.json`.

State is autoloaded from that path at server startup by
`glyphforge_playground.main`.

STATE IS DOCUMENT-INDEPENDENT
=============================
The state is NOT validated against the currently-open Krita
document(s).  Format bundles are the primary saved content and they
apply globally — the same bundle definitions work across every
document.  Board settings (defaultWidth, gridGap, showWordBoxes) and
view (zoom/pan) are also document-agnostic preferences.

Item overlays (positions, z-order, paragraph/character format
assignments) are keyed by item ID, which is
`<documentPath>::<layerName>::<textIndex>`.  On load, an overlay only
applies to an item whose ID matches — i.e. the same document, layer,
and text index.  Loading a state from a different document therefore
leaves format bundles and board settings intact while item overlays
simply find no matches.

EMPTY STATE USES NULLS
======================
`_empty_state()` returns `{board: None, view: None, ...}` — every
slice is null.  This is deliberate: the client's `_applyLoadedState`
skips any field whose server value is null.  So a pristine server —
one that's never been saved or received a `op: set` — returns a state
the client applies as a no-op.

Without this, a fresh boot's `bootFetchState` would apply
`_empty_state`'s default view `{zoom: 1, panX: 0, panY: 0}` on top of
the freshly-computed `fitAll()` view from `refreshFromKrita` —
clobbering the centering and the per-doc scale.  That was the
"canvas starts at top-left" bug.

PATCH KEY TRANSLATION
=====================
The client's editor fields are camelCase (`fontFamily`, `fontSize`,
`rotationDeg`, `inlineSize`) — matching the item-model field names.
The daemon's `patch_layer_text` reads snake_case.  `_translate_patch_keys`
maps the former to the latter before the patch is forwarded.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import threading
import time
from pathlib import Path

from pgruntime import daemon_client as krita_client
from pgruntime import krita_pin
from pgruntime import standard_routes
from pgruntime.daemon_registry import reregister_handler
from pgruntime.daemon_routes import daemon_route_handlers
from pgruntime.ports import port_for

from . import glyphforge_krita


PLAYGROUND_ID   = "glyphforge"
PLAYGROUND_NAME = "Glyphforge"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = []
PARAM_SLOTS = []

SAVE_FORMAT_VERSION = "1"


def _log(msg: str) -> None:
    print(f"[glyphforge] {msg}", flush=True)


# ---------------------------------------------------------------------------
#  Shared pieces: pinned sender
# ---------------------------------------------------------------------------

_pin = krita_pin.make(krita_client, log_prefix="glyphforge")
_h = daemon_route_handlers(send=_pin.send)


# ---------------------------------------------------------------------------
#  Server-side state store
# ---------------------------------------------------------------------------

_state_lock = threading.RLock()
_state = None
_version = ""
_save_path_cache = None


def _save_path() -> Path:
    global _save_path_cache
    if _save_path_cache is not None:
        return _save_path_cache
    p = Path(__file__).resolve().parent
    for _ in range(8):
        data_dir = p / "data"
        if data_dir.is_dir():
            _save_path_cache = data_dir / "glyphforge" / "state.json"
            return _save_path_cache
        if p == p.parent:
            break
        p = p.parent
    _save_path_cache = (
        Path(__file__).resolve().parents[2]
        / "data" / "glyphforge" / "state.json"
    )
    return _save_path_cache


def _empty_state() -> dict:
    """All slices null — applied by the client as a no-op.

    See the module docstring, EMPTY STATE USES NULLS.
    """
    return {
        "board":         None,
        "view":          None,
        "selectedIdx":   None,
        "items":         None,
        "formatBundles": None,
    }


def _compute_version(state: dict) -> str:
    canonical = json.dumps(state, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _merge_state(current: dict, incoming: dict) -> dict:
    out = dict(current) if current else _empty_state()
    for key in (
        "board", "view",
        "selectedIdx",
        "items", "formatBundles",
    ):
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
        with _state_lock:
            current = _state if _state is not None else _empty_state()
            new_state = _merge_state(current, incoming)
            _state = new_state
            _version = _compute_version(new_state)
        return {"success": True, "version": _version}

    with _state_lock:
        v = _version
        s = _state
    if s is None:
        return {"success": True, "version": v, "state": None}
    return {"success": True, "version": v, "state": s}


def handle_version(_payload):
    with _state_lock:
        return {"success": True, "version": _version}


def handle_save_state(_payload):
    path = _save_path()
    with _state_lock:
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
                "message": f"unsupported save format version "
                           f"{data.get('version')!r}"}
    raw_state = data.get("state")
    if not isinstance(raw_state, dict):
        return {"success": False, "message": "missing state object"}
    new_state = _merge_state(_empty_state(), raw_state)
    new_version = _compute_version(new_state)
    with _state_lock:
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
    with _state_lock:
        state_snapshot = _state if _state is not None else _empty_state()
    payload_out = {
        "version":  SAVE_FORMAT_VERSION,
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "state":    state_snapshot,
    }
    timestamp = time.strftime("%Y%m%d_%H%M%S", time.gmtime())
    filename = f"glyphforge_state_{timestamp}.json"
    return {
        "success":  True,
        "json":     json.dumps(payload_out, indent=2, sort_keys=False),
        "filename": filename,
    }


def handle_new_state(_payload):
    global _state, _version
    new_state = _empty_state()
    new_version = _compute_version(new_state)
    with _state_lock:
        _state = new_state
        _version = new_version
    return {"success": True, "version": new_version}


def autoload() -> bool:
    path = _save_path()
    if not path.is_file():
        _log(f"autoload: no save file at {path}; empty startup")
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        _log(f"autoload: cannot read {path}: {e}")
        return False
    result = _apply_loaded(data)
    if result.get("success"):
        _log(f"autoload: loaded from {path}")
        return True
    _log(f"autoload: {path} rejected: {result.get('message', '?')}")
    return False


# ---------------------------------------------------------------------------
#  Patch key translation — camelCase client → snake_case daemon
# ---------------------------------------------------------------------------

_PATCH_KEY_MAP = {
    "fontFamily":    "font_family",
    "fontSize":      "font_size",
    "rotationDeg":   "rotation_deg",
    "inlineSize":    "inline_size",
    "lineHeight":    "line_height",
    "letterSpacing": "letter_spacing",
    "fontWeight":    "font_weight",
    "fontStyle":     "font_style",
    "strokeColor":   "stroke_color",
    "strokeWidth":   "stroke_width",
    "characterRanges": "character_ranges",
}


def _translate_patch_keys(patch):
    if not isinstance(patch, dict):
        return patch
    return {_PATCH_KEY_MAP.get(k, k): v for k, v in patch.items()}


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
    result = _pin.rebind_handler(payload)
    active = glyphforge_krita.get_active_document()
    if active:
        result["active_document"] = active
        result["success"] = True
        result["message"] = f"rebound to {active}"
    return result


# ---------------------------------------------------------------------------
#  Glyphforge-specific handlers
# ---------------------------------------------------------------------------

def handle_log(payload):
    tag = payload.get("tag", "js")
    msg = payload.get("message", "")
    print(f"[glyphforge] js/{tag}: {msg}", flush=True)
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
    _log("dump_text")
    result = glyphforge_krita.dump_text_shapes()
    if not result.get("success"):
        _log(f"dump_text FAILED: {result.get('message')}")
        return result

    shapes = result.get("shapes", [])
    active = result.get("active_document") or glyphforge_krita.get_active_document()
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
    patch = _translate_patch_keys(payload.get("patch", {}))
    _log(f"patch_text: doc={doc!r} layer={layer!r} "
         f"idx={idx} keys={sorted(patch.keys())}")
    result = glyphforge_krita.patch_text_shape(doc, layer, idx, patch)
    if not result.get("success"):
        _log(f"patch_text FAILED: {result.get('message')}")
    return result


def handle_activate(payload):
    name = payload.get("name", "")
    _log(f"activate: {name!r}")
    return glyphforge_krita.activate_document(name)


def handle_pick_files(payload):
    _log("pick_files: opening native dialog")
    result = glyphforge_krita.pick_files()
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
    result = glyphforge_krita.open_file(path, add_view)
    if not result.get("success"):
        _log(f"open FAILED: {result.get('message')}")
    else:
        _log(f"open ok: name={result.get('name', '?')}")
    return result


# ---------------------------------------------------------------------------
#  Font scanning — serves `/fonts` for the format-bundle font picker
# ---------------------------------------------------------------------------
#
# Matches the contract `tbox_fonts.py` expects: `{success, fonts: string[],
# count}`, where each entry is a *family name* (unique).  tbox_fonts.js
# builds the picker rows with `style.fontFamily = '"<fam>", sans-serif'`,
# so the browser resolves the face from system-installed fonts — no
# `/font_data` needed.  Style variants collapse to a single family entry,
# which is what the dropdown wants anyway.
#
# Scanning mirrors tgen_server._scan_fonts: one `fc-list` call, with a
# directory walk as a fallback when fc-list is unavailable.  The two
# playgrounds keep independent caches so neither can wedge the other.

_EXTRA_FONT_DIRS = [
    Path.home() / ".local" / "share" / "fonts",
    Path("/usr/share/fonts"),
    Path("/usr/local/share/fonts"),
]

_fonts_cache = None


def _scan_fonts():
    fonts = []
    seen_ids = set()

    def add(file_path, family, style):
        if not file_path:
            return
        if Path(file_path).suffix.lower() not in (".ttf", ".otf"):
            return
        family = (family or "").split(",")[0].strip()
        if not family:
            return
        style = (style or "").split(",")[0].strip()
        fid = hashlib.md5(file_path.encode("utf-8")).hexdigest()[:16]
        if fid in seen_ids:
            return
        seen_ids.add(fid)
        fonts.append({
            "id": fid, "family": family, "style": style, "path": file_path,
        })

    try:
        result = subprocess.run(
            ["fc-list", "--format=%{file}|%{family}|%{style}\n"],
            capture_output=True, text=True, timeout=10, check=False,
        )
        for line in result.stdout.splitlines():
            parts = line.split("|", 2)
            if len(parts) == 3:
                add(*parts)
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
                    add(path_str, stem, "")

    fonts.sort(key=lambda f: (f["family"].lower(), f["style"].lower()))
    return fonts


def handle_fonts(_payload):
    global _fonts_cache
    if _fonts_cache is None:
        _fonts_cache = _scan_fonts()
    seen = set()
    families = []
    for f in _fonts_cache:
        fam = f["family"]
        if fam not in seen:
            seen.add(fam)
            families.append(fam)
    families.sort(key=str.lower)
    _log(f"fonts: {len(families)} families "
         f"(from {len(_fonts_cache)} faces)")
    return {
        "success": True,
        "fonts":   families,
        "count":   len(families),
    }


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

    "/fonts":                 handle_fonts,

    "/state":                   handle_state,
    "/save_state":              handle_save_state,
    "/load_state":              handle_load_state,
    "/load_state_from_content": handle_load_state_from_content,
    "/export_state":            handle_export_state,
    "/new_state":               handle_new_state,
}

RAW_ROUTES = {}