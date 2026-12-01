"""Inpaint playground — entry point.

    python inpaint_playground.py

Writes inpaint.html, serves `/modules/*` from the module manifest.
Boot, port verification (off — inpaint doesn't advertise a fixed
port to downstream consumers), registration, atexit, signals, and
the daemon watcher are all provided by
`pgruntime.bootstrap.serve_playground`.

PORT RESOLUTION
===============
`PORT` is not hardcoded here.  The whole playground reads its port
from `pgruntime.ports.port_for("inpaint")`, wired through
`inpaint_server.PLAYGROUND_PORT`.

CANVAS-PUSH WIRING
==================
Inpaint is the only playground that owns a daemon-owned `Hub` — the
`canvas.pushed` / `paste.applied` push channels from the daemon land
on this playground's `/remote` WebSocket and are forwarded to the
browser.  The `hub` kwarg on `serve_playground` lets the playground
pass a shared `Hub` to both `kit_serve` and `inpaint_server`'s
subscriber thread.

`on_ready` fires after the server binds (so the port is known) and
before the register loop starts.  It wires the shared hub into the
inpaint server and starts the canvas subscriber — the only
inpaint-specific piece of bootstrap, and it has to run between
`serve_nonblocking` and `register`.

PLAYGROUND IDENTITY
===================
`PLAYGROUND_ID`, `PLAYGROUND_NAME`, `PLAYGROUND_PORT`, and
`LAYER_SLOTS` live in `inpaint_server.py`, not here.  They are needed
by both this module (registration on boot, teardown on exit) and by
the server's own routes (`/version`, `/playground_reregister`).

This module re-imports them under the same local names for backward
compatibility with anything that reads them off
`inpaint_playground`:

    PORT            = inpaint_server.PLAYGROUND_PORT
    PLAYGROUND_ID   = inpaint_server.PLAYGROUND_ID
    PLAYGROUND_NAME = inpaint_server.PLAYGROUND_NAME
    LAYER_SLOTS     = inpaint_server.LAYER_SLOTS

Everything else (`HTML_FILE`, `OPEN_BROWSER`, the pgkit `Hub`
wiring) stays in this module because those are launch-time
concerns, not server-side state.
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_PLAYGROUNDS = os.path.dirname(_HERE)

try:
    sys.path.remove(_HERE)
except ValueError:
    pass
if _PLAYGROUNDS not in sys.path:
    sys.path.insert(0, _PLAYGROUNDS)

from inpaint import inpaint_html, inpaint_server

from pgkit.remote_hub import Hub
from pgruntime.bootstrap import serve_playground


HTML_FILE    = "inpaint.html"
OPEN_BROWSER = True

# Source of truth is `inpaint_server.py` — see the module docstring,
# PLAYGROUND IDENTITY.  Re-imported here under the same names so
# anything that historically imported them off this module keeps
# working.
PORT            = inpaint_server.PLAYGROUND_PORT
PLAYGROUND_ID   = inpaint_server.PLAYGROUND_ID
PLAYGROUND_NAME = inpaint_server.PLAYGROUND_NAME
LAYER_SLOTS     = inpaint_server.LAYER_SLOTS


def descriptor():
    """Return the run_all.py descriptor for this playground."""
    return {
        "name":           PLAYGROUND_ID,
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    inpaint_html.render,
        "routes":         inpaint_server.ROUTES,
        "raw_routes":     inpaint_server.RAW_ROUTES,
        "module_sources": inpaint_html.module_sources(),
    }


def main():
    shared_hub = Hub()

    def _on_ready(actual_port):
        # Wire the shared hub into the inpaint server, then start
        # the canvas subscriber.  Runs after serve_nonblocking has
        # bound the socket (so the port is known and the pgkit hub
        # registration is done) but before the register loop starts.
        inpaint_server.set_browser_hub(shared_hub)
        inpaint_server.start_canvas_subscriber()
        print(
            f"  comfyui  : http://{inpaint_server.COMFY_HOST}:"
            f"{inpaint_server.COMFY_PORT}",
            flush=True,
        )
        print(
            f"  workflow : dynamic \u2014 uses whatever the daemon "
            f"has loaded",
            flush=True,
        )

    serve_playground(
        playground_id   = PLAYGROUND_ID,
        playground_name = PLAYGROUND_NAME,
        port            = PORT,
        html_render     = inpaint_html.render,
        module_sources  = inpaint_html.module_sources(),
        routes          = inpaint_server.ROUTES,
        raw_routes      = inpaint_server.RAW_ROUTES,
        layer_slots     = LAYER_SLOTS,
        port_verify     = False,
        watch_daemon    = False,
        open_browser    = OPEN_BROWSER,
        html_file       = HTML_FILE,
        log_prefix      = "inpaint",
        hub             = shared_hub,
        on_ready        = _on_ready,
    )


if __name__ == "__main__":
    main()