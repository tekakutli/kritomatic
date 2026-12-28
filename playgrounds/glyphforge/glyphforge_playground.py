"""
glyphforge_playground.py — lay every text shape Krita knows about on a
single canvas.

    python glyphforge_playground.py     → writes glyphforge.html and serves it

Boot, atexit, signals, and the pgkit serve loop are all handled by
`pgruntime.bootstrap.serve_playground` — same launcher rmbg uses.

STATE AUTOLOAD
==============
`glyphforge_server.autoload()` runs before the HTTP server starts, so
if a save file exists at `data/glyphforge/state.json`, its contents
are loaded into `_state` before the first request.  This matches
text_gen's `tgen_server.autoload()` pattern.
"""

import os
import socket
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_PLAYGROUNDS = os.path.dirname(_HERE)

try:
    sys.path.remove(_HERE)
except ValueError:
    pass
if _PLAYGROUNDS not in sys.path:
    sys.path.insert(0, _PLAYGROUNDS)

from glyphforge import glyphforge_html, glyphforge_server

from pgkit.remote_hub import Hub
from pgruntime.bootstrap import serve_playground


HTML_FILE    = "glyphforge.html"
OPEN_BROWSER = True

PORT            = glyphforge_server.PLAYGROUND_PORT
PLAYGROUND_ID   = glyphforge_server.PLAYGROUND_ID
PLAYGROUND_NAME = glyphforge_server.PLAYGROUND_NAME
LAYER_SLOTS     = glyphforge_server.LAYER_SLOTS
PARAM_SLOTS     = glyphforge_server.PARAM_SLOTS


def descriptor():
    return {
        "name":           PLAYGROUND_ID,
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    glyphforge_html.render,
        "routes":         glyphforge_server.ROUTES,
        "raw_routes":     {},
        "module_sources": glyphforge_html.module_sources(),
    }


def _probe_daemon():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(1.5)
        s.connect(("127.0.0.1", 12346))
        s.close()
        print("  \u2713 Kritomatic daemon reachable on 127.0.0.1:12346")
        return True
    except OSError as e:
        print(f"  \u2717 Kritomatic daemon NOT reachable: {e}")
        print(f"    - Is Krita running?")
        print(f"    - Is the Kritomatic Daemon plugin enabled?")
        return False


def main():
    glyphforge_server.autoload()

    shared_hub = Hub()

    def _on_ready(actual_port):
        _probe_daemon()

    serve_playground(
        playground_id   = PLAYGROUND_ID,
        playground_name = PLAYGROUND_NAME,
        port            = PORT,
        html_render     = glyphforge_html.render,
        module_sources  = glyphforge_html.module_sources(),
        routes          = glyphforge_server.ROUTES,
        raw_routes      = {},
        layer_slots     = LAYER_SLOTS,
        param_slots     = PARAM_SLOTS,
        port_verify     = False,
        watch_daemon    = False,
        open_browser    = OPEN_BROWSER,
        html_file       = HTML_FILE,
        log_prefix      = "glyphforge",
        hub             = shared_hub,
        on_ready        = _on_ready,
    )


if __name__ == "__main__":
    main()