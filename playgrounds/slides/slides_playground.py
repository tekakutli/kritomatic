"""Slides playground — entry point.

    python slides_playground.py

Grid-of-slots UI at http://127.0.0.1:<port>/ .  Each slot is one .kra
file's text-shape visualization (document outline + colored boxes for
every text shape found).  Scanning a directory replaces all slots;
Reload files re-reads shapes for existing slots (when files change on
disk).

No daemon, no Krita — just file I/O and SVG parsing.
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

from slides import slides_html, slides_server

from pgruntime.bootstrap import serve_playground


HTML_FILE    = "slides.html"
PORT         = slides_server.PLAYGROUND_PORT
OPEN_BROWSER = True

PLAYGROUND_ID   = slides_server.PLAYGROUND_ID
PLAYGROUND_NAME = slides_server.PLAYGROUND_NAME
LAYER_SLOTS     = slides_server.LAYER_SLOTS


def descriptor():
    return {
        "name":           PLAYGROUND_ID,
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    slides_html.render,
        "routes":         slides_server.ROUTES,
        "raw_routes":     slides_server.RAW_ROUTES,
        "module_sources": slides_html.module_sources(),
    }


def main():
    slides_server.autoload_state_if_present()

    serve_playground(
        playground_id    = PLAYGROUND_ID,
        playground_name  = PLAYGROUND_NAME,
        port             = PORT,
        html_render      = slides_html.render,
        module_sources   = slides_html.module_sources(),
        routes           = slides_server.ROUTES,
        raw_routes       = slides_server.RAW_ROUTES,
        layer_slots      = LAYER_SLOTS,
        port_verify      = True,
        watch_daemon     = False,
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        port_error_extra = (
            f"       Downstream consumers derive the URL from "
            f"pgruntime.ports.url_for(\"slides\", \"/state\")."
        ),
    )


if __name__ == "__main__":
    main()