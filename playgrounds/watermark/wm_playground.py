"""
wm_playground.py — start the live watermark designer.

    python wm_playground.py

Boot, atexit, signals, and the pgkit serve loop are handled by
`pgruntime.bootstrap.serve_playground`.  State persistence routes are
served from `wm_server.py` (8 routes); state autoloads from
`<repo>/data/watermark/state.json` before the HTTP server starts.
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

from watermark import wm_html, wm_server

from pgruntime.bootstrap import serve_playground
from pgruntime.ports     import port_for


HTML_FILE    = "watermark.html"
PORT         = port_for("watermark")
SERVE        = True
OPEN_BROWSER = True


def descriptor():
    return {
        "name":           "watermark",
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    wm_html.render,
        "routes":         wm_server.ROUTES,
        "raw_routes":     wm_server.RAW_ROUTES,
        "module_sources": wm_html.module_sources(),
    }


def main():
    if not SERVE:
        html = wm_html.render()
        with open(HTML_FILE, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"Wrote {HTML_FILE}")
        print(f"  open : file://{os.path.abspath(HTML_FILE)}")
        return

    wm_server.autoload()

    serve_playground(
        playground_id    = "watermark",
        port             = PORT,
        html_render      = wm_html.render,
        module_sources   = wm_html.module_sources(),
        routes           = wm_server.ROUTES,
        raw_routes       = wm_server.RAW_ROUTES,
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        show_state_line  = False,
        on_ready         = lambda _p: print(
            f"  state file   : data/watermark/state.json\n"
            f"  interactions : wheel to zoom · drag to pan · "
            f"drag watermark chrome to reposition\n"
            f"  generate     : fills output path on server, runs batch via "
            f"Kritomatic daemon"
        ),
    )


if __name__ == "__main__":
    main()