"""HTTP routes for the taggedtexts playground.

Routes
======

    POST /state                    get (browser) or set (browser)
                                   returns {slots, recent_missing, version}
    POST /version                  version only (for IS_CHANGED sweeps)
    POST /get_text_by_tag          {tag} -> {text} — TaggedTextProvider
    POST /set_text_by_tag          {tag, text} -> {created} — TaggedTextSink
    POST /save_state               Dump slots to default save file.
    POST /export_state             Return same payload as JSON text.
    POST /load_state               Read the default file, rebuild state.
    POST /load_state_from_content  Rebuild from JSON the browser sent.
    POST /playground_reregister    single-shot re-register with daemon

Text content is stored inline in each slot — no `_preprocessed` byte
cache and no `/upload_image` endpoint.  Text is small and mutable;
the browser's debounced `/state` sync is the write path.
"""

import hashlib
import json
import threading
import time
from pathlib import Path

from pgruntime.daemon_registry import reregister_handler
from pgruntime.ports import port_for


PLAYGROUND_ID   = "taggedtexts"
PLAYGROUND_NAME = "Tagged Texts"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = []

# Per-slot history cap.  Matches the browser's client-side HISTORY_MAX.
HISTORY_MAX = 12


_state_lock = threading.RLock()
_state      = None
_version    = ""

_RECENT_MISSING_TTL_S = 600.0
_RECENT_MISSING_MAX   = 20
_recent_missing_lock  = threading.Lock()
_recent_missing       = {}

_save_lock = threading.Lock()

SAVE_FORMAT_VERSION = "1"


def _log(msg):
    print(f"[taggedtexts] {msg}", flush=True)


# ---------------------------------------------------------------------------
#  Save-file path discovery
# ---------------------------------------------------------------------------

def _find_save_path():
    p = Path(__file__).resolve().parent
    for _ in range(8):
        data_dir = p / "data"
        if data_dir.is_dir():
            return data_dir / "taggedtexts" / "state.json"
        if p == p.parent:
            break
        p = p.parent
    return (
        Path(__file__).resolve().parents[2]
        / "data" / "taggedtexts" / "state.json"
    )


# ---------------------------------------------------------------------------
#  State normalisation
# ---------------------------------------------------------------------------

def _default_state():
    return {"slots": []}


def _normalize_state(raw):
    slots = []
    for s in (raw.get("slots") or []):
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
        slots_snapshot = _state["slots"] if _state else []

    return {
        "success":        True,
        "version":        version_snapshot,
        "slots":          slots_snapshot,
        "recent_missing": _recent_missing_list(),
    }


def handle_version(_payload):
    with _state_lock:
        return {"success": True, "version": _version}


# ---------------------------------------------------------------------------
#  /get_text_by_tag — TaggedTextProvider's intake
# ---------------------------------------------------------------------------

def handle_get_text_by_tag(payload):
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

def handle_set_text_by_tag(payload):
    """Push a text under `tag`.

    Two cases:

      · Slot with this tag exists  → its text is replaced; the
        previous text is pushed onto the slot's history (deduped,
        capped).  Slot stays in its position.

      · No slot with this tag      → new slot appended at the end
        with this tag and text (empty history).  `created: true`
        distinguishes the two.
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

    text = payload.get("text")
    if text is None or not isinstance(text, str):
        return {"success": False, "message": "text required"}

    with _state_lock:
        if _state is None:
            _state = _default_state()
        slots = _state["slots"]

        existing = next(
            (s for s in slots if s.get("tag") == tag),
            None,
        )

        if existing is not None:
            old_text = existing.get("text", "")
            if old_text:
                history = [
                    x for x in (existing.get("history") or [])
                    if x.get("text") != old_text
                ]
                history.insert(0, {"text": old_text})
                existing["history"] = history[:HISTORY_MAX]
            existing["text"] = text
            created = False
        else:
            slots.append({
                "tag":     tag,
                "text":    text,
                "history": [],
            })
            created = True

        _version = _compute_version(_state)

    _log(f"set_text_by_tag: {'created' if created else 'updated'} "
         f"tag={tag!r} ({len(text)} chars)")
    return {
        "success": True,
        "tag":     tag,
        "created": created,
    }


# ---------------------------------------------------------------------------
#  Save / export / load state
# ---------------------------------------------------------------------------

def _build_save_payload():
    with _state_lock:
        snap = dict(_state) if _state else _default_state()

    slots_out = []
    for slot in (snap.get("slots") or []):
        s = {"tag": slot.get("tag", "")}
        s["text"] = slot.get("text", "")
        s["history"] = [
            {"text": h["text"]}
            for h in (slot.get("history") or [])
            if h and isinstance(h.get("text"), str) and h["text"]
        ]
        slots_out.append(s)

    payload = {
        "version":  SAVE_FORMAT_VERSION,
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "slots":    slots_out,
    }
    return payload


def handle_save_state(_payload):
    path = _find_save_path()

    with _save_lock:
        payload = _build_save_payload()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(payload, indent=2, sort_keys=False),
                encoding="utf-8",
            )
        except OSError as e:
            return {"success": False, "message": f"write failed: {e}"}

    slots_out = payload["slots"]
    msg = f"saved {len(slots_out)} slot(s)"
    _log(f"save_state: {msg} → {path}")
    return {
        "success":    True,
        "path":       str(path),
        "slot_count": len(slots_out),
        "message":    msg,
    }


def handle_export_state(_payload):
    with _save_lock:
        payload = _build_save_payload()

    timestamp = time.strftime("%Y%m%d_%H%M%S", time.gmtime())
    filename  = f"taggedtexts_state_{timestamp}.json"
    json_str  = json.dumps(payload, indent=2, sort_keys=False)

    _log(f"export_state: {len(payload['slots'])} slot(s) → {filename}")
    return {
        "success":    True,
        "json":       json_str,
        "filename":   filename,
        "slot_count": len(payload["slots"]),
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

    raw_slots = data.get("slots") or []
    new_state   = _normalize_state({"slots": raw_slots})
    new_version = _compute_version(new_state)

    with _state_lock:
        _state   = new_state
        _version = new_version

    _log(f"load_state: {len(new_state['slots'])} slot(s), "
         f"v{new_version[:8]}")
    return {
        "success":    True,
        "slot_count": len(new_state["slots"]),
        "version":    new_version,
        "slots":      new_state["slots"],
    }


def autoload_state_if_present():
    path = _find_save_path()
    if not path.is_file():
        _log(f"autoload: no save file at {path}; starting empty")
        return False

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        _log(f"autoload: could not read {path}: {e}; starting empty")
        return False

    with _save_lock:
        result = _apply_state_data(data)

    if result.get("success"):
        _log(
            f"autoload: loaded {result['slot_count']} slot(s) "
            f"from {path}"
        )
        return True

    _log(
        f"autoload: {path} could not be applied: "
        f"{result.get('message', 'unknown')}; starting empty"
    )
    return False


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
            f"loaded {result['slot_count']} slot(s)"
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
            f"loaded {result['slot_count']} slot(s) "
            f"from {filename}"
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
    "/get_text_by_tag":          handle_get_text_by_tag,
    "/set_text_by_tag":          handle_set_text_by_tag,
    "/save_state":               handle_save_state,
    "/export_state":             handle_export_state,
    "/load_state":               handle_load_state,
    "/load_state_from_content":  handle_load_state_from_content,
    "/playground_reregister":    handle_playground_reregister,
}

RAW_ROUTES = {}