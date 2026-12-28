"""KRA inspector playground — entry point.

    python kra_inspector_playground.py

Scans a directory for .kra / .krz files and lays out one card per file
in a grid, each card showing a small canvas preview of the file.

On startup, if a save file exists at
`<repo>/data/kra_inspector/state.json`, the saved directory is
autoloaded and rescanned before the HTTP server starts.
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

from kra_inspector import kra_inspector_html, kra_inspector_server

from pgruntime.bootstrap import serve_playground


HTML_FILE    = "kra_inspector.html"
PORT         = kra_inspector_server.PLAYGROUND_PORT
OPEN_BROWSER = True

PLAYGROUND_ID   = kra_inspector_server.PLAYGROUND_ID
PLAYGROUND_NAME = kra_inspector_server.PLAYGROUND_NAME
LAYER_SLOTS     = kra_inspector_server.LAYER_SLOTS


def descriptor():
    return {
        "name":           PLAYGROUND_ID,
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    kra_inspector_html.render,
        "routes":         kra_inspector_server.ROUTES,
        "raw_routes":     kra_inspector_server.RAW_ROUTES,
        "module_sources": kra_inspector_html.module_sources(),
    }


def main():
    kra_inspector_server.autoload()

    serve_playground(
        playground_id   = PLAYGROUND_ID,
        playground_name = PLAYGROUND_NAME,
        port            = PORT,
        html_render     = kra_inspector_html.render,
        module_sources  = kra_inspector_html.module_sources(),
        routes          = kra_inspector_server.ROUTES,
        raw_routes      = kra_inspector_server.RAW_ROUTES,
        layer_slots     = LAYER_SLOTS,
        port_verify     = True,
        watch_daemon    = False,
        open_browser    = OPEN_BROWSER,
        html_file       = HTML_FILE,
    )


if __name__ == "__main__":
    main()