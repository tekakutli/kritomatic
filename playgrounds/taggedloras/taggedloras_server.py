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
                                   Updates the first slot with that
                                   tag, or creates one.  No node uses
                                   this today; kept symmetric with
                                   taggedtexts.
    POST /save_state / /export_state / /load_state /
      /load_state_from_content      — store.handle_*
    POST /playground_reregister    single-shot re-register with daemon
"""

from pgruntime.daemon_registry import reregister_handler
from pgruntime.ports import port_for
from pgruntime.tagged_state import TaggedStateStore


PLAYGROUND_ID   = "taggedloras"
PLAYGROUND_NAME = "Tagged LoRAs"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = []

HISTORY_MAX = 12


def _log(msg):
    print(f"[taggedloras] {msg}", flush=True)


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
#
# Slots can share a `tag`.  All slots with this tag contribute their
# text, joined with `\n`, in their order in `_state["slots"]`.  The
# node's parser skips blank lines, so a trailing newline in one slot's
# text or an empty slot contributes no stray entries — the concat is
# forgiving.
#
# Backward compat: with one slot per tag, this returns exactly that
# slot's text.  With zero slots, behaves as before (missing-tag
# recorded, success: false).  The only new case is two-or-more slots
# with the same tag, where previously only the first would have been
# served.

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
#  /set_text_by_tag — symmetric with taggedtexts; no node uses it today
#  but the endpoint is here if a sink node is ever wanted.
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
    "/get_text_by_tag":          handle_get_text_by_tag,
    "/set_text_by_tag":          handle_set_text_by_tag,
    "/save_state":               store.handle_save_state,
    "/export_state":             store.handle_export_state,
    "/load_state":               store.handle_load_state,
    "/load_state_from_content":  store.handle_load_state_from_content,
    "/playground_reregister":    handle_playground_reregister,
}

RAW_ROUTES = {}