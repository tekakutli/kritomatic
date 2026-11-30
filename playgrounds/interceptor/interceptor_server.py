"""HTTP routes for the interceptor playground — entry point and
route table.

This module is intentionally thin.  All handlers live in sibling
modules grouped by stability:

  · interceptor_server_state.py       — task registry, lock, mode
                                        flags, shared helpers.
                                        STABLE — add new mode flags
                                        here; touch nothing else.

  · interceptor_server_intake.py      — intake / list / item.
                                        STABLE — mirrors the daemon's
                                        payload shape.

  · interceptor_server_lifecycle.py   — discard / cancel.
                                        STABLE — semantics are frozen.

  · interceptor_server_captured.py    — send_captured, delete_captured,
                                        captured_image, all_captured,
                                        _do_paste_captured.
                                        MIXED — Send is likely to grow;
                                        Delete / Image / All are stable.

  · interceptor_server_modes.py       — set_modes.
                                        FLUID — likely to grow new
                                        mode flags.

  · interceptor_server_run.py         — _do_run, handle_run, _run_async.
                                        FLUID — the core execution
                                        logic.

`PLAYGROUND_PORT` stays here because it is imported directly by
`interceptor_playground.py` and because the port assignment is a
property of the entry point, not of any handler group.

Route table
===========
Each route is a small shim; the real work lives in the handler
modules.  Adding a new route means:

  1. Write the handler in one of the sibling modules.
  2. Import it here.
  3. Add an entry to ROUTES.

`/intercept/all_captured` was added for the `captured_gallery`
playground — a read-only viewer that groups captures by generation.
It returns metadata only (b64s stripped); the gallery proxies
`/intercept/captured_image` for individual b64s.

`RAW_ROUTES` is reserved for binary POST routes (file drops).  The
interceptor currently uses none — captured images ride as base64
inside JSON, consistent with the rest of its request shapes.
"""

from __future__ import annotations

from pgruntime.ports import port_for

from .interceptor_server_intake import (
    handle_intake,
    handle_list,
    handle_item,
)
from .interceptor_server_lifecycle import (
    handle_discard,
    handle_cancel,
)
from .interceptor_server_captured import (
    handle_send_captured,
    handle_delete_captured,
    handle_captured_image,
    handle_all_captured,
)
from .interceptor_server_modes import handle_set_modes
from .interceptor_server_run import handle_run


PLAYGROUND_PORT = port_for("interceptor")


ROUTES = {
    "/intercept/intake":           handle_intake,
    "/intercept/list":             handle_list,
    "/intercept/item":             handle_item,
    "/intercept/run":              handle_run,
    "/intercept/discard":          handle_discard,
    "/intercept/cancel":           handle_cancel,
    "/intercept/set_modes":        handle_set_modes,
    "/intercept/send_captured":    handle_send_captured,
    "/intercept/delete_captured":  handle_delete_captured,
    "/intercept/captured_image":   handle_captured_image,
    "/intercept/all_captured":     handle_all_captured,
}

RAW_ROUTES = {}