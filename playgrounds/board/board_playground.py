"""
board_playground.py — lay the final image of every file the board
knows about on a single canvas.

    python board_playground.py     → writes board_playground.html and serves it

Boot, hub wiring, atexit, signals, and the pgkit serve loop are all
handled by `pgruntime.bootstrap.serve_playground`.  Board uses the
light path (no port verify, no daemon watch, no registration) — it's
a local editor with a `/generate-kra` handler, not a daemon state
host.

The SERVE toggle is preserved: `SERVE=False` renders the HTML file
and exits without starting a server (useful for `file://` debugging).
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

from board import board_html, board_server

from pgruntime.bootstrap import serve_playground


HTML_FILE    = "board_playground.html"
PORT         = board_server.PLAYGROUND_PORT
SERVE        = True
OPEN_BROWSER = True


def descriptor():
    """Return the run_all.py descriptor for this playground.

    `run_all.py` discovers playgrounds by importing
    `<name>/<name>_playground.py` and calling its `descriptor()`.
    Adding a new playground requires only creating the subpackage and
    exposing this function — run_all.py never needs to be edited.
    """
    return {
        "name":           "board",
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    board_html.render,
        "routes":         board_server.ROUTES,
        "raw_routes":     board_server.RAW_ROUTES,
        "module_sources": board_html.module_sources(),
    }


def main():
    if not SERVE:
        # Local file mode — render and exit, no server.
        html = board_html.render()
        with open(HTML_FILE, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"Wrote {HTML_FILE}")
        print(f"  open : file://{os.path.abspath(HTML_FILE)}")
        return

    serve_playground(
        playground_id    = "board",
        port             = PORT,
        html_render      = board_html.render,
        module_sources   = board_html.module_sources(),
        routes           = board_server.ROUTES,
        raw_routes       = board_server.RAW_ROUTES,
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        show_state_line  = False,
        on_ready         = lambda _p: print(
            "  interactions : drag a card to move it · drag a corner to resize ·\n"
            "                 hold Shift while resizing to keep the aspect ratio ·\n"
            "                 click to select · double-click to open/activate ·\n"
            "                 scroll to zoom · drag empty space to pan ·\n"
            "                 R refresh · G grid · F fit · O open all ·\n"
            "                 P project overlaps · H toggle panel"
        ),
    )


if __name__ == "__main__":
    main()