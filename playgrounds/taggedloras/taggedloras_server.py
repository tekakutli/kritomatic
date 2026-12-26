"""HTTP routes for the taggedloras playground.

State machinery (state get/set, version, save/load, autoload,
missing-tag tracker) lives in `pgruntime.tagged_state.TaggedStateStore`.

Multiple slots can share the same `tag` — the `TaggedLoRAChain` node
pulls every matching slot's text, concatenated in slot order, so a
single node becomes a chain built from all slots in that group.

Routes
======

    POST /state                    get / set  — store.handle_state
    POST /version                  version only — store.handle_version
    POST /get_text_by_tag          {tag} -> {text, slot_count}
                                   Concatenation of all slots with
                                   that tag, in slot order.
    POST /set_text_by_tag          {tag, text} -> {created}
    POST /list_loras               Proxy to ComfyUI's
                                   /object_info/LoraLoader — returns
                                   the lora_name enum so the browser
                                   can offer a picker.  Cached for
                                   30s.
    POST /save_state / /export_state / /load_state /
      /load_state_from_content      — store.handle_*
    POST /playground_reregister    single-shot re-register with daemon
"""

import json
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from pgruntime.daemon_registry import reregister_handler
from pgruntime.ports import port_for
from pgruntime.tagged_state import TaggedStateStore


PLAYGROUND_ID   = "taggedloras"
PLAYGROUND_NAME = "Tagged LoRAs"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = []

HISTORY_MAX = 12

_LORA_CACHE_TTL_S = 30.0
_lora_cache_lock = threading.Lock()
_lora_cache = {"value": None, "at": 0.0}


def _log(msg):
    print(f"[taggedloras] {msg}", flush=True)


# Try to pick up the same ComfyUI URL the workflow scripts use.
_COMFYUI_URL_DEFAULT = "http://127.0.0.1:8188"
try:
    _SCRIPTS_DIR = (
        Path(__file__).resolve().parents[2]
        / "kritomatic_xremap" / "scripts"
    )
    if str(_SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS_DIR))
    from comfy_server import COMFYUI_URL as _COMFYUI_URL_DEFAULT  # noqa: E402
except Exception:
    pass


# ---------------------------------------------------------------------------
#  Slot normalization
# ---------------------------------------------------------------------------

def _normalize_slots(raw_slots):
    slots = []
    for s in raw_slots:
        if not isinstance(s, dict):
            continue
        tag = s.get("tag")
        if not isinstance(tag, str):
            tag = ""
        text = s.get("text")
        if not isinstance(text, str):
            text = ""
        history = []
        for hist_raw in (s.get("history") or []):
            if not isinstance(hist_raw, dict):
                continue
            t = hist_raw.get("text")
            if isinstance(t, str) and t:
                history.append({"text": t})
        history = history[:HISTORY_MAX]
        slots.append({"tag": tag, "text": text, "history": history})
    return slots


# ---------------------------------------------------------------------------
#  Store instance
# ---------------------------------------------------------------------------

store = TaggedStateStore(
    save_subdir     = "taggedloras",
    normalize_slots = _normalize_slots,
    on_log          = _log,
)


def autoload_state_if_present():
    return store.autoload()


# ---------------------------------------------------------------------------
#  /get_text_by_tag — TaggedLoRAChain's intake
# ---------------------------------------------------------------------------

def handle_get_text_by_tag(payload):
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}
    tag = payload.get("tag")
    if not tag or not isinstance(tag, str):
        return {"success": False, "message": "tag required"}

    slots = store.get_slots()
    matching = [s for s in slots if s.get("tag") == tag]

    if not matching:
        store.record_missing(tag)
        _log(f"WARNING: node requested tag {tag!r} — not registered")
        return {
            "success": False,
            "message": f"tag {tag!r} is not registered in the playground",
        }

    combined = "\n".join(s.get("text", "") for s in matching)
    _log(f"served tag={tag!r} ({len(matching)} slot(s), "
         f"{len(combined)} chars)")
    return {
        "success":    True,
        "tag":        tag,
        "text":       combined,
        "slot_count": len(matching),
    }


# ---------------------------------------------------------------------------
#  /set_text_by_tag
# ---------------------------------------------------------------------------

def _push_text_history(slot, text):
    if not text:
        return
    slot["history"] = slot.get("history") or []
    slot["history"] = [
        x for x in slot["history"] if x.get("text") != text
    ]
    slot["history"].insert(0, {"text": text})
    if len(slot["history"]) > HISTORY_MAX:
        slot["history"] = slot["history"][:HISTORY_MAX]


def handle_set_text_by_tag(payload):
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}

    tag = payload.get("tag")
    if not tag or not isinstance(tag, str):
        return {"success": False, "message": "tag required"}
    tag = tag.strip()
    if not tag:
        return {"success": False, "message": "tag required (non-empty)"}

    text = payload.get("text")
    if text is None or not isinstance(text, str):
        return {"success": False, "message": "text required"}

    def updater(slot):
        old_text = slot.get("text", "")
        if old_text:
            _push_text_history(slot, old_text)
        slot["text"] = text

    created, _version = store.update_or_create_slot(
        tag,
        create=lambda: {"tag": tag, "text": text, "history": []},
        update=updater,
    )

    _log(f"set_text_by_tag: {'created' if created else 'updated'} "
         f"tag={tag!r} ({len(text)} chars)")
    return {
        "success": True,
        "tag":     tag,
        "created": created,
    }


# ---------------------------------------------------------------------------
#  /list_loras — proxy to ComfyUI's /object_info/LoraLoader
# ---------------------------------------------------------------------------

def _fetch_loras_from_comfy(comfy_url):
    """Query ComfyUI's /object_info/LoraLoader and extract the lora_name
    enum.  Returns (list_of_names, None) on success, or
    (None, error_message) on failure.
    """
    url = comfy_url.rstrip("/") + "/object_info/LoraLoader"
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=5.0) as r:
        data = json.loads(r.read())

    try:
        node = data.get("LoraLoader")
        if not isinstance(node, dict):
            return None, (
                f"unexpected schema: no LoraLoader node in response "
                f"(got keys {list(data.keys())[:5]})"
            )
        required = node.get("input", {}).get("required", {})
        lora_entry = required.get("lora_name")
        if not isinstance(lora_entry, list) or not lora_entry:
            return None, (
                "unexpected schema: no lora_name in "
                "LoraLoader.input.required"
            )
        loras = lora_entry[0]
        if not isinstance(loras, list):
            return None, (
                "unexpected schema: lora_name[0] is not a list "
                f"(got {type(loras).__name__})"
            )
    except Exception as e:
        return None, f"failed to parse ComfyUI response: {e}"

    names = [str(x) for x in loras if isinstance(x, str)]
    return names, None


def handle_list_loras(payload):
    """Return the list of LoRA names known to ComfyUI.

    Proxies to `/object_info/LoraLoader` and extracts the
    `lora_name` enum from the input schema.  Cached for
    `_LORA_CACHE_TTL_S` seconds so opening/closing the picker
    repeatedly does not hammer ComfyUI.

    Accepts an optional `comfy_url` in the payload to override the
    server default (handy for debugging or non-standard setups).
    """
    if not isinstance(payload, dict):
        payload = {}
    comfy_url = (
        payload.get("comfy_url") or _COMFYUI_URL_DEFAULT
    ).strip()
    if not comfy_url:
        return {"success": False, "message": "no ComfyUI URL configured"}

    now = time.time()
    with _lora_cache_lock:
        cached = _lora_cache["value"]
        cached_at = _lora_cache["at"]
    if cached is not None and (now - cached_at) < _LORA_CACHE_TTL_S:
        return {
            "success": True,
            "loras":   cached,
            "count":   len(cached),
            "cached":  True,
        }

    try:
        loras, err = _fetch_loras_from_comfy(comfy_url)
    except Exception as e:
        return {
            "success": False,
            "message": f"failed to reach ComfyUI at {comfy_url}: {e}",
        }

    if err is not None:
        return {"success": False, "message": err}

    with _lora_cache_lock:
        _lora_cache["value"] = loras
        _lora_cache["at"] = now

    _log(f"list_loras: {len(loras)} LoRA(s) from {comfy_url}")
    return {
        "success": True,
        "loras":   loras,
        "count":   len(loras),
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
    "/get_text_by_tag":          handle_get_text_by_tag,
    "/set_text_by_tag":          handle_set_text_by_tag,
    "/list_loras":               handle_list_loras,
    "/save_state":               store.handle_save_state,
    "/export_state":             store.handle_export_state,
    "/load_state":               store.handle_load_state,
    "/load_state_from_content":  store.handle_load_state_from_content,
    "/playground_reregister":    handle_playground_reregister,
}

RAW_ROUTES = {}
