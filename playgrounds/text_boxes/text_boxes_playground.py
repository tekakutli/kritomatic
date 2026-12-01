"""
text_boxes_playground.py — lay every text shape Krita knows about on a
single canvas.

    python text_boxes_playground.py     → writes text_boxes.html and serves it

Boot, atexit, signals, and the pgkit serve loop are all handled by
`pgruntime.bootstrap.serve_playground`.  Text_boxes uses the light
path (no port verify, no daemon watch, no registration) — it's a
local editor, not a daemon state host.

The SERVE toggle is preserved: `SERVE=False` renders the HTML file
and exits without starting a server (useful for `file://` debugging).

`_probe_daemon()` runs before either branch — a lightweight TCP probe
that prints a diagnostic if Krita isn't running.  It runs via
`on_ready` in SERVE=True mode so it lands after the routes print
(same ordering as the pre-port version).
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

from pgruntime.bootstrap import serve_playground


HTML_FILE    = "text_boxes.html"
PORT         = text_boxes_server.PLAYGROUND_PORT
SERVE        = True
OPEN_BROWSER = True


def descriptor():
    """Return the run_all.py descriptor for this playground.

    `text_boxes_server` exposes `ROUTES` only; there is no
    `RAW_ROUTES` because every text_boxes endpoint takes JSON.
    """
    return {
        "name":           "text_boxes",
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
    if not SERVE:
        # Local file mode — render, probe, exit.
        html = text_boxes_html.render()
        with open(HTML_FILE, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"Wrote {HTML_FILE}")
        print(f"  routes       : "
              f"{', '.join(text_boxes_server.ROUTES.keys())}")
        _probe_daemon()
        print(f"  open : file://{os.path.abspath(HTML_FILE)}")
        return

    serve_playground(
        playground_id    = "text_boxes",
        port             = PORT,
        html_render      = text_boxes_html.render,
        module_sources   = text_boxes_html.module_sources(),
        routes           = text_boxes_server.ROUTES,
        raw_routes       = {},
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        show_state_line  = False,
        on_ready         = lambda _p: _probe_daemon(),
    )


if __name__ == "__main__":
    main()