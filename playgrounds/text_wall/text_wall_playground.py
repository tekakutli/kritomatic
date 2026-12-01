"""
text_wall_playground.py — pairs of parallel lines with 1D segment
layouts.

    python text_wall_playground.py

Boot, atexit, signals, and the pgkit serve loop are all handled by
`pgruntime.bootstrap.serve_playground`.  Text_wall uses the light
path (no port verify, no daemon watch, no registration) — it's a
local editor with a `/generate-kra` handler, not a daemon state
host.

The SERVE toggle is preserved: `SERVE=False` renders the HTML file
and exits without starting a server.
"""

import os
import sys

_HERE   = os.path.dirname(os.path.abspath(__file__))
_PLAYGROUNDS = os.path.dirname(_HERE)

try:
    sys.path.remove(_HERE)
except ValueError:
    pass
if _PLAYGROUNDS not in sys.path:
    sys.path.insert(0, _PLAYGROUNDS)

from text_wall import text_wall_html, text_wall_kra

from pgruntime.bootstrap import serve_playground


HTML_FILE    = "text_wall_playground.html"
PORT         = text_wall_html.PORT if hasattr(text_wall_html, "PORT") else None
SERVE        = True
OPEN_BROWSER = True

# Port comes from the shared registry.  text_wall has no
# `*_server.py` — its only route is `/generate-kra`, inline below.
from pgruntime.ports import port_for
PORT = port_for("text_wall")


def descriptor():
    """Return the run_all.py descriptor for this playground.

    Like cone, text_wall has no `<name>_server` module: the
    `/generate-kra` route is a single entry pointing at
    `text_wall_kra.generate`.  No raw routes.
    """
    return {
        "name":           "text_wall",
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    text_wall_html.render,
        "routes":         {"/generate-kra": text_wall_kra.generate},
        "raw_routes":     {},
        "module_sources": text_wall_html.module_sources(),
    }


def main():
    if not SERVE:
        # Local file mode — render and exit, no server.
        html = text_wall_html.render()
        with open(HTML_FILE, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"Wrote {HTML_FILE}")
        print(f"  open : file://{os.path.abspath(HTML_FILE)}")
        return

    serve_playground(
        playground_id    = "text_wall",
        port             = PORT,
        html_render      = text_wall_html.render,
        module_sources   = text_wall_html.module_sources(),
        routes           = {"/generate-kra": text_wall_kra.generate},
        raw_routes       = {},
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        show_state_line  = False,
        on_ready         = lambda actual_port: print(
            f"  band split   : canvas (upper) + segment view (lower)\n"
            f"  interactions : drag pairs in the canvas · drag segment "
            f"edges or bodies in the segment view · H collapses the panel\n"
            f"  remote api   : ws://127.0.0.1:{actual_port}/remote"
        ),
    )


if __name__ == "__main__":
    main()