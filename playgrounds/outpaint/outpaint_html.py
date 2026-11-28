"""Outpaint HTML assembly and module manifest."""

import sys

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

from pgkit.html_shell import page
from pgkit.js_check   import JsSyntaxError
from pgkit.modules     import pgkit_modules
from pgruntime.modules import pgruntime_modules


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
// Side-effect import: registers pan / zoom / viewer-drag /
// viewer-resize listeners on the canvas and window.  Layout pulls
// this in transitively via pg_view_image.js (it imports the bbox
// drawing helpers); outpaint has no bbox layer, so we import it
// explicitly or the listeners never fire.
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
# and once inside pgkit.server.serve_nonblocking (via the
# `html_render` callback it was handed).  Both calls have identical
# inputs (module-level _MODULE_SOURCES, static PG_PANEL_BODY /
# PG_CSS, constant status_text), so the output is deterministic and
# the second call is pure waste.  js_check is parallelised now, so
# the absolute cost per call is small, but it's still ~20-50 ms of
# browser-idle time saved per spawn — and it removes a cold-cache
# 2-4 s spike on the very first run of a fresh checkout.
#
# _MODULE_SOURCES is never mutated after module load; the page()
# inputs are all constants.  Safe to memoise for the process
# lifetime.  If a future change ever makes any input dynamic
# (per-request status_text, hot-reload, etc.), clear _render_cache
# in the mutator, or drop the cache entirely.
_render_cache = None


def render():
    global _render_cache
    if _render_cache is not None:
        return _render_cache
    try:
        _render_cache = page(
            title          = "Outpaint",
            panel_title    = "Outpaint",
            panel_body     = PG_PANEL_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = PG_CSS,
            status_text    = "idle",
        )
        return _render_cache
    except JsSyntaxError as err:
        print(file=sys.stderr)
        print("=" * 60, file=sys.stderr)
        print(f"JS syntax error in {err.label}", file=sys.stderr)
        print(f"  {err.message}", file=sys.stderr)
        print("=" * 60, file=sys.stderr)
        sys.exit(1)