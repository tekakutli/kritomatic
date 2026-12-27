"""
tgen_playground.py — start the live text image designer.

    python tgen_playground.py

Boot, atexit, signals, and the pgkit serve loop are handled by
`pgruntime.bootstrap.serve_playground`.  State persistence routes are
served from `tgen_server.py` (9 routes); state autoloads from
`<repo>/data/text_gen/state.json` before the HTTP server starts.
"""

import os
import sys

_HERE        = os.path.dirname(os.path.abspath(__file__))
_PLAYGROUNDS = os.path.dirname(_HERE)

try:
    sys.path.remove(_HERE)
except ValueError:
    pass
if _PLAYGROUNDS not in sys.path:
    sys.path.insert(0, _PLAYGROUNDS)

from text_gen import tgen_html, tgen_server

from pgruntime.bootstrap import serve_playground
from pgruntime.ports     import port_for


HTML_FILE    = "text_gen.html"
PORT         = port_for("text_gen")
SERVE        = True
OPEN_BROWSER = True


def descriptor():
    return {
        "name":           "text_gen",
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    tgen_html.render,
        "routes":         tgen_server.ROUTES,
        "raw_routes":     tgen_server.RAW_ROUTES,
        "module_sources": tgen_html.module_sources(),
    }


def main():
    if not SERVE:
        html = tgen_html.render()
        with open(HTML_FILE, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"Wrote {HTML_FILE}")
        print(f"  open : file://{os.path.abspath(HTML_FILE)}")
        return

    tgen_server.autoload()

    serve_playground(
        playground_id    = "text_gen",
        port             = PORT,
        html_render      = tgen_html.render,
        module_sources   = tgen_html.module_sources(),
        routes           = tgen_server.ROUTES,
        raw_routes       = tgen_server.RAW_ROUTES,
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        show_state_line  = False,
        on_ready         = lambda _p: print(
            f"  state file   : data/text_gen/state.json\n"
            f"  interactions : wheel to zoom · drag to pan · F re-fits"
        ),
    )


if __name__ == "__main__":
    main()