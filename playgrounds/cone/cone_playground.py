"""
cone_playground.py — look at the inside of a cone.

    python cone_playground.py     → writes cone_playground.html and
                                    serves it (via serve_playground)

Boot, atexit, signals, and the pgkit serve loop are all handled by
`pgruntime.bootstrap.serve_playground`.  Cone uses the light path (no
port verify, no daemon watch, no registration) — it's a local editor
with a `/generate-kra` handler, not a daemon state host.

The SERVE toggle is preserved: `SERVE=False` renders the HTML file
and exits without starting a server.

sys.path setup
==============
Two directories must be importable:

  _PLAYGROUNDS         playgrounds/
                       → `from cone import cone_html, cone_kra`
                         resolves here.

  _SHARED_CABLE_ROOM   playgrounds/shared_cable_room/
                       → `cone/pg_state.py` does
                         `from playground_fonts import …`, and
                         `playground_fonts.py` lives here.

`_HERE` (this directory) is *removed* from sys.path so a stray
`import pg_base` cannot resolve to a sibling under a top-level name
— that would collide with every other playground's `pg_base` when
the shared-process launcher is used.
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_PLAYGROUNDS = os.path.dirname(_HERE)
_SHARED_CABLE_ROOM = os.path.join(_PLAYGROUNDS, "shared_cable_room")

try:
    sys.path.remove(_HERE)
except ValueError:
    pass
for _p in (_PLAYGROUNDS, _SHARED_CABLE_ROOM):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from cone import cone_html, cone_kra

from pgruntime.bootstrap import serve_playground
from pgruntime.ports import port_for


HTML_FILE    = "cone_playground.html"
PORT         = port_for("cone")
SERVE        = True
OPEN_BROWSER = True


def descriptor():
    """Return the run_all.py descriptor for this playground.

    Cone has no `<name>_server` module: the `/generate-kra` route is
    a single entry pointing at `cone_kra.generate`.  No raw routes.
    """
    return {
        "name":           "cone",
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    cone_html.render,
        "routes":         {"/generate-kra": cone_kra.generate},
        "raw_routes":     {},
        "module_sources": cone_html.module_sources(),
    }


def main():
    if not SERVE:
        # Local file mode — render and exit, no server.
        html = cone_html.render()
        with open(HTML_FILE, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"Wrote {HTML_FILE}")
        print(f"  open : file://{os.path.abspath(HTML_FILE)}")
        return

    serve_playground(
        playground_id    = "cone",
        port             = PORT,
        html_render      = cone_html.render,
        module_sources   = cone_html.module_sources(),
        routes           = {"/generate-kra": cone_kra.generate},
        raw_routes       = {},
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        show_state_line  = False,
        on_ready         = lambda actual_port: print(
            f"  band split   : cone (upper) + parameter space (lower)\n"
            f"  interactions : drag apex · scroll depth · "
            f"drag patches in either band · shift+click a patch to "
            f"drop a square · drag squares from either band · "
            f"H collapses the panel\n"
            f"  remote api   : ws://127.0.0.1:{actual_port}/remote"
        ),
    )


if __name__ == "__main__":
    main()