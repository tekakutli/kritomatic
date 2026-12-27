"""
pattern_gen_playground.py — start the live pattern designer.

    python pattern_gen_playground.py

Boot, atexit, signals, and the pgkit serve loop are handled by
`pgruntime.bootstrap.serve_playground`.  State persistence routes are
served from `pattern_gen_server.py` (7 routes); state autoloads from
`<repo>/data/pattern_gen/state.json` before the HTTP server starts.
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

from pattern_gen import pattern_gen_html, pattern_gen_server

from pgruntime.bootstrap import serve_playground
from pgruntime.ports     import port_for


HTML_FILE    = "pattern_gen.html"
PORT         = port_for("pattern_gen")
SERVE        = True
OPEN_BROWSER = True


def descriptor():
    return {
        "name":           "pattern_gen",
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    pattern_gen_html.render,
        "routes":         pattern_gen_server.ROUTES,
        "raw_routes":     pattern_gen_server.RAW_ROUTES,
        "module_sources": pattern_gen_html.module_sources(),
    }


def main():
    if not SERVE:
        html = pattern_gen_html.render()
        with open(HTML_FILE, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"Wrote {HTML_FILE}")
        print(f"  open : file://{os.path.abspath(HTML_FILE)}")
        return

    # Autoload saved state before the first HTTP request is served.
    pattern_gen_server.autoload()

    serve_playground(
        playground_id    = "pattern_gen",
        port             = PORT,
        html_render      = pattern_gen_html.render,
        module_sources   = pattern_gen_html.module_sources(),
        routes           = pattern_gen_server.ROUTES,
        raw_routes       = pattern_gen_server.RAW_ROUTES,
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        show_state_line  = False,
        on_ready         = lambda _p: print(
            f"  modes        : single · pair · variations · interleaved\n"
            f"  state file   : data/pattern_gen/state.json\n"
            f"  interactions : wheel to zoom · drag to pan · F re-fits"
        ),
    )


if __name__ == "__main__":
    main()