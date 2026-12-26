"""HTTP routes for the taggedtexts playground.

State machinery (state get/set, version, save/load, autoload,
missing-tag tracker) lives in `pgruntime.tagged_state.TaggedStateStore`.
Text-specific endpoints remain here.

Routes
======

    POST /state                    get / set  — store.handle_state
    POST /version                  version only — store.handle_version
    POST /get_text_by_tag          {tag} -> {text} — TaggedTextProvider
    POST /set_text_by_tag          {tag, text} -> {created} — TaggedTextSink
    POST /save_state / /export_state / /load_state /
      /load_state_from_content      — store.handle_*
    POST /playground_reregister    single-shot re-register with daemon
"""

from pgruntime.daemon_registry import reregister_handler
from pgruntime.ports import port_for
from pgruntime.tagged_state import TaggedStateStore


PLAYGROUND_ID   = "taggedtexts"
PLAYGROUND_NAME = "Tagged Texts"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = []

HISTORY_MAX = 12


def _log(msg):
    print(f"[taggedtexts] {msg}", flush=True)


# ---------------------------------------------------------------------------
#  Slot normalization (text-specific)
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
    save_subdir     = "taggedtexts",
    normalize_slots = _normalize_slots,
    on_log          = _log,
)


def autoload_state_if_present():
    """Kept as a wrapper so `taggedtexts_playground.py` doesn't need
    to change; forwards to `store.autoload()`."""
    return store.autoload()


# ---------------------------------------------------------------------------
#  /get_text_by_tag — TaggedTextProvider's intake
# ---------------------------------------------------------------------------

def handle_get_text_by_tag(payload):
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

    text = slot.get("text", "")
    _log(f"served tag={tag!r} ({len(text)} chars)")
    return {
        "success": True,
        "tag":     tag,
        "text":    text,
    }


# ---------------------------------------------------------------------------
#  /set_text_by_tag — TaggedTextSink's intake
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
    "/save_state":               store.handle_save_state,
    "/export_state":             store.handle_export_state,
    "/load_state":               store.handle_load_state,
    "/load_state_from_content":  store.handle_load_state_from_content,
    "/playground_reregister":    handle_playground_reregister,
}

RAW_ROUTES = {}
