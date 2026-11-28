"""Magi playground — entry point.

    python magi_playground.py

Writes magi.html, serves it at http://127.0.0.1:<port>/.  Boot,
port verification, registration, atexit, signals, and the daemon
watcher are all provided by `pgruntime.bootstrap.serve_playground`.

PORT RESOLUTION
===============
`PORT` is not hardcoded here.  The whole playground reads its port
from `pgruntime.ports.port_for("magi")`, wired through
`magi_server.PLAYGROUND_PORT`.

State shape (POST /state):

    {
      "op": "set",
      "state": {
        "character_bboxes":     [[x1,y1,x2,y2], ...],
        "reference_embeddings": [null | [768 floats], ...],
        "image_dims":           [W, H]
      }
    }

All bboxes are normalized [0,1] of image, in (x1,y1,x2,y2) order.
`reference_embeddings` length always matches `character_bboxes`.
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

from magi import magi_html, magi_server
from pgruntime.bootstrap import serve_playground


HTML_FILE    = "magi.html"
PORT         = magi_server.PLAYGROUND_PORT
OPEN_BROWSER = True

PLAYGROUND_ID   = magi_server.PLAYGROUND_ID
PLAYGROUND_NAME = magi_server.PLAYGROUND_NAME
LAYER_SLOTS     = magi_server.LAYER_SLOTS


def descriptor():
    return {
        "name":           PLAYGROUND_ID,
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    magi_html.render,
        "routes":         magi_server.ROUTES,
        "raw_routes":     magi_server.RAW_ROUTES,
        "module_sources": magi_html.module_sources(),
    }


def main():
    serve_playground(
        playground_id    = PLAYGROUND_ID,
        playground_name  = PLAYGROUND_NAME,
        port             = PORT,
        html_render      = magi_html.render,
        module_sources   = magi_html.module_sources(),
        routes           = magi_server.ROUTES,
        raw_routes       = magi_server.RAW_ROUTES,
        layer_slots      = LAYER_SLOTS,
        port_verify      = True,
        watch_daemon     = True,
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        port_error_extra = (
            f"       Downstream consumers derive the URL from "
            f"pgruntime.ports.url_for(\"magi\", \"/state\")."
        ),
    )


if __name__ == "__main__":
    main()