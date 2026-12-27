"""
wm_html.py — assemble the HTML page and module manifest.

Boot order:
    · installShellControls, setPanelDraw, draw, _setDraw, resize
    · installPanelBindings       — wires panel + dropzones + toggles
    · installStateActions        — wires state buttons
    · bootFetchState()           — pulls server state into client
"""

from .wm_base  import WM_CSS, WM_PANEL_BODY
from .wm_core  import WM_CORE_JS
from .wm_kra   import WM_KRA_JS
from .wm_view  import WM_VIEW_JS
from .wm_panel import WM_PANEL_JS
from .wm_state import WM_STATE_JS

from pgkit.html_shell import page
from pgkit.modules    import pgkit_modules
from pgruntime.html   import render_or_exit


_BOOT_JS = r"""
import { installShellControls } from "./pgkit/shell.js";
import { setPanelDraw }        from "./pgkit/panel_core.js";
import { draw }                from "./wm_view.js";
import { resize, _setDraw }    from "./wm_core.js";
import { installPanelBindings } from "./wm_panel.js";
import { installStateActions, bootFetchState } from "./wm_state.js";

(async function boot() {
  console.log("[boot] watermark modules loaded");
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
    "wm_core.js":  WM_CORE_JS,
    "wm_kra.js":   WM_KRA_JS,
    "wm_view.js":  WM_VIEW_JS,
    "wm_panel.js": WM_PANEL_JS,
    "wm_state.js": WM_STATE_JS,
    "_boot.js":    _BOOT_JS,
}

BOOT_MODULE = "_boot.js"


def module_sources():
    return dict(_MODULE_SOURCES)


def render():
    return render_or_exit(
        lambda: page(
            title          = "Watermark — .kra overlay designer",
            panel_title    = "Watermark",
            panel_body     = WM_PANEL_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = WM_CSS,
            status_text    = "load a source and a watermark to begin",
        ),
        label = "wm_html.py",
    )