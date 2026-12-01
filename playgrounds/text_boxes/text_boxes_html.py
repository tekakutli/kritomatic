"""
text_boxes_html.py — assemble text_boxes's HTML page and module
manifest.

Entry point.  `render()` is the only public function; it asks
pgkit's `page()` to build the shell, passing the project's
`_MODULE_SOURCES` dict (one entry per JS file — kit's own modules
plus every text_boxes module) and the name of the boot module.

`_boot.js` imports, in order:

    · "./tbox_panel_scrubs.js"          (side effect: field registrations)
    · installShellControls              from pgkit/shell
    · setRemoteDraw/Select/Deselect     from pgkit/remote_client
    · setPanelDraw                      from pgkit/panel_core
    · installEditorBindings,
      _syncEditor, syncPanelSliders     from tbox_panel_fields
    · installPanelBindings,
      pgkitHandleSelect, pgkitBootSync  from tbox_panel_bindings
    · draw                              from tbox_dispatch
    · board, resize, _setDraw           from tbox_core
    · syncItemList                      from tbox_panel_lists

SYNTAX ERRORS
=============
`page()` runs `pgkit.js_check.check_js` on every module before
assembling HTML.  A syntax error — including the "missing export"
class of error that blanked the canvas before this fix — is reported
by `pgruntime.html.render_or_exit` in the standard shared format and
exits with status 1.  No HTML is written; no server starts.
"""

from  .tbox_base           import TEXT_BOXES_CSS, TEXT_BOXES_PANEL_BODY
from  .tbox_core           import CORE_JS
from  .tbox_view           import VIEW_JS
from  .tbox_krita          import KRITA_JS
from  .tbox_panel_fields   import TEXT_BOXES_PANEL_FIELDS_JS
from  .tbox_panel_lists    import TEXT_BOXES_PANEL_LISTS_JS
from  .tbox_panel_scrubs   import TEXT_BOXES_PANEL_SCRUBS_JS
from  .tbox_panel_bindings import TEXT_BOXES_PANEL_BINDINGS_JS
from  .tbox_scene          import SCENE_JS
from  .tbox_dispatch       import DISPATCH_JS

from pgkit.html_shell  import page
from pgkit.modules     import pgkit_modules
from pgruntime.html    import render_or_exit


_BOOT_JS = r"""
// Side-effect imports.
import "./tbox_panel_scrubs.js";

// Named imports.
import { installShellControls }             from "./pgkit/shell.js";
import {
  setRemoteDraw, setRemoteSelect, setRemoteDeselect,
} from "./pgkit/remote_client.js";
import { setPanelDraw }                     from "./pgkit/panel_core.js";
import {
  installEditorBindings, _syncEditor, syncPanelSliders,
} from "./tbox_panel_fields.js";
import {
  installPanelBindings, pgkitHandleSelect, pgkitBootSync,
} from "./tbox_panel_bindings.js";
import { draw }                             from "./tbox_dispatch.js";
import { board, resize, _setDraw }          from "./tbox_core.js";
import { syncItemList }                     from "./tbox_panel_lists.js";

console.log("[boot] modules loaded");

try {
  _setDraw(draw);                     console.log("[boot] _setDraw");
  setPanelDraw(draw);                 console.log("[boot] setPanelDraw");
  setRemoteDraw(draw);                console.log("[boot] setRemoteDraw");
  setRemoteSelect(pgkitHandleSelect); console.log("[boot] setRemoteSelect");
  setRemoteDeselect(() => {
    board.selectedIdx = -1;
    syncItemList();
    _syncEditor();
  });                                 console.log("[boot] setRemoteDeselect");

  installShellControls();             console.log("[boot] installShellControls");
  installEditorBindings();            console.log("[boot] installEditorBindings");
  installPanelBindings();             console.log("[boot] installPanelBindings");
  pgkitBootSync();                    console.log("[boot] pgkitBootSync");
  resize();                           console.log("[boot] BOOT COMPLETE");
} catch (e) {
  console.error("[boot] FAILED:", e);
  console.error(e && e.stack);
}
"""


_MODULE_SOURCES = {
    **pgkit_modules(),
    "tbox_core.js":             CORE_JS,
    "tbox_view.js":             VIEW_JS,
    "tbox_krita.js":            KRITA_JS,
    "tbox_panel_fields.js":     TEXT_BOXES_PANEL_FIELDS_JS,
    "tbox_panel_lists.js":      TEXT_BOXES_PANEL_LISTS_JS,
    "tbox_panel_scrubs.js":     TEXT_BOXES_PANEL_SCRUBS_JS,
    "tbox_panel_bindings.js":   TEXT_BOXES_PANEL_BINDINGS_JS,
    "tbox_scene.js":            SCENE_JS,
    "tbox_dispatch.js":         DISPATCH_JS,
    "_boot.js":                 _BOOT_JS,
}

BOOT_MODULE = "_boot.js"


def module_sources():
    return dict(_MODULE_SOURCES)


def render():
    return render_or_exit(
        lambda: page(
            title          = "Text boxes \u2014 every text shape on a canvas",
            panel_title    = "Text boxes",
            panel_body     = TEXT_BOXES_PANEL_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = TEXT_BOXES_CSS,
            status_text    = "ready",
        ),
        label = "text_boxes_html.py",
    )