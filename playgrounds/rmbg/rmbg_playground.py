"""rmbg playground — entry point.

    python rmbg_playground.py

Boot, HTML write, registration, atexit, signals, and the daemon
watcher are all provided by `pgruntime.bootstrap.serve_playground` —
same launcher inpaint uses.

CANVAS-PUSH WIRING
==================
rmbg, like inpaint, owns a `pgkit.remote_hub.Hub` so the daemon's
`canvas.pushed` / `paste.applied` events land on its `/remote`
WebSocket and are forwarded to the browser.  The `on_ready`
callback fires after the server binds (so the port is known and
pgkit hub registration is done), and before the register loop
starts — that's where we wire the hub into `rmbg_server` and start
the canvas subscriber.

PLAYGROUND IDENTITY
===================
`PLAYGROUND_ID`, `PLAYGROUND_NAME`, `PLAYGROUND_PORT`,
`LAYER_SLOTS`, and `PARAM_SLOTS` live in `rmbg_server.py` so the
server can answer `/version`, `/params`, and
`/playground_reregister` without importing this module (avoids a
cycle).  Re-imported here under the same names for backward-compat
with anything reading them off `rmbg_playground`."""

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

from rmbg import rmbg_html, rmbg_server

from pgkit.remote_hub import Hub
from pgruntime.bootstrap import serve_playground


HTML_FILE    = "rmbg.html"
OPEN_BROWSER = True

PORT            = rmbg_server.PLAYGROUND_PORT
PLAYGROUND_ID   = rmbg_server.PLAYGROUND_ID
PLAYGROUND_NAME = rmbg_server.PLAYGROUND_NAME
LAYER_SLOTS     = rmbg_server.LAYER_SLOTS
PARAM_SLOTS     = rmbg_server.PARAM_SLOTS


def descriptor():
    return {
        "name":           PLAYGROUND_ID,
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    rmbg_html.render,
        "routes":         rmbg_server.ROUTES,
        "raw_routes":     rmbg_server.RAW_ROUTES,
        "module_sources": rmbg_html.module_sources(),
    }


def main():
    shared_hub = Hub()

    def _on_ready(actual_port):
        rmbg_server.set_browser_hub(shared_hub)
        rmbg_server.start_canvas_subscriber()
        print(
            f"  comfyui  : http://{rmbg_server.COMFY_HOST}:"
            f"{rmbg_server.COMFY_PORT}",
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
        html_render     = rmbg_html.render,
        module_sources  = rmbg_html.module_sources(),
        routes          = rmbg_server.ROUTES,
        raw_routes      = rmbg_server.RAW_ROUTES,
        layer_slots     = LAYER_SLOTS,
        param_slots     = PARAM_SLOTS,
        port_verify     = False,
        watch_daemon    = False,
        open_browser    = OPEN_BROWSER,
        html_file       = HTML_FILE,
        log_prefix      = "rmbg",
        hub             = shared_hub,
        on_ready        = _on_ready,
    )


if __name__ == "__main__":
    main()