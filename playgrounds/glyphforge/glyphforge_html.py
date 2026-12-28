"""
glyphforge_html.py — assemble Glyphforge's HTML page and module manifest.

Uses `pgruntime_modules()` for the shared pgruntime JS bundle — same
as rmbg.  `render_or_exit` wraps the page() call so a JS syntax error
prints a diagnostic block and exits.

Boot flow:
  · installShellControls, setPanelDraw, draw, _setDraw, resize
  · installPanelBindings (wires most buttons + format panel)
  · installEditorBindings (wires the text/font/size/color field editors)
  · await pgkitBootSync()  ← async
      → refreshFromKrita (pull shapes)
      → bootFetchState (apply saved state on top of the populated board)
  · resize

The `installStateActions` call happens inside `pgkitBootSync`, before
`refreshFromKrita` / `bootFetchState`, so the state buttons are live
when the user can see them.
"""

from  .glyphforge_base      import GLYPHFORGE_CSS, GLYPHFORGE_PANEL_BODY
from  .tbox_core            import CORE_JS
from  .tbox_view            import VIEW_JS
from  .tbox_krita           import KRITA_JS
from  .tbox_panel_fields    import GLYPHFORGE_PANEL_FIELDS_JS
from  .tbox_panel_lists     import GLYPHFORGE_PANEL_LISTS_JS
from  .tbox_panel_scrubs    import GLYPHFORGE_PANEL_SCRUBS_JS
from  .tbox_panel_bindings  import GLYPHFORGE_PANEL_BINDINGS_JS
from  .tbox_formats         import FORMATS_JS
from  .tbox_fonts           import FONTS_JS
from  .tbox_state           import STATE_JS
from  .tbox_dispatch        import DISPATCH_JS

from pgkit.html_shell  import page
from pgkit.modules     import pgkit_modules
from pgruntime.modules import pgruntime_modules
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
  await pgkitBootSync();              console.log("[boot] pgkitBootSync");
  resize();                           console.log("[boot] BOOT COMPLETE");
} catch (e) {
  console.error("[boot] FAILED:", e);
  console.error(e && e.stack);
}
"""


_MODULE_SOURCES = {
    **pgkit_modules(),
    **pgruntime_modules(),
    "tbox_core.js":             CORE_JS,
    "tbox_view.js":             VIEW_JS,
    "tbox_krita.js":            KRITA_JS,
    "tbox_panel_fields.js":     GLYPHFORGE_PANEL_FIELDS_JS,
    "tbox_panel_lists.js":      GLYPHFORGE_PANEL_LISTS_JS,
    "tbox_panel_scrubs.js":     GLYPHFORGE_PANEL_SCRUBS_JS,
    "tbox_panel_bindings.js":   GLYPHFORGE_PANEL_BINDINGS_JS,
    "tbox_formats.js":          FORMATS_JS,
    "tbox_fonts.js":            FONTS_JS,
    "tbox_state.js":            STATE_JS,
    "tbox_dispatch.js":         DISPATCH_JS,
    "_boot.js":                 _BOOT_JS,
}

BOOT_MODULE = "_boot.js"


def module_sources():
    return dict(_MODULE_SOURCES)


def render():
    return render_or_exit(
        lambda: page(
            title          = "Glyphforge — every text shape on a canvas",
            panel_title    = "Glyphforge",
            panel_body     = GLYPHFORGE_PANEL_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = GLYPHFORGE_CSS,
            status_text    = "ready",
        ),
        label = "glyphforge_html.py",
    )