"""pgruntime.tagged_state — shared state store for "tagged" playgrounds.

A "tagged" playground holds a list of {tag -> value} slots with per-slot
history.  `taggedimages` and `taggedtexts` are the first two members; any
future sibling that wants the same semantics (pasteboard, palette, prompt
bank, …) can adopt this store and inherit:

    · POST /state            get + set (`op:"set"` replaces the whole
                             slot list)
    · POST /version          a hash of the current state, for IS_CHANGED
                             sweeps and for the browser's version poll
    · POST /save_state / /export_state / /load_state /
      /load_state_from_content  — save-file CRUD
    · autoload()             — restore from the default save file at
                             startup
    · missing-tag tracker    — records tags a node asked for that
                             aren't registered, so the browser can
                             show a warning banner

Playground-specific bits stay in each playground:

    · the shape of a slot (image vs text vs …) — provided via
      `normalize_slots(slot_list) -> slot_list`
    · extra top-level keys in the save file (e.g. images' `images`
      map) — provided via `extra_save_payload(slots) -> dict`
    · restoring anything extra on load (images: repopulate the
      `_preprocessed` byte cache) — provided via
      `extra_load_hook(save_data: dict) -> None`
    · response-slot enrichment (images: add `dataUrl` to each image
      entry from the byte cache) — provided via
      `enrich_slots(slot_list) -> slot_list`
    · extra response stats for save/export (images: `image_count`,
      `missing_count`, a custom `message`) — provided via
      `extra_save_stats(payload: dict) -> dict`

The optional `enrich_slots` / `extra_save_payload` / `extra_load_hook`
/ `extra_save_stats` callbacks can be omitted entirely — texts omits
all four, images uses all four.

`update_or_create_slot(tag, create, update)` is a convenience for the
sink-style endpoints (TaggedImageSink / TaggedTextSink / future):
"find the slot with this tag and mutate it, or append a new one" —
atomic under the state lock, returns (created: bool, new_version: str).

USAGE
=====

    store = TaggedStateStore(
        save_subdir="myplayground",
        normalize_slots=my_normalize,
        # optional callbacks as needed
    )
    ROUTES = {
        "/state":                   store.handle_state,
        "/version":                 store.handle_version,
        "/save_state":              store.handle_save_state,
        "/export_state":            store.handle_export_state,
        "/load_state":              store.handle_load_state,
        "/load_state_from_content": store.handle_load_state_from_content,
        # plus playground-specific endpoints
    }

    # In the playground's main():
    store.autoload()
    serve_playground(..., routes=ROUTES, ...)
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Callable, Optional


SAVE_FORMAT_VERSION = "1"

_RECENT_MISSING_TTL_S = 600.0
_RECENT_MISSING_MAX   = 20


class TaggedStateStore:
    """Shared state machinery for "tagged slot" playgrounds."""

    def __init__(
        self,
        *,
        save_subdir: str,
        normalize_slots: Callable[[list], list],
        enrich_slots: Optional[Callable[[list], list]] = None,
        extra_save_payload: Optional[Callable[[list], dict]] = None,
        extra_load_hook: Optional[Callable[[dict], None]] = None,
        extra_save_stats: Optional[Callable[[dict], dict]] = None,
        on_log: Optional[Callable[[str], None]] = None,
    ):
        self._state: Optional[dict] = None
        self._version = ""
        self._lock = threading.RLock()
        self._save_lock = threading.Lock()

        self._save_subdir = save_subdir
        self._normalize_slots = normalize_slots
        self._enrich_slots = enrich_slots
        self._extra_save_payload = extra_save_payload
        self._extra_load_hook = extra_load_hook
        self._extra_save_stats = extra_save_stats
        self._log = on_log or (
            lambda m: print(f"[{save_subdir}] {m}", flush=True)
        )

        self._recent_missing: dict = {}
        self._recent_missing_lock = threading.Lock()

        self._save_path_cache: Optional[Path] = None

    # ---- save-file path discovery ----

    def _save_path(self) -> Path:
        if self._save_path_cache is not None:
            return self._save_path_cache
        p = Path(__file__).resolve().parent
        for _ in range(8):
            data_dir = p / "data"
            if data_dir.is_dir():
                self._save_path_cache = (
                    data_dir / self._save_subdir / "state.json"
                )
                return self._save_path_cache
            if p == p.parent:
                break
            p = p.parent
        self._save_path_cache = (
            Path(__file__).resolve().parents[2]
            / "data" / self._save_subdir / "state.json"
        )
        return self._save_path_cache

    # ---- version ----

    @staticmethod
    def _compute_version(state: dict) -> str:
        canonical = json.dumps(state, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def get_version(self) -> str:
        with self._lock:
            return self._version

    # ---- missing-tag tracker ----

    def record_missing(self, tag: str) -> None:
        now = time.time()
        cutoff = now - _RECENT_MISSING_TTL_S
        with self._recent_missing_lock:
            self._recent_missing[tag] = now
            for k in [k for k, v in self._recent_missing.items()
                      if v < cutoff]:
                del self._recent_missing[k]
            if len(self._recent_missing) > _RECENT_MISSING_MAX:
                ordered = sorted(
                    self._recent_missing.items(), key=lambda kv: kv[1],
                )
                overflow = len(self._recent_missing) - _RECENT_MISSING_MAX
                for k, _ in ordered[:overflow]:
                    del self._recent_missing[k]

    def recent_missing_list(self) -> list:
        cutoff = time.time() - _RECENT_MISSING_TTL_S
        with self._recent_missing_lock:
            items = [
                {"tag": k, "at": v}
                for k, v in self._recent_missing.items()
                if v >= cutoff
            ]
        items.sort(key=lambda m: m["at"], reverse=True)
        return items

    # ---- state accessors ----

    def get_slots(self) -> list:
        with self._lock:
            return list(self._state["slots"]) if self._state else []

    def get_slot(self, tag: str) -> Optional[dict]:
        """Find a slot by tag.  Returns a live reference to the slot
        dict inside `_state` — read-only please."""
        with self._lock:
            if not self._state:
                return None
            for s in self._state["slots"]:
                if s.get("tag") == tag:
                    return s
            return None

    # ---- /state handler ----

    def handle_state(self, payload):
        if not isinstance(payload, dict):
            return {"success": False, "message": "expected a JSON object"}

        if payload.get("op") == "set":
            raw = payload.get("state") or {}
            slots = self._normalize_slots(raw.get("slots") or [])
            new_state = {"slots": slots}
            new_version = self._compute_version(new_state)
            with self._lock:
                self._state = new_state
                self._version = new_version
            self._log(
                f"state set: {len(slots)} slot(s) v{new_version[:8]}"
            )
            return {"success": True, "version": new_version}

        with self._lock:
            version_snapshot = self._version
            slots = list(self._state["slots"]) if self._state else []

        if self._enrich_slots is not None:
            slots = self._enrich_slots(slots)

        return {
            "success":        True,
            "version":        version_snapshot,
            "slots":          slots,
            "recent_missing": self.recent_missing_list(),
        }

    # ---- /version handler ----

    def handle_version(self, _payload):
        with self._lock:
            return {"success": True, "version": self._version}

    # ---- save / export / load ----

    def _build_save_payload(self) -> dict:
        with self._lock:
            slots = [
                dict(s) for s in (self._state["slots"] if self._state else [])
            ]
        payload = {
            "version":  SAVE_FORMAT_VERSION,
            "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "slots":    slots,
        }
        if self._extra_save_payload is not None:
            payload.update(self._extra_save_payload(slots))
        return payload

    def _compute_extra_stats(self, payload: dict) -> dict:
        if self._extra_save_stats is None:
            return {}
        try:
            return self._extra_save_stats(payload) or {}
        except Exception:
            return {}

    def handle_save_state(self, _payload):
        path = self._save_path()
        with self._save_lock:
            payload = self._build_save_payload()
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(
                    json.dumps(payload, indent=2, sort_keys=False),
                    encoding="utf-8",
                )
            except OSError as e:
                return {"success": False, "message": f"write failed: {e}"}

        stats = self._compute_extra_stats(payload)
        slot_count = len(payload.get("slots", []))
        msg = stats.pop("message", None) or f"saved {slot_count} slot(s)"
        response = {
            "success":    True,
            "path":       str(path),
            "slot_count": slot_count,
        }
        response.update(stats)
        response["message"] = msg
        self._log(f"save_state: {msg} → {path}")
        return response

    def handle_export_state(self, _payload):
        with self._save_lock:
            payload = self._build_save_payload()
        timestamp = time.strftime("%Y%m%d_%H%M%S", time.gmtime())
        filename  = f"{self._save_subdir}_state_{timestamp}.json"
        json_str  = json.dumps(payload, indent=2, sort_keys=False)
        self._log(
            f"export_state: {len(payload['slots'])} slot(s) → {filename}"
        )
        response = {
            "success":    True,
            "json":       json_str,
            "filename":   filename,
            "slot_count": len(payload.get("slots", [])),
        }
        stats = self._compute_extra_stats(payload)
        stats.pop("message", None)
        response.update(stats)
        return response

    def _apply_state_data(self, data: dict) -> dict:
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
        if self._extra_load_hook is not None:
            try:
                self._extra_load_hook(data)
            except Exception as e:
                return {
                    "success": False,
                    "message": f"load hook failed: {e}",
                }
        raw_slots = data.get("slots") or []
        new_slots = self._normalize_slots(raw_slots)
        new_state = {"slots": new_slots}
        new_version = self._compute_version(new_state)
        with self._lock:
            self._state = new_state
            self._version = new_version
        self._log(
            f"load_state: {len(new_slots)} slot(s) v{new_version[:8]}"
        )
        if self._enrich_slots is not None:
            response_slots = self._enrich_slots(list(new_slots))
        else:
            response_slots = new_slots
        return {
            "success":    True,
            "slot_count": len(new_slots),
            "version":    new_version,
            "slots":      response_slots,
        }

    def handle_load_state(self, _payload):
        path = self._save_path()
        with self._save_lock:
            if not path.is_file():
                return {
                    "success": False,
                    "message": f"no save file at {path}",
                }
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception as e:
                return {"success": False, "message": f"read failed: {e}"}
            result = self._apply_state_data(data)
        if result.get("success"):
            result["path"] = str(path)
            result["message"] = f"loaded {result['slot_count']} slot(s)"
        return result

    def handle_load_state_from_content(self, payload):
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
        with self._save_lock:
            result = self._apply_state_data(data)
        if result.get("success"):
            result["message"] = (
                f"loaded {result['slot_count']} slot(s) from {filename}"
            )
        return result

    def autoload(self) -> bool:
        path = self._save_path()
        if not path.is_file():
            self._log(f"autoload: no save file at {path}; starting empty")
            return False
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            self._log(
                f"autoload: could not read {path}: {e}; starting empty"
            )
            return False
        with self._save_lock:
            result = self._apply_state_data(data)
        if result.get("success"):
            self._log(
                f"autoload: loaded {result['slot_count']} slot(s) "
                f"from {path}"
            )
            return True
        self._log(
            f"autoload: {path} could not be applied: "
            f"{result.get('message', 'unknown')}; starting empty"
        )
        return False

    # ---- sink-side slot mutation ----

    def update_or_create_slot(
        self,
        tag: str,
        *,
        create: Callable[[], dict],
        update: Callable[[dict], None],
    ) -> tuple:
        """Find a slot by tag and mutate it, or append a new one.

        Args:
          tag: the tag to look for.
          create: a zero-arg callable that returns a new slot dict
            when the tag doesn't exist.
          update: a callable that mutates an existing slot dict in
            place.

        Returns (created: bool, new_version: str).  Runs under the
        state lock — atomic relative to other state operations.
        """
        with self._lock:
            if self._state is None:
                self._state = {"slots": []}
            slots = self._state["slots"]
            existing = next(
                (s for s in slots if s.get("tag") == tag),
                None,
            )
            if existing is not None:
                update(existing)
                created = False
            else:
                slots.append(create())
                created = True
            self._version = self._compute_version(self._state)
            return created, self._version