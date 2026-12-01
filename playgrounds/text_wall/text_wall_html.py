"""
text_wall_html.py — assemble the text_wall playground's HTML page and
module manifest.

Entry point.  `render()` is the only public function; it asks pgkit's
`page()` to build the shell, passing the project's `_MODULE_SOURCES`
dict (one entry per JS file — kit's own modules plus every text_wall
module) and the name of the boot module.

`_boot.js` imports, in order:

    · "./pg_panel_scrubs.js"        (side effect: field registrations)
    · installShellControls          from pgkit/shell
    · setRemoteDraw/Select/Deselect from pgkit/remote_client
    · setPanelDraw                  from pgkit/panel_core
    · installPanelBindings,
      pgkitHandleSelect,
      textWallBootSync              from pg_panel_bindings
    · draw                          from pg_dispatch
    · resize, setAfterChange,
      pairState, _setDraw           from pg_core
    · syncPairList                  from pg_panel_lists

Then it wires five injected callbacks and the after-change hook
before boot.  `notifyChanged()` in pg_core calls that hook; all
lifecycle mutators route through it.

SYNTAX ERRORS
=============
`page()` runs `pgkit.js_check.check_js` on every module before
assembling HTML.  A syntax error — including the "missing export"
class of error that blanked the canvas before this fix — is reported
by `pgruntime.html.render_or_exit` in the standard shared format and
exits with status 1.  No HTML is written; no server starts.
"""

from  .pg_base           import TEXT_WALL_CSS, TEXT_WALL_PANEL_BODY
from  .pg_core           import CORE_JS
from  .pg_view_canvas    import CANVAS_VIEW_JS
from  .pg_view_segments  import SEGMENTS_VIEW_JS
from  .pg_scene          import SCENE_JS
from  .pg_export         import EXPORT_JS
from  .pg_kra            import KRA_JS
from  .pg_panel_fields   import TEXT_WALL_PANEL_FIELDS_JS
from  .pg_panel_lists    import TEXT_WALL_PANEL_LISTS_JS
from  .pg_panel_scrubs   import TEXT_WALL_PANEL_SCRUBS_JS
from  .pg_panel_bindings import TEXT_WALL_PANEL_BINDINGS_JS
from  .pg_dispatch       import DISPATCH_JS

from pgkit.html_shell  import page
from pgkit.modules     import pgkit_modules
from pgruntime.html    import render_or_exit


_BOOT_JS = r"""
// Side-effect imports (registers fields).
import "./pg_panel_scrubs.js";

import { installShellControls }             from "./pgkit/shell.js";
import {
  setRemoteDraw, setRemoteSelect, setRemoteDeselect,
  pgkitNotifyAll,
} from "./pgkit/remote_client.js";
import { setPanelDraw }                     from "./pgkit/panel_core.js";
import {
  installPanelBindings, pgkitHandleSelect, textWallBootSync,
} from "./pg_panel_bindings.js";
import { draw }                             from "./pg_dispatch.js";
import {
  resize, setAfterChange, pairState, _setDraw,
} from "./pg_core.js";
import { syncPairList }                     from "./pg_panel_lists.js";

console.log("[boot] modules loaded");

try {
  _setDraw(draw);                   console.log("[boot] _setDraw ok");
  setPanelDraw(draw);               console.log("[boot] setPanelDraw ok");
  setRemoteDraw(draw);              console.log("[boot] setRemoteDraw ok");
  setRemoteSelect(pgkitHandleSelect); console.log("[boot] setRemoteSelect ok");
  setRemoteDeselect(() => {
    pairState.selectedPair = -1;
    pairState.selectedSegment = null;
    syncPairList();
  });
  setAfterChange(() => {
    syncPairList();
    draw();
    pgkitNotifyAll();
  });                                console.log("[boot] setAfterChange ok");

  installShellControls();           console.log("[boot] installShellControls ok");
  installPanelBindings();           console.log("[boot] installPanelBindings ok");
  textWallBootSync();               console.log("[boot] textWallBootSync ok");
  resize();                         console.log("[boot] resize ok, BOOT COMPLETE");
} catch (e) {
  console.error("[boot] FAILED:", e);
  console.error(e && e.stack);
}
"""


_MODULE_SOURCES = {
    **pgkit_modules(),
    "pg_core.js":             CORE_JS,
    "pg_view_canvas.js":      CANVAS_VIEW_JS,
    "pg_view_segments.js":    SEGMENTS_VIEW_JS,
    "pg_scene.js":            SCENE_JS,
    "pg_export.js":           EXPORT_JS,
    "pg_kra.js":              KRA_JS,
    "pg_panel_fields.js":     TEXT_WALL_PANEL_FIELDS_JS,
    "pg_panel_lists.js":      TEXT_WALL_PANEL_LISTS_JS,
    "pg_panel_scrubs.js":     TEXT_WALL_PANEL_SCRUBS_JS,
    "pg_panel_bindings.js":   TEXT_WALL_PANEL_BINDINGS_JS,
    "pg_dispatch.js":         DISPATCH_JS,
    "_boot.js":               _BOOT_JS,
}

BOOT_MODULE = "_boot.js"


def module_sources():
    return dict(_MODULE_SOURCES)


def render():
    return render_or_exit(
        lambda: page(
            title          = "Text wall — viewer",
            panel_title    = "Text wall",
            panel_body     = TEXT_WALL_PANEL_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = TEXT_WALL_CSS,
            status_text    = "drag pairs &middot; drag segment edges below",
        ),
        label = "text_wall_html.py",
    )