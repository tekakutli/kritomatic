"""Multimask playground — entry point.

    python multimask_playground.py

Writes multimask.html, serves it at http://127.0.0.1:<port>/.  Boot,
hub wiring, atexit, signals, and the pgkit serve loop are all handled
by `pgruntime.bootstrap.serve_playground`.

PORT RESOLUTION
===============
`PORT` is not hardcoded here.  The whole playground reads its port
from `pgruntime.ports.port_for("multimask")`, wired through
`multimask_server.PLAYGROUND_PORT`.

CANVAS-PUSH WIRING
==================
The `pgkit.remote_hub.Hub` and the canvas-push subscriber are wired
here, before `serve_playground` runs:

    shared_hub = Hub()
    multimask_server.set_browser_hub(shared_hub)
    multimask_server.start_canvas_subscriber()

Then `serve_playground(hub=shared_hub, ...)` passes the same hub to
`serve(...)`, so the `/remote` WebSocket endpoint uses it.  After
inpaint pastes into Krita, multimask's canvas updates within
~20-90 ms (via `paste.applied` composite) and then swaps to the
authoritative `canvas.pushed` composite ~200 ms later, without
polling.

Multimask does not register itself with the daemon's playground
registry — inpaint is the sole owner of `@thecanvas` and multimask
is a read-only consumer of inpaint's selector.  Consequently no
`layer_slots` / `param_slots` / `control_params` are passed to
`serve_playground`, and the daemon's registry sweep never touches
multimask.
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

from multimask import multimask_html, multimask_server

from pgkit.remote_hub import Hub
from pgruntime.bootstrap import serve_playground


HTML_FILE    = "multimask.html"
PORT         = multimask_server.PLAYGROUND_PORT
OPEN_BROWSER = True


def descriptor():
    return {
        "name":           "multimask",
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    multimask_html.render,
        "routes":         multimask_server.ROUTES,
        "raw_routes":     multimask_server.RAW_ROUTES,
        "module_sources": multimask_html.module_sources(),
    }


def main():
    # Canvas-push wiring — hub must be created before serve_playground
    # so the subscriber thread and the WS endpoint share it.
    shared_hub = Hub()
    multimask_server.set_browser_hub(shared_hub)
    multimask_server.start_canvas_subscriber()

    serve_playground(
        playground_id   = "multimask",
        port            = PORT,
        html_render     = multimask_html.render,
        module_sources  = multimask_html.module_sources(),
        routes          = multimask_server.ROUTES,
        raw_routes      = multimask_server.RAW_ROUTES,
        open_browser    = OPEN_BROWSER,
        html_file       = HTML_FILE,
        hub             = shared_hub,
    )


if __name__ == "__main__":
    main()