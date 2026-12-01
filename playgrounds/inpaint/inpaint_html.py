"""Inpaint playground HTML assembly and module manifest.

MODULE MANIFEST
===============
Ordered from leaf to entry point.  `pgkit_modules()` supplies the
shared shell; `pgruntime_modules()` supplies the pgruntime JS bundle
(state_base, pan_zoom, chrome, panel_fields, daemon_client, etc.).

The inpaint playground has no interceptor, no rotation math, and no
generation payload.  `pg_sync.js` is the sole outbound-state module.

BOOT WIRING
===========
`_setDrawView(drawView)` is wired alongside `_setDraw(draw)`.  Pan /
zoom / context hover go through `_scheduleDrawView` (canvas-only
scheduler), matching magi, layout, controlnets, multimask, segment.
Without the wiring, pan and hover would go through `_scheduleDraw`
(full `draw()`) and rebuild the mask list + panel fields every frame.

The two-canvas split means `drawView()` (sig-dispatched per layer)
is the right entry point for pan/zoom — the image layer repaints
under the rotation transform, the overlay layer repaints only when
the context rect or chrome text actually changed.
"""

from  .pg_base import PG_CSS, PG_PANEL_BODY
from  .pg_tuning import TUNING_JS
from  .pg_state import STATE_JS
from  .pg_pixels import PIXELS_JS
from  .pg_masks import MASKS_JS
from  .pg_inpaint import INPAINT_JS
from  .pg_view import VIEW_JS
from  .pg_view_image import VIEW_IMAGE_JS
from  .pg_view_inpaint import VIEW_INPAINT_JS
from  .pg_dispatch import DISPATCH_JS
from  .pg_sync import SYNC_JS
from  .pg_comfy_client import COMFY_CLIENT_JS
from  .pg_krita_client import KRITA_CLIENT_JS
from  .pg_panel_fields import PANEL_FIELDS_JS
from  .pg_panel_lists import PANEL_LISTS_JS
from  .pg_panel_scrubs import PANEL_SCRUBS_JS
from  .pg_panel_bindings import PANEL_BINDINGS_JS
from  .pg_autosync import AUTOSYNC_JS

from pgkit.html_shell   import page
from pgkit.modules      import pgkit_modules
from pgruntime.modules  import pgruntime_modules
from pgruntime.html     import render_or_exit


_BOOT_JS = r"""
import "./pg_panel_scrubs.js";

import { installShellControls }             from "./pgkit/shell.js";
import {
  setRemoteDraw, setRemoteSelect, setRemoteDeselect, pgkitNotifyAll,
} from "./pgkit/remote_client.js";
import { setPanelDraw }                     from "./pgkit/panel_core.js";
import {
  installPanelBindings, pgkitHandleSelect, inpaintBootSync,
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
    board.selectedMaskIndices = [];
    syncMaskList();
    syncPanelFields();
  });

  installShellControls();     console.log("[boot] installShellControls");
  installPanelBindings();     console.log("[boot] installPanelBindings");
  inpaintBootSync();          console.log("[boot] inpaintBootSync");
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
    "pg_inpaint.js":          INPAINT_JS,
    "pg_view.js":             VIEW_JS,
    "pg_view_image.js":       VIEW_IMAGE_JS,
    "pg_view_inpaint.js":     VIEW_INPAINT_JS,
    "pg_dispatch.js":         DISPATCH_JS,
    "pg_sync.js":             SYNC_JS,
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


def render():
    return render_or_exit(
        lambda: page(
            title          = "Inpaint playground",
            panel_title    = "Inpaint",
            panel_body     = PG_PANEL_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = PG_CSS,
            status_text    = "idle",
        ),
        label = "inpaint_html.py",
    )