"""Comfy Queue playground — entry point.

    python comfyqueue_playground.py

Live view of ComfyUI's queue and history with per-job cancellation,
bulk-cancel actions, and graph diffing between runs.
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

from comfyqueue import comfyqueue_html, comfyqueue_server
from pgruntime.bootstrap import serve_playground


HTML_FILE    = "comfyqueue.html"
PORT         = comfyqueue_server.PLAYGROUND_PORT
OPEN_BROWSER = True

PLAYGROUND_ID   = comfyqueue_server.PLAYGROUND_ID
PLAYGROUND_NAME = comfyqueue_server.PLAYGROUND_NAME
LAYER_SLOTS     = comfyqueue_server.LAYER_SLOTS


def descriptor():
    return {
        "name":           PLAYGROUND_ID,
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    comfyqueue_html.render,
        "routes":         comfyqueue_server.ROUTES,
        "raw_routes":     comfyqueue_server.RAW_ROUTES,
        "module_sources": comfyqueue_html.module_sources(),
    }


def main():
    serve_playground(
        playground_id    = PLAYGROUND_ID,
        playground_name  = PLAYGROUND_NAME,
        port             = PORT,
        html_render      = comfyqueue_html.render,
        module_sources   = comfyqueue_html.module_sources(),
        routes           = comfyqueue_server.ROUTES,
        raw_routes       = comfyqueue_server.RAW_ROUTES,
        layer_slots      = LAYER_SLOTS,
        port_verify      = True,
        watch_daemon     = False,
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
    )


if __name__ == "__main__":
    main()