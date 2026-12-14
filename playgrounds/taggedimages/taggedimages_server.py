"""HTTP routes for the taggedimages playground.

Routes
======

    POST /state                 get (browser) or set (browser)
                                returns {slots, recent_missing, version}
    POST /version               version only (for the node's IS_CHANGED)
    POST /upload_image          {image_b64} -> {hash, width, height}
    POST /get_image_by_hash     {hash} -> {b64, width, height}
                                Lazy byte fetch for history thumbnails;
                                the browser calls this only when a
                                history popover is opened, so the
                                /state payload stays small.
    POST /get_image_by_tag      {tag} -> {b64, hash, width, height}
                                Records a "missing tag" when not found;
                                consumed by the ComfyUI node.
    POST /playground_reregister single-shot re-register with the daemon
"""

import base64
import hashlib
import json
import threading
import time
from io import BytesIO

from PIL import Image

from pgruntime.daemon_registry import reregister_handler
from pgruntime.ports import port_for


PLAYGROUND_ID   = "taggedimages"
PLAYGROUND_NAME = "Tagged Images"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = []  # no Krita slot — image source is the local filesystem


_state_lock = threading.RLock()
_state      = None
_version    = ""

# Image byte store.  Keyed by 16-char sha256 prefix.  In-memory only:
# restarting the playground loses every image, matching the behaviour
# of the other image-bearing playgrounds.
#
# _PREPROCESSED_MAX caps the LRU.  It has to be large enough that a
# slot's history (up to 12 entries per slot, capped client-side) does
# not evict the current image of a different slot on a busy session.
# 128 is 10 slots × 12 history + current — comfortable headroom.
_preprocessed_lock = threading.Lock()
_preprocessed      = {}
_PREPROCESSED_MAX  = 128

# Tags the ComfyUI node asked for that were not registered.  Shown
# in the UI as a warning banner; capped and expires.
_RECENT_MISSING_TTL_S = 600.0
_RECENT_MISSING_MAX   = 20
_recent_missing_lock  = threading.Lock()
_recent_missing       = {}   # tag -> unix_ts


def _log(msg):
    print(f"[taggedimages] {msg}", flush=True)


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
    """Snapshot each slot.  Current image includes dataUrl (the cell
    needs it to render); history entries include only hash + dims —
    the browser lazy-loads history thumbnails via
    `/get_image_by_hash` when a popover is opened.
    """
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
            "tag": slot.get("tag", ""),
            "image": img_out,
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
        if len(_preprocessed) >= _PREPROCESSED_MAX:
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
    "/playground_reregister":    handle_playground_reregister,
}

RAW_ROUTES = {}