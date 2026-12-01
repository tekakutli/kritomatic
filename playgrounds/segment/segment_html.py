"""Segment playground HTML assembly and module manifest.

The module list is ordered from leaf to entry point.  `pgkit_modules()`
supplies the shared shell.  Every other module is a Python-side string
constant (the `_JS` suffix) imported from its own Python file.

`render_or_exit` wraps `page()` for clean exit on JS syntax errors.
`render()` memoises the successful result for the process lifetime —
`serve_playground` calls the renderer twice per spawn (once to write
the initial `.html` file, once inside `serve_nonblocking`), both with
identical inputs, and the second call is pure waste (js_check is
parallelised but still ~20-50 ms of browser-idle time saved per spawn).
Every playground's html module in this package caches the same way.

`_setDraw` and `_setDrawView` are wired at boot alongside
`setPanelDraw` / `setRemoteDraw`.  `startAutosync()` begins polling
the daemon for `@thesegment` spec changes and batch-end canvas
updates.  See `pg_autosync.js`'s docstring.
"""

from  .pg_base import PG_CSS, PG_PANEL_BODY
from  .pg_tuning import TUNING_JS
from  .pg_state import STATE_JS
from  .pg_pixels import PIXELS_JS
from  .pg_masks import MASKS_JS
from  .pg_region import REGION_JS
from  .pg_oplog import OPLOG_JS
from  .pg_composite import COMPOSITE_JS
from  .pg_view import VIEW_JS
from  .pg_view_image import VIEW_IMAGE_JS
from  .pg_view_points import VIEW_POINTS_JS
from  .pg_view_region import VIEW_REGION_JS
from  .pg_view_brush import VIEW_BRUSH_JS
from  .pg_dispatch import DISPATCH_JS
from  .pg_comfy_client import COMFY_CLIENT_JS
from  .pg_krita_client import KRITA_CLIENT_JS
from  .pg_panel_fields import PANEL_FIELDS_JS
from  .pg_panel_lists import PANEL_LISTS_JS
from  .pg_panel_scrubs import PANEL_SCRUBS_JS
from  .pg_panel_bindings import PANEL_BINDINGS_JS
from  .pg_autosync import AUTOSYNC_JS

from pgkit.html_shell  import page
from pgkit.modules     import pgkit_modules
from pgruntime.modules import pgruntime_modules
from pgruntime.html    import render_or_exit


_BOOT_JS = r"""
import "./pg_panel_scrubs.js";

import { installShellControls }             from "./pgkit/shell.js";
import {
  setRemoteDraw, setRemoteSelect, setRemoteDeselect, pgkitNotifyAll,
} from "./pgkit/remote_client.js";
import { setPanelDraw }                     from "./pgkit/panel_core.js";
import {
  installPanelBindings, pgkitHandleSelect, segmentBootSync,
} from "./pg_panel_bindings.js";
import { draw }                             from "./pg_dispatch.js";
import { drawView }                         from "./pg_view.js";
import {
  board, resize, _setDraw, _setDrawView,
} from "./pg_state.js";
import { syncMaskList }                     from "./pg_panel_lists.js";
import { syncPanelFields }                  from "./pg_panel_fields.js";
import { startAutosync }                    from "./pg_autosync.js";

console.log("[boot] modules loaded");

try {
  _setDraw(draw);                     console.log("[boot] _setDraw");
  _setDrawView(drawView);             console.log("[boot] _setDrawView");
  setPanelDraw(draw);                 console.log("[boot] setPanelDraw");
  setRemoteDraw(draw);                console.log("[boot] setRemoteDraw");
  setRemoteSelect(pgkitHandleSelect); console.log("[boot] setRemoteSelect");
  setRemoteDeselect(() => {
    board.selectedMaskIdx = -1;
    syncMaskList();
    syncPanelFields();
  });

  installShellControls();     console.log("[boot] installShellControls");
  installPanelBindings();     console.log("[boot] installPanelBindings");
  segmentBootSync();          console.log("[boot] segmentBootSync");
  startAutosync();            console.log("[boot] startAutosync");
  resize();                   console.log("[boot] BOOT COMPLETE");
} catch (e) {
  console.error("[boot] FAILED:", e);
  console.error(e && e.stack);
}
"""


_MODULE_SOURCES = {
    **pgkit_modules(),
    **pgruntime_modules(),
    "pg_tuning.js":           TUNING_JS,
    "pg_state.js":            STATE_JS,
    "pg_pixels.js":           PIXELS_JS,
    "pg_masks.js":            MASKS_JS,
    "pg_region.js":           REGION_JS,
    "pg_oplog.js":            OPLOG_JS,
    "pg_composite.js":        COMPOSITE_JS,
    "pg_view.js":             VIEW_JS,
    "pg_view_image.js":       VIEW_IMAGE_JS,
    "pg_view_points.js":      VIEW_POINTS_JS,
    "pg_view_region.js":      VIEW_REGION_JS,
    "pg_view_brush.js":       VIEW_BRUSH_JS,
    "pg_dispatch.js":         DISPATCH_JS,
    "pg_comfy_client.js":     COMFY_CLIENT_JS,
    "pg_krita_client.js":     KRITA_CLIENT_JS,
    "pg_panel_fields.js":     PANEL_FIELDS_JS,
    "pg_panel_lists.js":      PANEL_LISTS_JS,
    "pg_panel_scrubs.js":     PANEL_SCRUBS_JS,
    "pg_panel_bindings.js":   PANEL_BINDINGS_JS,
    "pg_autosync.js":         AUTOSYNC_JS,
    "_boot.js":               _BOOT_JS,
}

BOOT_MODULE = "_boot.js"


def module_sources():
    return dict(_MODULE_SOURCES)


# Single-shot render memo.  `serve_playground` calls `html_render()`
# twice per spawn — once to write the initial file, once inside
# `pgkit.server.serve_nonblocking`.  Both calls have identical inputs
# (module-level `_MODULE_SOURCES`; static `PG_PANEL_BODY` / `PG_CSS`;
# constant `status_text`), so the output is deterministic.  Caching
# skips the second `page()` render, which pays a full js_check pass
# (~20-50 ms wall, more on cold cache).  Every playground's html
# module in this package uses the same cache.  The cache is only
# populated on success — `render_or_exit` calls sys.exit on
# JsSyntaxError, so a fixed file works on the next spawn.  If any
# page() input ever becomes dynamic (per-request status_text, hot-
# reload), clear `_render_cache` at the mutator, or drop the cache
# entirely.
_render_cache = None


def render():
    global _render_cache
    if _render_cache is not None:
        return _render_cache
    _render_cache = render_or_exit(
        lambda: page(
            title          = "Segment — SAM3 detection, SAM2 refinement",
            panel_title    = "Segment",
            panel_body     = PG_PANEL_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = PG_CSS,
            status_text    = "waiting for @thesegment",
        ),
        label = "segment_html.py",
    )
    return _render_cache