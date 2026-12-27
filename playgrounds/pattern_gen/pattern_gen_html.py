"""
pattern_gen_html.py — assemble the HTML page and module manifest.

Boot order:

    · installShellControls, setPanelDraw, draw, _setDraw, resize
    · installPanelBindings       — wires panel controls, needs cfg
    · installStateActions        — wires state buttons
    · bootFetchState()           — pulls server state (may be autoloaded
                                   from disk) into client

If the server has a saved state (autoload at startup), the browser
sees it on first load.  Otherwise it starts empty.
"""

from .pgen_base   import PATTERN_GEN_CSS, PATTERN_GEN_PANEL_BODY
from .pgen_core   import CORE_JS
from .pgen_layout import LAYOUT_JS
from .pgen_view   import VIEW_JS
from .pgen_panel  import PANEL_JS
from .pgen_state  import PGEN_STATE_JS
from .pgen_kra    import KRA_JS

from pgkit.html_shell  import page
from pgkit.modules     import pgkit_modules
from pgruntime.html    import render_or_exit


_BOOT_JS = r"""
import { installShellControls } from "./pgkit/shell.js";
import { setPanelDraw }        from "./pgkit/panel_core.js";
import { draw }                from "./pgen_view.js";
import { resize, _setDraw }    from "./pgen_core.js";
import { installPanelBindings } from "./pgen_panel.js";
import { installStateActions, bootFetchState } from "./pgen_state.js";

(async function boot() {
  console.log("[boot] pattern_gen modules loaded");
  try {
    _setDraw(draw);
    setPanelDraw(draw);
    installShellControls();
    installPanelBindings();
    installStateActions();
    resize();
    await bootFetchState();
    console.log("[boot] BOOT COMPLETE");
  } catch (e) {
    console.error("[boot] FAILED:", e);
    console.error(e && e.stack);
  }
})();
"""


_MODULE_SOURCES = {
    **pgkit_modules(),
    "pgen_core.js":     CORE_JS,
    "pgen_layout.js":   LAYOUT_JS,
    "pgen_view.js":     VIEW_JS,
    "pgen_panel.js":    PANEL_JS,
    "pgen_state.js":    PGEN_STATE_JS,
    "pgen_kra.js":      KRA_JS,
    "_boot.js":         _BOOT_JS,
}

BOOT_MODULE = "_boot.js"


def module_sources():
    return dict(_MODULE_SOURCES)


def render():
    return render_or_exit(
        lambda: page(
            title          = "Pattern gen — live pattern designer",
            panel_title    = "Pattern gen",
            panel_body     = PATTERN_GEN_PANEL_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = PATTERN_GEN_CSS,
            status_text    = "load an image to begin",
        ),
        label = "pattern_gen_html.py",
    )