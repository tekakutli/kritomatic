"""HTTP routes for the taggedimages playground.

State machinery (state get/set, version, save/load, autoload,
missing-tag tracker) lives in `pgruntime.tagged_state.TaggedStateStore`.
Image-specific endpoints and the `_preprocessed` byte cache remain
here.

Routes
======

    POST /state                    get / set  — store.handle_state
    POST /version                  version only — store.handle_version
    POST /upload_image             {image_b64} -> {hash, width, height}
    POST /get_image_by_hash        {hash} -> {b64, width, height}
    POST /get_image_by_tag         {tag} -> {b64, hash, width, height}
                                   Consumed by TaggedImageProvider.
    POST /set_image_by_tag         {tag, image_b64} -> {created, …}
                                   Consumed by TaggedImageSink.  Creates
                                   the slot if absent, overwrites the
                                   slot's image if present (previous
                                   image goes to history).
    POST /save_state / /export_state / /load_state /
      /load_state_from_content      — store.handle_*
    POST /playground_reregister    single-shot re-register with daemon
"""

import base64
import hashlib
import threading
from io import BytesIO

from PIL import Image

from pgruntime.daemon_registry import reregister_handler
from pgruntime.ports import port_for
from pgruntime.tagged_state import TaggedStateStore


PLAYGROUND_ID   = "taggedimages"
PLAYGROUND_NAME = "Tagged Images"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = []

HISTORY_MAX = 12

# Image byte store.  Keyed by 16-char sha256 prefix.  In-memory only.
_preprocessed_lock = threading.Lock()
_preprocessed      = {}
_PREPROCESSED_MAX  = 128


def _log(msg):
    print(f"[taggedimages] {msg}", flush=True)


# ---------------------------------------------------------------------------
#  Slot normalization + enrichment (image-specific)
# ---------------------------------------------------------------------------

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


def _normalize_slots(raw_slots):
    slots = []
    for s in raw_slots:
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
    return slots


def _enrich_slots_for_response(slots):
    """Add dataUrl to each slot's image entry from _preprocessed."""
    out = []
    for slot in slots:
        img_out = None
        if slot.get("image"):
            h = slot["image"]["hash"]
            with _preprocessed_lock:
                entry = _preprocessed.get(h)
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


def _extra_save_payload(slots):
    """Collect image bytes for every referenced hash."""
    referenced = set()
    for slot in slots:
        img = slot.get("image")
        if img and img.get("hash"):
            referenced.add(img["hash"])
        for h in (slot.get("history") or []):
            if h and h.get("hash"):
                referenced.add(h["hash"])

    images_out = {}
    with _preprocessed_lock:
        for h in referenced:
            entry = _preprocessed.get(h)
            if entry is None:
                continue
            images_out[h] = {
                "width":  entry["width"],
                "height": entry["height"],
                "b64":    base64.b64encode(entry["png_bytes"]).decode("ascii"),
            }
    return {"images": images_out}


def _extra_load_hook(data):
    """Restore _preprocessed from the save's images dict."""
    raw_images = data.get("images") or {}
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


def _extra_save_stats(payload):
    """Compute image_count, missing_count, custom message."""
    images_out = payload.get("images") or {}
    referenced = set()
    for slot in payload.get("slots", []):
        img = slot.get("image")
        if img and img.get("hash"):
            referenced.add(img["hash"])
        for h in (slot.get("history") or []):
            if h and h.get("hash"):
                referenced.add(h["hash"])
    missing = len(referenced - set(images_out.keys()))
    msg = (
        f"saved {len(payload['slots'])} slot(s), "
        f"{len(images_out)} image(s)"
    )
    if missing:
        msg += f" ({missing} image(s) were already lost in cache)"
    return {
        "image_count":   len(images_out),
        "missing_count": missing,
        "message":       msg,
    }


# ---------------------------------------------------------------------------
#  Store instance
# ---------------------------------------------------------------------------

store = TaggedStateStore(
    save_subdir       = "taggedimages",
    normalize_slots   = _normalize_slots,
    enrich_slots      = _enrich_slots_for_response,
    extra_save_payload = _extra_save_payload,
    extra_load_hook   = _extra_load_hook,
    extra_save_stats  = _extra_save_stats,
    on_log            = _log,
)


def autoload_state_if_present():
    """Kept as a wrapper so `taggedimages_playground.py` doesn't need
    to change; forwards to `store.autoload()`."""
    return store.autoload()


# ---------------------------------------------------------------------------
#  Image store helper (shared by upload / set_image_by_tag)
# ---------------------------------------------------------------------------

def _store_image_bytes(raw):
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
    return {"success": True, "hash": h_hex, "width": w, "height": h}


# ---------------------------------------------------------------------------
#  /get_image_by_hash
# ---------------------------------------------------------------------------

def handle_get_image_by_hash(payload):
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}
    h = payload.get("hash")
    if not h or not isinstance(h, str):
        return {"success": False, "message": "hash required"}
    with _preprocessed_lock:
        entry = _preprocessed.get(h)
    if entry is None:
        return {"success": False, "message": f"image {h!r} is no longer cached"}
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

    slot = store.get_slot(tag)
    if slot is None:
        store.record_missing(tag)
        _log(f"WARNING: node requested tag {tag!r} — not registered")
        return {
            "success": False,
            "message": f"tag {tag!r} is not registered in the playground",
        }

    img_meta = slot.get("image")
    if not img_meta or not img_meta.get("hash"):
        store.record_missing(tag)
        _log(f"WARNING: node requested tag {tag!r} — slot has no image")
        return {
            "success": False,
            "message": f"tag {tag!r} exists but has no image loaded",
        }

    h = img_meta["hash"]
    with _preprocessed_lock:
        entry = _preprocessed.get(h)
    if entry is None:
        store.record_missing(tag)
        _log(f"WARNING: tag {tag!r} image {h!r} not in store")
        return {
            "success": False,
            "message": (
                f"image for tag {tag!r} is not cached "
                f"(server may have restarted; re-upload in the playground)"
            ),
        }

    b64 = base64.b64encode(entry["png_bytes"]).decode("ascii")
    _log(f"served tag={tag!r} hash={h} {entry['width']}x{entry['height']}")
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

def _push_image_history(slot, img_meta):
    if not img_meta or not img_meta.get("hash"):
        return
    slot["history"] = slot.get("history") or []
    slot["history"] = [
        x for x in slot["history"]
        if x.get("hash") != img_meta["hash"]
    ]
    slot["history"].insert(0, {
        "hash":   img_meta["hash"],
        "width":  img_meta.get("width", 0),
        "height": img_meta.get("height", 0),
    })
    if len(slot["history"]) > HISTORY_MAX:
        slot["history"] = slot["history"][:HISTORY_MAX]


def handle_set_image_by_tag(payload):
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

    def updater(slot):
        old_img = slot.get("image")
        if old_img:
            _push_image_history(slot, old_img)
        slot["image"] = img_meta

    created, _version = store.update_or_create_slot(
        tag,
        create=lambda: {"tag": tag, "image": img_meta, "history": []},
        update=updater,
    )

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
#  Daemon registration + ROUTES
# ---------------------------------------------------------------------------

handle_playground_reregister = reregister_handler(
    PLAYGROUND_ID, PLAYGROUND_NAME, PLAYGROUND_PORT,
    layer_slots=LAYER_SLOTS,
)


ROUTES = {
    "/state":                    store.handle_state,
    "/version":                  store.handle_version,
    "/new_state":                store.handle_new_state,
    "/upload_image":             handle_upload_image,
    "/get_image_by_hash":        handle_get_image_by_hash,
    "/get_image_by_tag":         handle_get_image_by_tag,
    "/set_image_by_tag":         handle_set_image_by_tag,
    "/save_state":               store.handle_save_state,
    "/export_state":             store.handle_export_state,
    "/load_state":               store.handle_load_state,
    "/load_state_from_content":  store.handle_load_state_from_content,
    "/playground_reregister":    handle_playground_reregister,
}

RAW_ROUTES = {}
