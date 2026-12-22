"""Tagged Texts playground — entry point.

    python taggedtexts_playground.py

Serves a grid-of-slots UI at http://127.0.0.1:<port>/ .

Each slot is one "tag": a name + a text string.  `TaggedTextProvider`
pulls the text registered under a tag at execution time via
`/get_text_by_tag`.  `TaggedTextSink` pushes a STRING under a tag via
`/set_text_by_tag`.

On startup, if a save file exists at
`<repo>/data/taggedtexts/state.json`, its contents are loaded into
the server before the first HTTP request is served — the browser's
initial `/state` call and any workflow node both see the restored
state automatically.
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

from taggedtexts import taggedtexts_html, taggedtexts_server

from pgruntime.bootstrap import serve_playground


HTML_FILE    = "taggedtexts.html"
PORT         = taggedtexts_server.PLAYGROUND_PORT
OPEN_BROWSER = True

PLAYGROUND_ID   = taggedtexts_server.PLAYGROUND_ID
PLAYGROUND_NAME = taggedtexts_server.PLAYGROUND_NAME
LAYER_SLOTS     = taggedtexts_server.LAYER_SLOTS


def descriptor():
    return {
        "name":           PLAYGROUND_ID,
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    taggedtexts_html.render,
        "routes":         taggedtexts_server.ROUTES,
        "raw_routes":     taggedtexts_server.RAW_ROUTES,
        "module_sources": taggedtexts_html.module_sources(),
    }


def main():
    # Auto-load the saved state file BEFORE the HTTP server starts.
    # By the time any request lands — a browser tab's /state poll, a
    # ComfyUI node's /get_text_by_tag, or /set_text_by_tag from a
    # TaggedTextSink — the server already has the restored slots.
    taggedtexts_server.autoload_state_if_present()

    serve_playground(
        playground_id    = PLAYGROUND_ID,
        playground_name  = PLAYGROUND_NAME,
        port             = PORT,
        html_render      = taggedtexts_html.render,
        module_sources   = taggedtexts_html.module_sources(),
        routes           = taggedtexts_server.ROUTES,
        raw_routes       = taggedtexts_server.RAW_ROUTES,
        layer_slots      = LAYER_SLOTS,
        port_verify      = True,
        watch_daemon     = False,
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        port_error_extra = (
            f"       Downstream consumers derive the URL from "
            f"pgruntime.ports.url_for(\"taggedtexts\", \"/state\")."
        ),
    )


if __name__ == "__main__":
    main()