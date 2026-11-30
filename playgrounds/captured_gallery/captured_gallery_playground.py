"""Captured Gallery — entry point.

    python captured_gallery_playground.py

Writes captured_gallery.html and starts a small HTTP server.

The gallery is a **read-only-plus-two-actions** viewer over the
interceptor's captured-image store.  It shows every capture from
every generation the interceptor has recorded, grouped by generation
with visual separation (bordered cards), and offers the same Send and
Delete buttons the interceptor's own captured grid offers.  Both
actions proxy through this gallery's server to the interceptor's
own handlers — the interceptor remains the single source of truth
for capture state.

The gallery does not require the interceptor to start — the poll loop
shows an "interceptor unreachable" banner and keeps polling, so the
gallery picks up the interceptor whenever it comes up.  It also does
not require the pgkit hub: it registers with the hub if one is
running (so `run_all.py` / the workbench see it), and works standalone
if not (pgkit's server auto-spawns a hub on first registration).

Port is fixed at `pgruntime.ports.PLAYGROUND_PORTS["captured_gallery"]`
(8786).  Add this playground to a `run_all.py` descriptor list to
launch it alongside the interceptor.
"""

import os
import sys

_HERE   = os.path.dirname(os.path.abspath(__file__))
_PARENT = os.path.dirname(_HERE)

try:
    sys.path.remove(_HERE)
except ValueError:
    pass
if _PARENT not in sys.path:
    sys.path.insert(0, _PARENT)

from captured_gallery import (
    captured_gallery_html,
    captured_gallery_server,
)

from pgruntime.ports import port_for
from pgkit.server    import serve as kit_serve


HTML_FILE    = "captured_gallery.html"
PORT         = port_for("captured_gallery")
OPEN_BROWSER = True


def descriptor():
    """Return the run_all.py descriptor for this playground.

    Mirrors the shape `interceptor_playground.descriptor()` returns.
    Include this playground in `run_all.py`'s launcher list to have
    it managed alongside the interceptor (with a group label of your
    choice — this descriptor is neutral on that).
    """
    return {
        "name":           "captured_gallery",
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    captured_gallery_html.render,
        "routes":         captured_gallery_server.ROUTES,
        "raw_routes":     {},
        "module_sources": captured_gallery_html.module_sources(),
    }


def main():
    html = captured_gallery_html.render()
    with open(HTML_FILE, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Wrote {HTML_FILE}")
    print(f"  routes   : "
          f"{', '.join(sorted(captured_gallery_server.ROUTES))}")
    print(f"  proxy    : {captured_gallery_server.INTERCEPTOR_BASE}")

    kit_serve(
        port           = PORT,
        open_browser   = OPEN_BROWSER,
        html_file      = HTML_FILE,
        routes         = captured_gallery_server.ROUTES,
        module_sources = captured_gallery_html.module_sources(),
        hub_name       = "captured_gallery",
    )


if __name__ == "__main__":
    main()