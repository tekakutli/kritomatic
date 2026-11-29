"""Shared state, lock, mode flags, and low-level helpers for the
interceptor server.  STABLE module.

This is the "leaf" of the interceptor_server_* family: every other
sub-module imports from here, and this module imports only stdlib.

Contents:

  · `_TASKS`         — the task registry, keyed by daemon batch_id.
  · `_LOCK`          — protects `_TASKS` and the mode flags.
  · `_GC_MAX_AGE_SEC` — 30-minute sweep window for terminal tasks.
  · `_AUTO_RUN`      — server-owned bool, default True (see below).
  · `_CAPTURE_MODE`  — server-owned bool, default False.
  · `_log`           — one-line log helper with the [interceptor]
                       prefix.
  · `_gc`            — drops terminal tasks older than the sweep
                       window.
  · `_post_json`     — POST a JSON body and parse a JSON response.
  · `get_modes`      — read-only snapshot of `_AUTO_RUN` /
                       `_CAPTURE_MODE`.
  · `set_modes`      — mutate the flags atomically under `_LOCK`.

Why the mode flags live here (and why they're reassigned, not
mutated)
=========================================
They are booleans, not objects, so a `from state import _AUTO_RUN`
binding in another module would capture the initial value and never
see later updates.  `get_modes()` / `set_modes()` are the only safe
accessors — every module that needs the mode values goes through
them.  See `interceptor_server_intake.handle_intake` and
`interceptor_server_modes.handle_set_modes`.

Why `_TASKS` / `_LOCK` are directly imported by other modules
=========================================
They are a dict and a lock object — never reassigned, only mutated.
A `from state import _TASKS` binding is stable for the process
lifetime and identical in performance to a local variable.  This is
safe; the mode flags are the only reason `get_modes()` /
`set_modes()` exist.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.request


_TASKS: dict = {}
_LOCK = threading.Lock()
_GC_MAX_AGE_SEC = 1800   # 30 min

# Server-owned mode state.  Client mirrors both via the poll loop and
# toggles them via /intercept/set_modes.  Modified only under _LOCK
# (see set_modes).  Default auto_run=True: the interceptor's core
# use case is review-then-run, and the "run" step benefits from not
# requiring a second click.
_AUTO_RUN = True
_CAPTURE_MODE = False


def _log(msg):
    print(f"[interceptor] {msg}", flush=True)


def get_modes():
    """Return the current mode flags.

    Does NOT acquire `_LOCK`.  Simple bool reads are atomic in
    CPython, and callers of this function may already hold `_LOCK`
    (e.g. `handle_intake`), where acquiring again would deadlock.
    The returned dict is a snapshot; subsequent changes via
    `set_modes` are not reflected in the old dict.
    """
    return {"auto_run": _AUTO_RUN, "capture_mode": _CAPTURE_MODE}


def set_modes(auto_run=None, capture_mode=None):
    """Update the mode flags atomically under `_LOCK`.

    `None` means "leave unchanged".  Any non-None value is coerced
    to `bool`.  Returns the resulting state dict.
    """
    global _AUTO_RUN, _CAPTURE_MODE
    with _LOCK:
        if auto_run is not None:
            _AUTO_RUN = bool(auto_run)
        if capture_mode is not None:
            _CAPTURE_MODE = bool(capture_mode)
        return {"auto_run": _AUTO_RUN, "capture_mode": _CAPTURE_MODE}


def _gc():
    """Remove terminal-state tasks older than `_GC_MAX_AGE_SEC`.

    Terminal states are `done`, `error`, `cancelled`, and `expired`.
    `expired` covers tasks the daemon's 15-minute intercept timeout
    swept before the interceptor noticed (see
    `interceptor_server_intake.handle_list`).

    `queued` and `running` are never collected: the only path to a
    terminal state for a queued task is Run, Discard, Cancel, or the
    daemon's own sweep.  Collecting a still-queued task would delete
    the only record of it before the user has any chance to act on it.

    `done` tasks that still have captured entries are collected like
    any other `done` task — the captures live on the task itself, so
    they go with it.  The interceptor's UI never promises permanence
    for captures; the user's opportunity window is 30 min after Run.
    """
    now = time.time()
    with _LOCK:
        stale = [
            tid for tid, t in _TASKS.items()
            if (now - t["received_at"]) > _GC_MAX_AGE_SEC
            and t["status"] in ("done", "error", "cancelled", "expired")
        ]
        for tid in stale:
            del _TASKS[tid]


def _post_json(url, body, timeout=5.0):
    """POST a JSON body and parse a JSON response.  Raises on any
    transport or parse failure.  Used for the multimask push from
    `interceptor_server_run._do_run`."""
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw else {}