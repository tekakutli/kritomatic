"""Multimask HTML assembly and module manifest."""

from .pg_base           import PG_CSS, PG_PANEL_BODY
from .pg_tuning         import TUNING_JS
from .pg_state          import STATE_JS
from .pg_pixels         import PIXELS_JS
from .pg_areas          import AREAS_JS
from .pg_view_image     import VIEW_IMAGE_JS
from .pg_view           import VIEW_JS
from .pg_dispatch       import DISPATCH_JS
from .pg_client         import CLIENT_JS
from .pg_panel_fields   import PANEL_FIELDS_JS
from .pg_panel_lists    import PANEL_LISTS_JS
from .pg_panel_bindings import PANEL_BINDINGS_JS
from .pg_autosync       import AUTOSYNC_JS

from pgkit.html_shell  import page
from pgkit.modules     import pgkit_modules
from pgruntime.modules import pgruntime_modules
from pgruntime.html    import render_or_exit


_BOOT_JS = r"""
import { installShellControls } from "./pgkit/shell.js";
import {
  setRemoteDraw, setRemoteSelect, setRemoteDeselect,
} from "./pgkit/remote_client.js";
import { setPanelDraw } from "./pgkit/panel_core.js";
import {
  installPanelBindings, pgkitHandleSelect, multimaskBootSync,
} from "./pg_panel_bindings.js";
import { draw } from "./pg_dispatch.js";
import { drawView } from "./pg_view.js";
import { resize, _setDraw, _setDrawView } from "./pg_state.js";
import { syncAreaList } from "./pg_panel_lists.js";
import { syncPanelFields } from "./pg_panel_fields.js";
import { selectArea } from "./pg_areas.js";
import { startAutosync } from "./pg_autosync.js";

(async () => {
  console.log("[boot] modules loaded");
  try {
    _setDraw(draw);
    _setDrawView(drawView);
    setPanelDraw(draw);
    setRemoteDraw(draw);
    setRemoteSelect(pgkitHandleSelect);
    setRemoteDeselect(() => {
      selectArea(null);
      syncAreaList();
      syncPanelFields();
    });

    installShellControls();
    installPanelBindings();
    await multimaskBootSync();
    startAutosync();
    resize();
    console.log("[boot] BOOT COMPLETE");
  } catch (e) {
    console.error("[boot] FAILED:", e);
    console.error(e && e.stack);
  }
})();
"""


_MODULE_SOURCES = {
    **pgkit_modules(),
    **pgruntime_modules(),
    "pg_tuning.js":         TUNING_JS,
    "pg_state.js":          STATE_JS,
    "pg_pixels.js":         PIXELS_JS,
    "pg_areas.js":          AREAS_JS,
    "pg_view_image.js":     VIEW_IMAGE_JS,
    "pg_view.js":           VIEW_JS,
    "pg_dispatch.js":       DISPATCH_JS,
    "pg_client.js":         CLIENT_JS,
    "pg_panel_fields.js":   PANEL_FIELDS_JS,
    "pg_panel_lists.js":    PANEL_LISTS_JS,
    "pg_panel_bindings.js": PANEL_BINDINGS_JS,
    "pg_autosync.js":       AUTOSYNC_JS,
    "_boot.js":             _BOOT_JS,
}

BOOT_MODULE = "_boot.js"


def module_sources():
    return dict(_MODULE_SOURCES)


# Single-shot render memo.  `render()` is handed to
# `serve_playground` as the `html_render` callback; if that function
# invokes it both to write the initial `multimask.html` and to serve
# the first `/` request, the second call is pure waste — identical
# input (module-level `_MODULE_SOURCES`, static `PG_PANEL_BODY` /
# `PG_CSS`, constant `status_text`), identical output, and it costs
# a full parallel `js_check` pass.  js_check is parallelised now, so
# the absolute cost per call is small, but it's still ~20–50 ms of
# browser-idle time saved per spawn and removes a cold-cache 2–4 s
# spike on the first run of a fresh checkout.
#
# `render_or_exit` calls `sys.exit` on a `JsSyntaxError`, so it cannot
# return a partial result to cache — the cache is only populated on
# success.  If a future change ever makes any page() input dynamic
# (per-request status_text, hot-reload, etc.), clear `_render_cache`
# in the mutator, or drop the cache entirely.
_render_cache = None


def render():
    global _render_cache
    if _render_cache is not None:
        return _render_cache
    _render_cache = render_or_exit(
        lambda: page(
            title          = "Multimask",
            panel_title    = "Multimask",
            panel_body     = PG_PANEL_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = PG_CSS,
            status_text    = "idle",
        ),
        label = "multimask_html.py",
    )
    return _render_cache