"""Outpaint playground — entry point.

    python outpaint_playground.py

Writes outpaint.html, serves it at http://127.0.0.1:<port>/.  Boot,
port verification, registration, atexit, signals, and the daemon
watcher are all provided by `pgruntime.bootstrap.serve_playground`.

PORT RESOLUTION
===============
`PORT` is not hardcoded here.  The whole playground reads its port
from `pgruntime.ports.port_for("outpaint")`, wired through
`outpaint_server.PLAYGROUND_PORT`.

REGISTRATION
============
Registers with the daemon under id `outpaint` with:

  · one layer slot (`@thecanvas`)
  · eight param slots (four `OUTPAINT_*_PAD` computed fresh at
    generation time; `APIv2` and `OUTPAINT` forced to True;
    `denoise` and `OUTPAINT_DENOISE` hidden from the docker but
    not owned)
  · one control param (`DESTINATION`, select `"playground"` /
    `"krita"`, default `"playground"`)

All passed through to `serve_playground` via `layer_slots`,
`param_slots`, `control_params`.

EVENT BUS SUBSCRIBER
====================
`outpaint_server.start_event_bus_subscriber()` is invoked from
`on_ready(actual_port)` — after port verification, before register.
The subscriber reads the daemon's event stream (port 12347),
captures the latest `outpaint_result` in `_last_pasted`, and
exposes it via `/active_state`.  Started after port verification
so a misconfigured port fails loudly before we bind a daemon socket.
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

from outpaint import outpaint_html, outpaint_server

from pgruntime.bootstrap import serve_playground


HTML_FILE    = "outpaint.html"
PORT         = outpaint_server.PLAYGROUND_PORT
OPEN_BROWSER = True

PLAYGROUND_ID   = outpaint_server.PLAYGROUND_ID
PLAYGROUND_NAME = outpaint_server.PLAYGROUND_NAME
LAYER_SLOTS     = outpaint_server.LAYER_SLOTS
PARAM_SLOTS     = outpaint_server.PARAM_SLOTS
CONTROL_PARAMS  = outpaint_server.CONTROL_PARAMS


def descriptor():
    return {
        "name":           PLAYGROUND_ID,
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    outpaint_html.render,
        "routes":         outpaint_server.ROUTES,
        "raw_routes":     outpaint_server.RAW_ROUTES,
        "module_sources": outpaint_html.module_sources(),
    }


def main():
    serve_playground(
        playground_id    = PLAYGROUND_ID,
        playground_name  = PLAYGROUND_NAME,
        port             = PORT,
        html_render      = outpaint_html.render,
        module_sources   = outpaint_html.module_sources(),
        routes           = outpaint_server.ROUTES,
        raw_routes       = outpaint_server.RAW_ROUTES,
        layer_slots      = LAYER_SLOTS,
        param_slots      = PARAM_SLOTS,
        control_params   = CONTROL_PARAMS,
        port_verify      = True,
        watch_daemon     = True,
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        log_prefix       = "outpaint",
        on_ready         = lambda _port: outpaint_server.start_event_bus_subscriber(),
    )


if __name__ == "__main__":
    main()