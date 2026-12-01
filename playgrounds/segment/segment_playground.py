"""Segment playground — entry point.

    python segment_playground.py

Registers with the kritomatic daemon on boot under the id `"segment"`
with a single user-editable `@thesegment` layer slot.  Boot, port
verification, atexit, signals, and the daemon watcher are all provided
by `pgruntime.bootstrap.serve_playground`.

PORT RESOLUTION
===============
`PORT` is not hardcoded here.  Reads from
`pgruntime.ports.port_for("segment")` via
`segment_server.PLAYGROUND_PORT`.

SERVE FLAGS
===========
`port_verify=False` and `watch_daemon=False` preserve segment's
pre-port behaviour.  Downstream consumers derive segment's URL from
`pgruntime.ports.url_for("segment", "/state")` (a route segment does
not expose — the URL is informational, used by the docker's catalog
list).  Unlike magi/layout/controlnets, segment's original entry point
did not verify the bound port matched and did not exit on daemon
death; both flags stay off to keep behaviour byte-identical.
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

from segment import segment_html, segment_server
from pgruntime.bootstrap import serve_playground


HTML_FILE    = "segment.html"
PORT         = segment_server.PLAYGROUND_PORT
OPEN_BROWSER = True

PLAYGROUND_ID   = segment_server.PLAYGROUND_ID
PLAYGROUND_NAME = segment_server.PLAYGROUND_NAME
LAYER_SLOTS     = segment_server.LAYER_SLOTS


def descriptor():
    return {
        "name":           PLAYGROUND_ID,
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    segment_html.render,
        "routes":         segment_server.ROUTES,
        "raw_routes":     segment_server.RAW_ROUTES,
        "module_sources": segment_html.module_sources(),
    }


def main():
    serve_playground(
        playground_id    = PLAYGROUND_ID,
        playground_name  = PLAYGROUND_NAME,
        port             = PORT,
        html_render      = segment_html.render,
        module_sources   = segment_html.module_sources(),
        routes           = segment_server.ROUTES,
        raw_routes       = segment_server.RAW_ROUTES,
        layer_slots      = LAYER_SLOTS,
        port_verify      = False,
        watch_daemon     = False,
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        port_error_extra = (
            f"       Downstream consumers derive the URL from "
            f"pgruntime.ports.url_for(\"segment\", \"/state\")."
        ),
    )


if __name__ == "__main__":
    main()