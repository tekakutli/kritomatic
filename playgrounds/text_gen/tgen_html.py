"""
tgen_html.py — assemble the HTML page and module manifest.

Boot order:

    · installShellControls, setPanelDraw, draw, _setDraw, resize
    · installPanelBindings       — wires panel + fetches fonts (async)
    · installStateActions        — wires state buttons
    · bootFetchState()           — pulls server state into client

installPanelBindings is awaited because it loads the font list from
the server.  bootFetchState runs after, so the saved fontId can be
resolved against the now-populated dropdown.
"""

from .tgen_base   import TGEN_CSS, TGEN_PANEL_BODY
from .tgen_core   import TGEN_CORE_JS
from .tgen_render import TGEN_RENDER_JS
from .tgen_view   import TGEN_VIEW_JS
from .tgen_panel  import TGEN_PANEL_JS
from .tgen_state  import TGEN_STATE_JS

from pgkit.html_shell import page
from pgkit.modules    import pgkit_modules
from pgruntime.html   import render_or_exit


_BOOT_JS = r"""
import { installShellControls } from "./pgkit/shell.js";
import { setPanelDraw }        from "./pgkit/panel_core.js";
import { draw }                from "./tgen_view.js";
import { resize, _setDraw }    from "./tgen_core.js";
import { installPanelBindings } from "./tgen_panel.js";
import { installStateActions, bootFetchState } from "./tgen_state.js";

(async function boot() {
  console.log("[boot] text_gen modules loaded");
  try {
    _setDraw(draw);
    setPanelDraw(draw);
    installShellControls();
    await installPanelBindings();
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
    "tgen_core.js":   TGEN_CORE_JS,
    "tgen_render.js": TGEN_RENDER_JS,
    "tgen_view.js":   TGEN_VIEW_JS,
    "tgen_panel.js":  TGEN_PANEL_JS,
    "tgen_state.js":  TGEN_STATE_JS,
    "_boot.js":       _BOOT_JS,
}

BOOT_MODULE = "_boot.js"


def module_sources():
    return dict(_MODULE_SOURCES)


def render():
    return render_or_exit(
        lambda: page(
            title          = "Text gen — live text image designer",
            panel_title    = "Text gen",
            panel_body     = TGEN_PANEL_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = TGEN_CSS,
            status_text    = "select a font and enter text",
        ),
        label = "tgen_html.py",
    )