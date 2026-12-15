"""Workflows playground — entry point.

    python workflows_playground.py

Serves a live list of every ComfyUI workflow found in
`kritomatic_xremap/scripts/comfy_workflow_ui/` (UI-format source
workflows), with a Launch button per row that converts to API format
on demand and queues via ComfyUI's `/prompt` endpoint.

The list re-scans on a 2 s cadence (via mtime hashing of the
workflow directory) so newly-added or edited workflows appear without
reloading the tab.

Workflows that declare handles ({{handle_id}} tokens, per
comfy_handles.py) cannot be auto-queued — they need values for those
handles — and the Launch action reports the handle list instead of
failing silently.  Workflows with no handles go straight through:
convert → POST /prompt → prompt_id.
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

from workflows import workflows_html, workflows_server
from pgruntime.bootstrap import serve_playground


HTML_FILE    = "workflows.html"
PORT         = workflows_server.PLAYGROUND_PORT
OPEN_BROWSER = True

PLAYGROUND_ID   = workflows_server.PLAYGROUND_ID
PLAYGROUND_NAME = workflows_server.PLAYGROUND_NAME
LAYER_SLOTS     = workflows_server.LAYER_SLOTS


def descriptor():
    return {
        "name":           PLAYGROUND_ID,
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    workflows_html.render,
        "routes":         workflows_server.ROUTES,
        "raw_routes":     workflows_server.RAW_ROUTES,
        "module_sources": workflows_html.module_sources(),
    }


def main():
    serve_playground(
        playground_id    = PLAYGROUND_ID,
        playground_name  = PLAYGROUND_NAME,
        port             = PORT,
        html_render      = workflows_html.render,
        module_sources   = workflows_html.module_sources(),
        routes           = workflows_server.ROUTES,
        raw_routes       = workflows_server.RAW_ROUTES,
        layer_slots      = LAYER_SLOTS,
        port_verify      = True,
        watch_daemon     = False,
        open_browser     = OPEN_BROWSER,
        html_file        = HTML_FILE,
        port_error_extra = (
            f"       Downstream consumers derive the URL from "
            f"pgruntime.ports.url_for(\"workflows\", \"/list_workflows\")."
        ),
    )


if __name__ == "__main__":
    main()