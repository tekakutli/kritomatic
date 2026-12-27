"""
text_boxes_playground.py — lay every text shape Krita knows about on a
single canvas.

    python text_boxes_playground.py     → writes text_boxes.html and serves it

Boot, atexit, signals, and the pgkit serve loop are all handled by
`pgruntime.bootstrap.serve_playground` — same launcher rmbg uses.

PLAYGROUND IDENTITY
===================
`PLAYGROUND_ID`, `PLAYGROUND_NAME`, `PLAYGROUND_PORT`, `LAYER_SLOTS`,
and `PARAM_SLOTS` live in `text_boxes_server.py` so the server can
answer `/version`, `/params`, and `/playground_reregister` without
importing this module (avoids a cycle).  Re-imported here under the
same names for backward-compat with anything reading them off
`text_boxes_playground`.

HUB
===
text_boxes owns a `pgkit.remote_hub.Hub` — same pattern rmbg uses.
The daemon's `/remote` WebSocket events land on the hub; the hub is
forwarded to the browser so the remote panel stays in sync.  text_boxes
does not start a canvas subscriber (no canvas-push events), but it
still needs the hub for the remote-control channel.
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

from text_boxes import text_boxes_html, text_boxes_server

from pgkit.remote_hub import Hub
from pgruntime.bootstrap import serve_playground


HTML_FILE    = "text_boxes.html"
OPEN_BROWSER = True

PORT            = text_boxes_server.PLAYGROUND_PORT
PLAYGROUND_ID   = text_boxes_server.PLAYGROUND_ID
PLAYGROUND_NAME = text_boxes_server.PLAYGROUND_NAME
LAYER_SLOTS     = text_boxes_server.LAYER_SLOTS
PARAM_SLOTS     = text_boxes_server.PARAM_SLOTS


def descriptor():
    """Return the run_all.py descriptor for this playground."""
    return {
        "name":           PLAYGROUND_ID,
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    text_boxes_html.render,
        "routes":         text_boxes_server.ROUTES,
        "raw_routes":     {},
        "module_sources": text_boxes_html.module_sources(),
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
    shared_hub = Hub()

    def _on_ready(actual_port):
        _probe_daemon()

    serve_playground(
        playground_id   = PLAYGROUND_ID,
        playground_name = PLAYGROUND_NAME,
        port            = PORT,
        html_render     = text_boxes_html.render,
        module_sources  = text_boxes_html.module_sources(),
        routes          = text_boxes_server.ROUTES,
        raw_routes      = {},
        layer_slots     = LAYER_SLOTS,
        param_slots     = PARAM_SLOTS,
        port_verify     = False,
        watch_daemon    = False,
        open_browser    = OPEN_BROWSER,
        html_file       = HTML_FILE,
        log_prefix      = "text_boxes",
        hub             = shared_hub,
        on_ready        = _on_ready,
    )


if __name__ == "__main__":
    main()