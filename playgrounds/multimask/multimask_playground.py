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

`port_verify=True` is passed so that if 8776 is taken, the playground
exits loudly instead of silently binding a different port.  This
matters now that the daemon registers multimask at the advertised
port: `MultiAreaConditioning` in the ComfyUI workflow derives its
`/state` URL from `pgruntime.ports.url_for("multimask", "/state")`,
and a wrong port means the node reads stale state.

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

REGISTRATION
============
Multimask registers with the daemon as `multimask` with one layer
slot `@thecanvas`.  This gives the user a Playgrounds row in the
docker, matching inpaint, outpaint, layout, and magi.  Multimask's
`@thecanvas` is independent of inpaint's and outpaint's — three
separate selectors, each set by the user via the docker's
Playground Input row.  Multimask's autosync reads only its own
slot; see `pg_autosync.py`'s module docstring.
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

PLAYGROUND_ID   = multimask_server.PLAYGROUND_ID
PLAYGROUND_NAME = multimask_server.PLAYGROUND_NAME
LAYER_SLOTS     = multimask_server.LAYER_SLOTS


def descriptor():
    return {
        "name":           PLAYGROUND_ID,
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
        playground_id    = PLAYGROUND_ID,
        playground_name  = PLAYGROUND_NAME,
        port             = PORT,
        html_render      = multimask_html.render,
        module_sources   = multimask_html.module_sources(),
        routes           = multimask_server.ROUTES,
        raw_routes       = multimask_server.RAW_ROUTES,
        layer_slots      = LAYER_SLOTS,
        port_verify      = True,
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        hub              = shared_hub,
        port_error_extra = (
            f"       The MultiAreaConditioning node in the ComfyUI "
            f"workflow derives its URL from pgruntime.ports."
            f"url_for(\"multimask\", \"/state\").  If this playground "
            f"runs on a different port, multimask areas will have NO "
            f"EFFECT."
        ),
    )


if __name__ == "__main__":
    main()