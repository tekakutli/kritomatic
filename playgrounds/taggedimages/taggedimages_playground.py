"""Tagged Images playground — entry point.

    python taggedimages_playground.py

Serves a grid-of-slots UI at http://127.0.0.1:<port>/ .

Each slot is one "tag": a name + an image loaded from the local
filesystem.  The `TaggedImageProvider` ComfyUI node picks a tag by
name and pulls that tag's image at execution time from
`/get_image_by_tag`.  The `TaggedImageSink` node pushes images under
tags from a workflow.

On startup, if a save file exists at
`<repo>/data/taggedimages/state.json`, its contents are loaded into
the server before the first HTTP request is served — the browser's
initial `/state` call and any workflow node that runs against the
playground both see the restored state automatically.  See
`taggedimages_server.autoload_state_if_present`.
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

from taggedimages import taggedimages_html, taggedimages_server

from pgruntime.bootstrap import serve_playground


HTML_FILE    = "taggedimages.html"
PORT         = taggedimages_server.PLAYGROUND_PORT
OPEN_BROWSER = True

PLAYGROUND_ID   = taggedimages_server.PLAYGROUND_ID
PLAYGROUND_NAME = taggedimages_server.PLAYGROUND_NAME
LAYER_SLOTS     = taggedimages_server.LAYER_SLOTS


def descriptor():
    return {
        "name":           PLAYGROUND_ID,
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    taggedimages_html.render,
        "routes":         taggedimages_server.ROUTES,
        "raw_routes":     taggedimages_server.RAW_ROUTES,
        "module_sources": taggedimages_html.module_sources(),
    }


def main():
    # Auto-load the saved state file BEFORE the HTTP server starts.
    # By the time any request lands — a browser tab's /state poll, a
    # ComfyUI node's /get_image_by_tag, or /set_image_by_tag from a
    # TaggedImageSink — the server already has the restored slots.
    #
    # No flag to disable this.  If the user wants an empty startup,
    # rename or delete the save file at
    # <repo>/data/taggedimages/state.json.
    taggedimages_server.autoload_state_if_present()

    serve_playground(
        playground_id    = PLAYGROUND_ID,
        playground_name  = PLAYGROUND_NAME,
        port             = PORT,
        html_render      = taggedimages_html.render,
        module_sources   = taggedimages_html.module_sources(),
        routes           = taggedimages_server.ROUTES,
        raw_routes       = taggedimages_server.RAW_ROUTES,
        layer_slots      = LAYER_SLOTS,
        port_verify      = True,
        watch_daemon     = False,
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        port_error_extra = (
            f"       Downstream consumers derive the URL from "
            f"pgruntime.ports.url_for(\"taggedimages\", \"/state\")."
        ),
    )


if __name__ == "__main__":
    main()