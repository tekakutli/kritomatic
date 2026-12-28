"""Slides Casting playground — entry point.

    python slides_casting_playground.py

Clone of the slides playground with:
  · Fixed left sidebar layout — the panel is pinned to the left at
    360px; the rest of the page is an empty area on the right.
  · Source dropzone — drop a .kra or image, its canvas dimensions are
    read and drawn in the right-side area.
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

from slides_casting import slides_casting_html, slides_casting_server

from pgruntime.bootstrap import serve_playground


HTML_FILE    = "slides_casting.html"
PORT         = slides_casting_server.PLAYGROUND_PORT
OPEN_BROWSER = True

PLAYGROUND_ID   = slides_casting_server.PLAYGROUND_ID
PLAYGROUND_NAME = slides_casting_server.PLAYGROUND_NAME
LAYER_SLOTS     = slides_casting_server.LAYER_SLOTS


def descriptor():
    return {
        "name":           PLAYGROUND_ID,
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    slides_casting_html.render,
        "routes":         slides_casting_server.ROUTES,
        "raw_routes":     slides_casting_server.RAW_ROUTES,
        "module_sources": slides_casting_html.module_sources(),
    }


def main():
    serve_playground(
        playground_id    = PLAYGROUND_ID,
        playground_name  = PLAYGROUND_NAME,
        port             = PORT,
        html_render      = slides_casting_html.render,
        module_sources   = slides_casting_html.module_sources(),
        routes           = slides_casting_server.ROUTES,
        raw_routes       = slides_casting_server.RAW_ROUTES,
        layer_slots      = LAYER_SLOTS,
        port_verify      = True,
        watch_daemon     = False,
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        port_error_extra = (
            f"       Downstream consumers derive the URL from "
            f"pgruntime.ports.url_for(\"slides_casting\", \"/state\")."
        ),
    )


if __name__ == "__main__":
    main()