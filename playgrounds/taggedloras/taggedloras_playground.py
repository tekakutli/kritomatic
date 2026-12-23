"""Tagged LoRAs playground — entry point.

    python taggedloras_playground.py

A grid of slots, each holding a newline-separated list of LoRA names
(one LoRA per line; blank lines and `#`-comment lines are ignored by
the parser on the ComfyUI node's side).  The `TaggedLoRAChain` node
reads a slot by tag and expands its names into a serial chain of
`LoraLoaderModelOnly` nodes in the workflow where the node is placed.

State machinery (state get/set, version, save/load, autoload,
missing-tag tracker) lives in `pgruntime.tagged_state.TaggedStateStore`.
On startup, if a save file exists at
`<repo>/data/taggedloras/state.json`, its contents are loaded into the
server before the first HTTP request is served.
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

from taggedloras import taggedloras_html, taggedloras_server

from pgruntime.bootstrap import serve_playground


HTML_FILE    = "taggedloras.html"
PORT         = taggedloras_server.PLAYGROUND_PORT
OPEN_BROWSER = True

PLAYGROUND_ID   = taggedloras_server.PLAYGROUND_ID
PLAYGROUND_NAME = taggedloras_server.PLAYGROUND_NAME
LAYER_SLOTS     = taggedloras_server.LAYER_SLOTS


def descriptor():
    return {
        "name":           PLAYGROUND_ID,
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    taggedloras_html.render,
        "routes":         taggedloras_server.ROUTES,
        "raw_routes":     taggedloras_server.RAW_ROUTES,
        "module_sources": taggedloras_html.module_sources(),
    }


def main():
    taggedloras_server.autoload_state_if_present()

    serve_playground(
        playground_id    = PLAYGROUND_ID,
        playground_name  = PLAYGROUND_NAME,
        port             = PORT,
        html_render      = taggedloras_html.render,
        module_sources   = taggedloras_html.module_sources(),
        routes           = taggedloras_server.ROUTES,
        raw_routes       = taggedloras_server.RAW_ROUTES,
        layer_slots      = LAYER_SLOTS,
        port_verify      = True,
        watch_daemon     = False,
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        port_error_extra = (
            f"       Downstream consumers derive the URL from "
            f"pgruntime.ports.url_for(\"taggedloras\", \"/state\")."
        ),
    )


if __name__ == "__main__":
    main()