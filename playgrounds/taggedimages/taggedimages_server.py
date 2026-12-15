"""HTTP routes for the taggedimages playground.

Routes
======

    POST /state                    get (browser) or set (browser)
                                   returns {slots, recent_missing, version}
    POST /version                  version only (for the node's IS_CHANGED)
    POST /upload_image             {image_b64} -> {hash, width, height}
    POST /get_image_by_hash        {hash} -> {b64, width, height}
    POST /get_image_by_tag         {tag} -> {b64, hash, width, height}
    POST /save_state               Dump slots + image bytes to the
                                   default JSON file at
                                   <repo>/data/taggedimages/state.json.
    POST /load_state               Read the default JSON file and
                                   rebuild _state + _preprocessed.
    POST /export_state             Return the same save-file payload
                                   as JSON *text* in the response,
                                   without writing to disk.  The
                                   browser wraps it in a Blob and
                                   triggers a download — this is the
                                   "Save to file…" path.
    POST /load_state_from_content  Same rebuild as /load_state, but
                                   the JSON comes from the browser
                                   (a picked file).  The "Load from
                                   file…" path.
    POST /playground_reregister    single-shot re-register with daemon
"""

import base64
import hashlib
import json
import threading
import time
from io import BytesIO
from pathlib import Path

from PIL import Image

from pgruntime.daemon_registry import reregister_handler
from pgruntime.ports import port_for


PLAYGROUND_ID   = "taggedimages"
PLAYGROUND_NAME = "Tagged Images"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = []


_state_lock = threading.RLock()
_state      = None
_version    = ""

_preprocessed_lock = threading.Lock()
_preprocessed      = {}
_PREPROCESSED_MAX  = 128

_RECENT_MISSING_TTL_S = 600.0
_RECENT_MISSING_MAX   = 20
_recent_missing_lock  = threading.Lock()
_recent_missing       = {}

_save_lock = threading.Lock()

SAVE_FORMAT_VERSION = "1"


def _log(msg):
    print(f"[taggedimages] {msg}", flush=True)


# ---------------------------------------------------------------------------
#  Save-file path discovery
# ---------------------------------------------------------------------------

def _find_save_path():
    p = Path(__file__).resolve().parent
    for _ in range(8):
        data_dir = p / "data"
        if data_dir.is_dir():
            return data_dir / "taggedimages" / "state.json"
        if p == p.parent:
            break
        p = p.parent
    return (
        Path(__file__).resolve().parents[2]
        / "data" / "taggedimages" / "state.json"
    )


# ---------------------------------------------------------------------------
#  State normalisation
# ---------------------------------------------------------------------------

def _default_state():
    return {"slots": []}


def _normalize_image_meta(raw):
    if not isinstance(raw, dict):
        return None
    h = raw.get("hash")
    if not isinstance(h, str) or not h:
        return None
    return {
        "hash":   h,
        "width":  max(0, int(raw.get("width")  or 0)),
        "height": max(0, int(raw.get("height") or 0)),
    }


def _normalize_state(raw):
    slots = []
    for s in (raw.get("slots") or []):
        if not isinstance(s, dict):
            continue
        tag = s.get("tag")
        if not isinstance(tag, str):
            tag = ""
        img_norm = _normalize_image_meta(s.get("image"))
        history = []
        for hist_raw in (s.get("history") or []):
            entry = _normalize_image_meta(hist_raw)
            if entry is not None:
                history.append(entry)
        slots.append({"tag": tag, "image": img_norm, "history": history})
    return {"slots": slots}


def _compute_version(state):
    canonical = json.dumps(state, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
#  Missing-tag tracking
# ---------------------------------------------------------------------------

def _record_missing(tag):
    now = time.time()
    cutoff = now - _RECENT_MISSING_TTL_S
    with _recent_missing_lock:
        _recent_missing[tag] = now
        for k in [k for k, v in _recent_missing.items() if v < cutoff]:
            del _recent_missing[k]
        if len(_recent_missing) > _RECENT_MISSING_MAX:
            ordered = sorted(_recent_missing.items(), key=lambda kv: kv[1])
            for k, _ in ordered[:len(_recent_missing) - _RECENT_MISSING_MAX]:
                del _recent_missing[k]


def _recent_missing_list():
    cutoff = time.time() - _RECENT_MISSING_TTL_S
    with _recent_missing_lock:
        items = [
            {"tag": k, "at": v}
            for k, v in _recent_missing.items()
            if v >= cutoff
        ]
    items.sort(key=lambda m: m["at"], reverse=True)
    return items


# ---------------------------------------------------------------------------
#  Image resolution helpers
# ---------------------------------------------------------------------------

def _lookup_preprocessed(hash_hex):
    with _preprocessed_lock:
        return _preprocessed.get(hash_hex)


def _slots_for_state_response():
    with _state_lock:
        snap = dict(_state) if _state else _default_state()

    out = []
    for slot in (snap.get("slots") or []):
        img_out = None
        if slot.get("image"):
            h = slot["image"]["hash"]
            entry = _lookup_preprocessed(h)
            img_out = {"hash": h}
            if entry is not None:
                img_out["width"]   = entry["width"]
                img_out["height"]  = entry["height"]
                b64 = base64.b64encode(entry["png_bytes"]).decode("ascii")
                img_out["dataUrl"] = "data:image/png;base64," + b64
            else:
                img_out["width"]   = slot["image"].get("width", 0)
                img_out["height"]  = slot["image"].get("height", 0)
                img_out["dataUrl"] = None
        hist_out = [
            {
                "hash":   h["hash"],
                "width":  h.get("width", 0),
                "height": h.get("height", 0),
            }
            for h in (slot.get("history") or [])
        ]
        out.append({
            "tag":     slot.get("tag", ""),
            "image":   img_out,
            "history": hist_out,
        })
    return out


# ---------------------------------------------------------------------------
#  /state
# ---------------------------------------------------------------------------

def handle_state(payload):
    global _state, _version
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}

    if payload.get("op") == "set":
        raw = payload.get("state") or {}
        normalized = _normalize_state(raw)
        new_version = _compute_version(normalized)
        with _state_lock:
            _state = normalized
            _version = new_version
        _log(f"state set: {len(normalized['slots'])} slot(s) "
             f"v{new_version[:8]}")
        return {"success": True, "version": new_version}

    with _state_lock:
        version_snapshot = _version

    return {
        "success":        True,
        "version":        version_snapshot,
        "slots":          _slots_for_state_response(),
        "recent_missing": _recent_missing_list(),
    }


def handle_version(_payload):
    with _state_lock:
        return {"success": True, "version": _version}


# ---------------------------------------------------------------------------
#  /upload_image
# ---------------------------------------------------------------------------

def handle_upload_image(payload):
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}
    b64 = payload.get("image_b64")
    if not b64 or not isinstance(b64, str):
        return {"success": False, "message": "image_b64 required"}
    try:
        raw = base64.b64decode(b64)
    except Exception as e:
        return {"success": False, "message": f"decode failed: {e}"}

    try:
        pil = Image.open(BytesIO(raw))
        w, h = pil.size
    except Exception as e:
        return {"success": False, "message": f"not an image: {e}"}

    h_hex = hashlib.sha256(raw).hexdigest()[:16]
    with _preprocessed_lock:
        while len(_preprocessed) >= _PREPROCESSED_MAX:
            oldest = next(iter(_preprocessed))
            _preprocessed.pop(oldest, None)
        _preprocessed[h_hex] = {
            "png_bytes": raw,
            "width":     w,
            "height":    h,
        }
    _log(f"upload_image: {h_hex} {w}x{h}")
    return {
        "success": True,
        "hash":    h_hex,
        "width":   w,
        "height":  h,
    }


# ---------------------------------------------------------------------------
#  /get_image_by_hash — lazy history thumbnail fetch
# ---------------------------------------------------------------------------

def handle_get_image_by_hash(payload):
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}
    h = payload.get("hash")
    if not h or not isinstance(h, str):
        return {"success": False, "message": "hash required"}

    entry = _lookup_preprocessed(h)
    if entry is None:
        return {
            "success": False,
            "message": f"image {h!r} is no longer cached",
        }

    b64 = base64.b64encode(entry["png_bytes"]).decode("ascii")
    return {
        "success": True,
        "hash":    h,
        "b64":     b64,
        "width":   entry["width"],
        "height":  entry["height"],
    }


# ---------------------------------------------------------------------------
#  /get_image_by_tag — the ComfyUI node's intake
# ---------------------------------------------------------------------------

def handle_get_image_by_tag(payload):
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}
    tag = payload.get("tag")
    if not tag or not isinstance(tag, str):
        return {"success": False, "message": "tag required"}

    with _state_lock:
        snap = dict(_state) if _state else _default_state()

    slot = next(
        (s for s in (snap.get("slots") or []) if s.get("tag") == tag),
        None,
    )

    if slot is None:
        _record_missing(tag)
        _log(f"WARNING: node requested tag {tag!r} — not registered")
        return {
            "success": False,
            "message": f"tag {tag!r} is not registered in the playground",
        }

    img_meta = slot.get("image")
    if not img_meta or not img_meta.get("hash"):
        _record_missing(tag)
        _log(f"WARNING: node requested tag {tag!r} — slot has no image")
        return {
            "success": False,
            "message": f"tag {tag!r} exists but has no image loaded",
        }

    h = img_meta["hash"]
    entry = _lookup_preprocessed(h)
    if entry is None:
        _record_missing(tag)
        _log(f"WARNING: tag {tag!r} image {h!r} not in store "
             f"(server restarted? re-upload)")
        return {
            "success": False,
            "message": (
                f"image for tag {tag!r} is not cached "
                f"(server may have restarted; re-upload in the "
                f"playground)"
            ),
        }

    b64 = base64.b64encode(entry["png_bytes"]).decode("ascii")
    _log(f"served tag={tag!r} hash={h} "
         f"{entry['width']}x{entry['height']}")
    return {
        "success": True,
        "tag":     tag,
        "hash":    h,
        "b64":     b64,
        "width":   entry["width"],
        "height":  entry["height"],
    }


# ---------------------------------------------------------------------------
#  Save / export / load state
# ---------------------------------------------------------------------------

def _build_save_payload():
    """Build the save-file dict from current state + image cache.

    Returns (payload_dict, missing_count).  `missing_count` is the
    number of image hashes referenced by slots (current or history)
    whose bytes are no longer in `_preprocessed` — evicted by the
    cache cap, or lost to a server restart.  Those hashes still go
    into the payload (so the slot references stay intact), but their
    bytes don't, and the count lets the caller report the loss to
    the user.

    Callers should hold `_save_lock` for a consistent snapshot across
    concurrent save/export calls.
    """
    with _state_lock:
        snap = dict(_state) if _state else _default_state()

    referenced = set()
    for slot in (snap.get("slots") or []):
        img = slot.get("image")
        if img and img.get("hash"):
            referenced.add(img["hash"])
        for h in (slot.get("history") or []):
            if h and h.get("hash"):
                referenced.add(h["hash"])

    images_out = {}
    missing = 0
    with _preprocessed_lock:
        for h in referenced:
            entry = _preprocessed.get(h)
            if entry is None:
                missing += 1
                continue
            images_out[h] = {
                "width":  entry["width"],
                "height": entry["height"],
                "b64":    base64.b64encode(
                    entry["png_bytes"]
                ).decode("ascii"),
            }

    slots_out = []
    for slot in (snap.get("slots") or []):
        s = {"tag": slot.get("tag", "")}
        img = slot.get("image")
        if img and img.get("hash"):
            s["image"] = {
                "hash":   img["hash"],
                "width":  img.get("width", 0),
                "height": img.get("height", 0),
            }
        else:
            s["image"] = None
        s["history"] = [
            {
                "hash":   h["hash"],
                "width":  h.get("width", 0),
                "height": h.get("height", 0),
            }
            for h in (slot.get("history") or [])
            if h and h.get("hash")
        ]
        slots_out.append(s)

    payload = {
        "version":  SAVE_FORMAT_VERSION,
        "saved_at": time.strftime(
            "%Y-%m-%dT%H:%M:%SZ", time.gmtime(),
        ),
        "slots":    slots_out,
        "images":   images_out,
    }
    return payload, missing


def handle_save_state(_payload):
    """Write the save-file payload to the default disk path."""
    path = _find_save_path()

    with _save_lock:
        payload, missing = _build_save_payload()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(payload, indent=2, sort_keys=False),
                encoding="utf-8",
            )
        except OSError as e:
            return {"success": False, "message": f"write failed: {e}"}

    slots_out  = payload["slots"]
    images_out = payload["images"]
    msg = f"saved {len(slots_out)} slot(s), {len(images_out)} image(s)"
    if missing:
        msg += f" ({missing} image(s) were already lost in cache)"
    _log(f"save_state: {msg} → {path}")
    return {
        "success":       True,
        "path":          str(path),
        "slot_count":    len(slots_out),
        "image_count":   len(images_out),
        "missing_count": missing,
        "message":       msg,
    }


def handle_export_state(_payload):
    """Return the save-file JSON as a string for browser download.

    Same payload that /save_state writes to disk, but returned in
    the HTTP response instead of being written.  The browser wraps
    it in a Blob and triggers a download.  Nothing is written to
    disk on the server; the user's chosen save location (via the
    browser's download dialog) is entirely theirs.

    The suggested filename uses a timestamp so consecutive exports
    don't overwrite each other in the browser's download directory.
    """
    with _save_lock:
        payload, missing = _build_save_payload()

    timestamp = time.strftime("%Y%m%d_%H%M%S", time.gmtime())
    filename  = f"taggedimages_state_{timestamp}.json"
    json_str  = json.dumps(payload, indent=2, sort_keys=False)

    _log(f"export_state: {len(payload['slots'])} slot(s), "
         f"{len(payload['images'])} image(s) → {filename}")
    return {
        "success":       True,
        "json":          json_str,
        "filename":      filename,
        "slot_count":    len(payload["slots"]),
        "image_count":   len(payload["images"]),
        "missing_count": missing,
    }


def _apply_state_data(data):
    """Apply a parsed save-file dict to `_state` + `_preprocessed`.

    Shared by both load paths:

      · /load_state              — reads the default save file, then
                                   calls this
      · /load_state_from_content — the browser picked a file, sent
                                   the JSON content, calls this

    Callers hold `_save_lock`.  Returns a response dict without the
    file-specific `path`/`message` fields; each caller adds those.
    """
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

    raw_slots  = data.get("slots")  or []
    raw_images = data.get("images") or {}

    restored_images = 0
    with _preprocessed_lock:
        _preprocessed.clear()
        for h, entry in raw_images.items():
            if not isinstance(entry, dict):
                continue
            b64 = entry.get("b64")
            if not b64 or not isinstance(b64, str):
                continue
            try:
                png_bytes = base64.b64decode(b64)
            except Exception:
                continue
            _preprocessed[h] = {
                "png_bytes": png_bytes,
                "width":     max(0, int(entry.get("width")  or 0)),
                "height":    max(0, int(entry.get("height") or 0)),
            }
            restored_images += 1

    new_state   = _normalize_state({"slots": raw_slots})
    new_version = _compute_version(new_state)

    with _state_lock:
        _state   = new_state
        _version = new_version

    slots_response = _slots_for_state_response()

    _log(f"load_state: {len(new_state['slots'])} slot(s), "
         f"{restored_images} image(s) restored, v{new_version[:8]}")
    return {
        "success":     True,
        "slot_count":  len(new_state["slots"]),
        "image_count": restored_images,
        "version":     new_version,
        "slots":       slots_response,
    }


def handle_load_state(_payload):
    """Load the default save file."""
    path = _find_save_path()

    with _save_lock:
        if not path.is_file():
            return {
                "success": False,
                "message": f"no save file at {path}",
            }

        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            return {"success": False, "message": f"read failed: {e}"}

        result = _apply_state_data(data)

    if result.get("success"):
        result["path"] = str(path)
        result["message"] = (
            f"loaded {result['slot_count']} slot(s), "
            f"{result['image_count']} image(s)"
        )
    return result


def handle_load_state_from_content(payload):
    """Load state from JSON content picked by the browser."""
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}
    raw = payload.get("json")
    if not isinstance(raw, str) or not raw:
        return {"success": False, "message": "json content required"}

    filename = payload.get("filename") or "(uploaded)"
    try:
        data = json.loads(raw)
    except Exception as e:
        return {"success": False, "message": f"invalid JSON: {e}"}

    with _save_lock:
        result = _apply_state_data(data)

    if result.get("success"):
        result["message"] = (
            f"loaded {result['slot_count']} slot(s), "
            f"{result['image_count']} image(s) from {filename}"
        )
    return result


# ---------------------------------------------------------------------------
#  Daemon registration
# ---------------------------------------------------------------------------

handle_playground_reregister = reregister_handler(
    PLAYGROUND_ID, PLAYGROUND_NAME, PLAYGROUND_PORT,
    layer_slots=LAYER_SLOTS,
)


ROUTES = {
    "/state":                    handle_state,
    "/version":                  handle_version,
    "/upload_image":             handle_upload_image,
    "/get_image_by_hash":        handle_get_image_by_hash,
    "/get_image_by_tag":         handle_get_image_by_tag,
    "/save_state":               handle_save_state,
    "/export_state":             handle_export_state,
    "/load_state":               handle_load_state,
    "/load_state_from_content":  handle_load_state_from_content,
    "/playground_reregister":    handle_playground_reregister,
}

RAW_ROUTES = {}