"""Outpaint HTML assembly and module manifest."""

from .pg_base        import PG_CSS, PG_PANEL_BODY
from .pg_tuning      import TUNING_JS
from .pg_state       import STATE_JS
from .pg_client      import CLIENT_JS
from .pg_view        import VIEW_JS
from .pg_view_image  import VIEW_IMAGE_JS
from .pg_viewer      import VIEWER_JS
from .pg_dispatch    import DISPATCH_JS
from .pg_panel       import PANEL_JS
from .pg_autosync    import AUTOSYNC_JS

from pgkit.html_shell  import page
from pgkit.modules     import pgkit_modules
from pgruntime.modules import pgruntime_modules
from pgruntime.html    import render_or_exit


_BOOT_JS = r"""
import { installShellControls } from "./pgkit/shell.js";
import { setRemoteDraw, setRemoteSelect, setRemoteDeselect }
  from "./pgkit/remote_client.js";
import { setPanelDraw } from "./pgkit/panel_core.js";
import { drawView } from "./pg_view.js";
import { resize, _setDraw } from "./pg_state.js";
import {
  installPanelBindings, layoutBootSync, onDrawComplete,
} from "./pg_panel.js";
import { startAutosync } from "./pg_autosync.js";
// Side-effect import: registers pan / zoom / viewer-drag / area-drag
// listeners on the canvas and window.
import "./pg_dispatch.js";

console.log("[outpaint boot] modules loaded");

function draw() {
  drawView();
  onDrawComplete();
}

try {
  _setDraw(draw);
  setPanelDraw(draw);
  setRemoteDraw(draw);
  setRemoteSelect(() => false);
  setRemoteDeselect(() => { draw(); });

  installShellControls();
  installPanelBindings();
  layoutBootSync();
  startAutosync();
  resize();
  console.log("[outpaint boot] BOOT COMPLETE");
} catch (e) {
  console.error("[outpaint boot] FAILED:", e);
  console.error(e && e.stack);
}
"""


_MODULE_SOURCES = {
    **pgkit_modules(),
    **pgruntime_modules(),
    "pg_tuning.js":     TUNING_JS,
    "pg_state.js":      STATE_JS,
    "pg_client.js":     CLIENT_JS,
    "pg_view.js":       VIEW_JS,
    "pg_view_image.js": VIEW_IMAGE_JS,
    "pg_viewer.js":     VIEWER_JS,
    "pg_dispatch.js":   DISPATCH_JS,
    "pg_panel.js":      PANEL_JS,
    "pg_autosync.js":   AUTOSYNC_JS,
    "_boot.js":         _BOOT_JS,
}

BOOT_MODULE = "_boot.js"


def module_sources():
    return dict(_MODULE_SOURCES)


# Single-shot render memo.  `render()` is called twice per spawn —
# once from outpaint_playground.main() (to write the initial file)
# and once inside pgkit.server.serve_nonblocking.  Both calls have
# identical inputs, so the output is deterministic and the second
# call is pure waste.  `_MODULE_SOURCES` is never mutated after
# module load; the page() inputs are all constants.  Safe to
# memoise for the process lifetime.
_render_cache = None


def render():
    global _render_cache
    if _render_cache is not None:
        return _render_cache
    _render_cache = render_or_exit(
        lambda: page(
            title          = "Outpaint",
            panel_title    = "Outpaint",
            panel_body     = PG_PANEL_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = PG_CSS,
            status_text    = "idle",
        ),
        label = "outpaint_html.py",
    )
    return _render_cache