"""Mode toggle handler.  FLUID module.

`handle_set_modes` is a thin wrapper over
`interceptor_server_state.set_modes`.  It lives in its own file
because it is expected to grow: adding a new mode flag is a two-line
change here (plus a default in `interceptor_server_state`), and no
other handler needs to change.

Future mode flags — some candidates that fit the pattern:

  · auto-discard-error   — drop tasks that fail automatically.
  · preview-first        — capture but auto-preview the first result.
  · per-workflow overrides — different mode per workflow name.
"""

from __future__ import annotations

from . import interceptor_server_state as state
from .interceptor_server_state import _log


def handle_set_modes(payload):
    """Toggle server-owned mode flags.

    Both fields (`auto_run`, `capture_mode`) are optional; omitted
    fields leave the current value unchanged.  The response echoes
    the resulting state so the client can update its mirror without
    waiting for the next poll (though the poll also returns the
    state, so a missed echo self-heals).

    No side effects on existing tasks.  Auto-run only affects future
    intakes; existing queued tasks stay queued.  Capture mode affects
    future runs (manual or auto).
    """
    payload = payload or {}
    auto_run     = payload.get("auto_run")     if "auto_run"     in payload else None
    capture_mode = payload.get("capture_mode") if "capture_mode" in payload else None

    result = state.set_modes(
        auto_run=auto_run,
        capture_mode=capture_mode,
    )
    _log(f"set_modes: {result}")
    return {"success": True, **result}