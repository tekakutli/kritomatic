"""Layout playground — entry point.

    python layout_playground.py

Writes layout.html, serves it at http://127.0.0.1:<port>/.  Boot,
port verification, registration, atexit, signals, and the daemon
watcher are all provided by `pgruntime.bootstrap.serve_playground`.

PORT RESOLUTION
===============
`PORT` is not hardcoded here.  The whole playground reads its port
from `pgruntime.ports.port_for("layout")`, wired through
`layout_server.PLAYGROUND_PORT`.

State shape (POST /state):

    {
      "op": "set",
      "state": {
        "text_bboxes":          [[x1,y1,x2,y2], ...],
        "character_bboxes":     [[x1,y1,x2,y2], ...],
        "reference_embeddings": [null | [768 floats], ...],
        "image_dims":           [W, H],
        "viewer":               {"x","y","w","h","ratio"}
      }
    }

All bboxes are normalized [0,1] in (x1,y1,x2,y2) order.

drawatoon is a 512-px model.  `/generate` overrides
`EmptyLatentImage.width/.height` based on the viewer ratio; the
working size is `_LATENT_PRESET_512[ratio]`.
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

from layout import layout_html, layout_server

from pgruntime.bootstrap import serve_playground


HTML_FILE    = "layout.html"
PORT         = layout_server.PLAYGROUND_PORT
OPEN_BROWSER = True

PLAYGROUND_ID   = layout_server.PLAYGROUND_ID
PLAYGROUND_NAME = layout_server.PLAYGROUND_NAME
LAYER_SLOTS     = layout_server.LAYER_SLOTS


def descriptor():
    return {
        "name":           PLAYGROUND_ID,
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    layout_html.render,
        "routes":         layout_server.ROUTES,
        "raw_routes":     layout_server.RAW_ROUTES,
        "module_sources": layout_html.module_sources(),
    }


def main():
    serve_playground(
        playground_id    = PLAYGROUND_ID,
        playground_name  = PLAYGROUND_NAME,
        port             = PORT,
        html_render      = layout_html.render,
        module_sources   = layout_html.module_sources(),
        routes           = layout_server.ROUTES,
        raw_routes       = layout_server.RAW_ROUTES,
        layer_slots      = LAYER_SLOTS,
        port_verify      = True,
        watch_daemon     = True,
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        port_error_extra = (
            f"       The DrawatoonSetIP node in the ComfyUI workflow "
            f"derives its URL from pgruntime.ports.url_for(\"layout\", "
            f"\"/state\").  If this playground runs on a different "
            f"port, layout boxes will have NO EFFECT."
        ),
    )


if __name__ == "__main__":
    main()