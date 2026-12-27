"""
wm_server.py — server-side state + /generate_kra route.

State routes mirror pattern_gen_server.py (7 routes).

/generate_kra
=============
Two source kinds:

    "kra"   — decode source_kra_b64 to a temp .kra, build a batch that
              embeds it (per cfg.sourceEmbedMode), adds the watermark,
              saves.

    "image" — no source to embed.  Build a batch that creates an empty
              canvas at (source_width, source_height), adds the
              watermark, saves.  The result is an empty .kra at the
              source's dims with just the watermark placed.

NO watermark_kra IMPORT
=======================
The KRA manipulation logic (dimensions reader, Pillow processing,
command builders, batch runner) lives in wm_kra_native — a
self-contained module in this playground.  There is no import of the
old watermark_kra.py script; the playground is fully self-contained.

MANUAL POSITIONING
==================
The client sends cfg.cx / cfg.cy (center of the watermark in canvas
coords, or null for auto-center).  Flow:

    1. wm_kra_native.prepare_watermark(src, out_png, cw, ch, cfg)
       — applies flip / rotate / opacity / resize; returns (wm_w, wm_h).
       Size reference is taken from the PRE-rotation image dims, so a
       90° rotation doesn't change the effective scale.
    2. wm_kra_native.compute_position(cw, ch, wm_w, wm_h, cfg)
       — returns top-left (x, y) from cfg.cx/cy (or canvas center).
    3. wm_kra_native.build_kra_commands(...) or build_empty_commands(...)
       — builds the batch.
    4. wm_kra_native.run_batch(bundle)
       — sends via BatchExecutor.
"""

import base64
import hashlib
import json
import shutil
import tempfile
import threading
import time
from pathlib import Path

from pgruntime.ports import port_for

from . import wm_kra_native

PLAYGROUND_ID   = "watermark"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

SAVE_FORMAT_VERSION = "1"

_lock    = threading.RLock()
_state   = None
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
            _save_path_cache = data_dir / "watermark" / "state.json"
            return _save_path_cache
        if p == p.parent:
            break
        p = p.parent
    _save_path_cache = (
        Path(__file__).resolve().parents[2]
        / "data" / "watermark" / "state.json"
    )
    return _save_path_cache


def _empty_state():
    return {
        "source":    {"kind": "", "name": "", "dataUrl": "", "width": 0, "height": 0},
        "watermark": {"name": "", "dataUrl": ""},
        "cfg":       {},
    }


def _compute_version(state):
    canonical = json.dumps(state, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def _merge(current, incoming):
    out = dict(current)
    for key in ("source", "watermark", "cfg"):
        if key in incoming:
            out[key] = incoming[key]
    return out


# ---------------------------------------------------------------------------
#  State handlers
# ---------------------------------------------------------------------------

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
        path.write_text(json.dumps(payload_out, indent=2, sort_keys=False),
                        encoding="utf-8")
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
    filename = f"watermark_state_{timestamp}.json"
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


# ---------------------------------------------------------------------------
#  /generate_kra
# ---------------------------------------------------------------------------

def handle_generate_kra(payload):
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected JSON object"}

    src_kind = payload.get("source_kind", "")
    src_b64  = payload.get("source_kra_b64", "")
    src_w    = int(payload.get("source_width", 0) or 0)
    src_h    = int(payload.get("source_height", 0) or 0)
    wm_b64   = payload.get("watermark_b64", "")
    cfg      = payload.get("cfg", {})
    output_path = payload.get("output_path", "")

    if not wm_b64:
        return {"success": False, "message": "no watermark_b64"}
    if not isinstance(cfg, dict):
        return {"success": False, "message": "cfg must be an object"}
    if not output_path:
        return {"success": False, "message": "no output_path"}

    if src_kind == "kra":
        if not src_b64:
            return {"success": False,
                    "message": "source_kra_b64 required for .kra source"}
    elif src_kind == "image":
        if src_w <= 0 or src_h <= 0:
            return {"success": False,
                    "message": "source_width / source_height required for "
                               "image source"}
    else:
        return {"success": False, "message": "no source loaded"}

    tmpdir = Path(tempfile.mkdtemp(prefix="watermark_"))
    try:
        src_path = tmpdir / "source.kra"
        wm_path  = tmpdir / "watermark.png"

        try:
            if src_kind == "kra":
                src_path.write_bytes(base64.b64decode(src_b64))
            wm_path.write_bytes(base64.b64decode(wm_b64))
        except Exception as e:
            return {"success": False, "message": f"decode failed: {e}"}

        # For .kra sources, read dims directly from the archive so a stale
        # payload can't force a mismatch.
        if src_kind == "kra":
            try:
                kra_w, kra_h = wm_kra_native.get_kra_dimensions(src_path)
            except Exception as e:
                return {"success": False,
                        "message": f"dimensions read failed: {e}"}
            src_w, src_h = kra_w, kra_h

        # Prepare the watermark PNG and get its final dims.
        wm_png = tmpdir / "wm_prepared.png"
        try:
            wm_w, wm_h = wm_kra_native.prepare_watermark(
                wm_path, wm_png, src_w, src_h, cfg,
            )
        except Exception as e:
            return {"success": False,
                    "message": f"watermark preparation failed: {e}"}

        # Compute manual placement from cfg.cx/cy.
        wm_x, wm_y = wm_kra_native.compute_position(
            src_w, src_h, wm_w, wm_h, cfg,
        )

        out_path = Path(output_path).expanduser().resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)

        # Assemble commands.
        if src_kind == "kra":
            commands = wm_kra_native.build_kra_commands(
                src_w, src_h, src_path, wm_png,
                wm_x, wm_y, wm_w, wm_h, out_path, cfg,
            )
        else:
            commands = wm_kra_native.build_empty_commands(
                src_w, src_h, wm_png,
                wm_x, wm_y, wm_w, wm_h, out_path,
            )

        bundle = {"id": "watermark", "commands": commands}

        # Execute.
        try:
            wm_kra_native.run_batch(bundle, label="watermark (single batch)")
        except RuntimeError as e:
            return {"success": False, "message": str(e)}
        except Exception as e:
            return {"success": False, "message": f"batch failed: {e}"}

        return {
            "success":     True,
            "message":     f"saved to {out_path}",
            "output_path": str(out_path),
            "source_kind": src_kind,
            "canvas":      {"w": src_w, "h": src_h},
            "watermark":   {"x": wm_x, "y": wm_y,
                            "w": wm_w, "h": wm_h},
        }
    finally:
        try:
            shutil.rmtree(tmpdir)
        except Exception:
            pass


def autoload():
    path = _save_path()
    if not path.is_file():
        print(f"[watermark] autoload: no save file at {path}; empty startup",
              flush=True)
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"[watermark] autoload: cannot read {path}: {e}", flush=True)
        return False
    result = _apply_loaded(data)
    if result.get("success"):
        print(f"[watermark] autoload: loaded from {path}", flush=True)
        return True
    print(f"[watermark] autoload: {path} rejected: "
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
    "/generate_kra":            handle_generate_kra,
}
RAW_ROUTES = {}