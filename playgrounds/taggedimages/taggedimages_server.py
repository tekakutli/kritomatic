"""HTTP routes for the taggedimages playground.

Routes
======

    POST /state                    get (browser) or set (browser)
                                   returns {slots, recent_missing, version}
    POST /version                  version only (for IS_CHANGED sweeps)
    POST /upload_image             {image_b64} -> {hash, width, height}
    POST /get_image_by_hash        {hash} -> {b64, width, height}
    POST /get_image_by_tag         {tag} -> {b64, hash, width, height}
                                   Consumed by TaggedImageProvider.
    POST /set_image_by_tag         {tag, image_b64} -> {created, hash, …}
                                   Consumed by TaggedImageSink.  Creates
                                   the slot if absent, overwrites the
                                   slot's image if present (previous
                                   image goes to history).
    POST /save_state               Dump slots + images to default file.
    POST /export_state             Return the same payload as JSON text
                                   for browser-side download.
    POST /load_state               Read the default file, rebuild state.
    POST /load_state_from_content  Rebuild from JSON the browser sent.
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

# Per-slot history cap.  Enforced on writes (browser sync path via
# _normalize_state, and the sink push path directly) so history cannot
# grow unbounded regardless of entry point.  Matches the browser's
# client-side HISTORY_MAX — if you raise one, raise the other.
HISTORY_MAX = 12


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
        history = history[:HISTORY_MAX]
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
#  /state, /version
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
#  Image store helper (shared by upload / set_image_by_tag)
# ---------------------------------------------------------------------------

def _store_image_bytes(raw):
    """Decode + validate + store a PNG-encoded image; return metadata
    (hash, width, height) or raise on failure.

    Caller passes the raw bytes (after base64 decode if needed).  We
    re-parse with PIL to get dimensions — the client-supplied dims,
    if any, are ignored so a buggy/malicious client cannot mislabel
    an image.  The cache cap is respected via a while loop (not if)
    so a load that pushes the cache above the cap recovers cleanly.
    """
    pil = Image.open(BytesIO(raw))
    w, h = pil.size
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
    return h_hex, w, h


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
        h_hex, w, h = _store_image_bytes(raw)
    except Exception as e:
        return {"success": False, "message": f"not an image: {e}"}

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
#  /get_image_by_tag — TaggedImageProvider's intake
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
#  /set_image_by_tag — TaggedImageSink's intake
# ---------------------------------------------------------------------------

def handle_set_image_by_tag(payload):
    """Push an image to the playground under `tag`.

    Two cases, one code path:

      · Slot with this tag exists  → its image is replaced; the
        previous image is pushed onto the slot's history (same
        dedupe-and-cap rule the browser's upload path uses).  Slot
        stays in its current position in the slots array.

      · No slot with this tag      → new slot appended at the end
        with this tag and image (empty history), same as the
        browser's "+ Add slot" + upload.  `created: true` in the
        response distinguishes the two.

    The image bytes land in `_preprocessed` so subsequent
    /get_image_by_tag pulls by this or another workflow see it,
    until eviction or a server restart.  Unlike /upload_image,
    which only stores bytes and leaves `_state` untouched (the
    browser separately PUTs state), this endpoint does both in one
    call — because the caller is a node, not a browser, and has no
    second round trip to make.

    Concurrency: `_preprocessed_lock` for the store, then
    `_state_lock` for the state mutation.  Sequential — no lock is
    held across both — so no deadlock with the other handlers, all
    of which also acquire them one at a time.  A tiny window exists
    where the bytes are in `_preprocessed` but not yet referenced by
    `_state`; harmless because reads of `_preprocessed` are always
    gated on `_state` (via the slot's image hash) except for the
    /get_image_by_hash lookup, which is only ever called on hashes
    the browser knows about (from /state).
    """
    global _state, _version

    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}

    tag = payload.get("tag")
    if not tag or not isinstance(tag, str):
        return {"success": False, "message": "tag required"}
    tag = tag.strip()
    if not tag:
        return {"success": False, "message": "tag required (non-empty)"}

    b64 = payload.get("image_b64")
    if not b64 or not isinstance(b64, str):
        return {"success": False, "message": "image_b64 required"}

    try:
        raw = base64.b64decode(b64)
    except Exception as e:
        return {"success": False, "message": f"decode failed: {e}"}

    try:
        h_hex, w, h = _store_image_bytes(raw)
    except Exception as e:
        return {"success": False, "message": f"not an image: {e}"}

    img_meta = {"hash": h_hex, "width": w, "height": h}

    with _state_lock:
        if _state is None:
            _state = _default_state()
        slots = _state["slots"]

        existing = next(
            (s for s in slots if s.get("tag") == tag),
            None,
        )

        if existing is not None:
            old_img = existing.get("image")
            if old_img and old_img.get("hash"):
                history = [
                    x for x in (existing.get("history") or [])
                    if x.get("hash") != old_img["hash"]
                ]
                history.insert(0, {
                    "hash":   old_img["hash"],
                    "width":  old_img.get("width", 0),
                    "height": old_img.get("height", 0),
                })
                existing["history"] = history[:HISTORY_MAX]
            existing["image"] = img_meta
            created = False
        else:
            slots.append({
                "tag":     tag,
                "image":   img_meta,
                "history": [],
            })
            created = True

        _version = _compute_version(_state)

    _log(f"set_image_by_tag: {'created' if created else 'updated'} "
         f"tag={tag!r} hash={h_hex} {w}x{h}")
    return {
        "success": True,
        "tag":     tag,
        "hash":    h_hex,
        "width":   w,
        "height":  h,
        "created": created,
    }


# ---------------------------------------------------------------------------
#  Save / export / load state
# ---------------------------------------------------------------------------

def _build_save_payload():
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
    "/set_image_by_tag":         handle_set_image_by_tag,
    "/save_state":               handle_save_state,
    "/export_state":             handle_export_state,
    "/load_state":               handle_load_state,
    "/load_state_from_content":  handle_load_state_from_content,
    "/playground_reregister":    handle_playground_reregister,
}

RAW_ROUTES = {}