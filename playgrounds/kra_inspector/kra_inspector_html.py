"""HTML assembly + module manifest for the kra_inspector playground."""

from pgkit.html_shell import page
from pgkit.modules    import pgkit_modules
from pgruntime.html   import render_or_exit

from .ki_base   import KI_CSS, KI_BODY
from .ki_client import KI_CLIENT_JS
from .ki_panel  import KI_PANEL_JS


_BOOT_JS = r"""
import { installPanel } from "./ki_panel.js";

(async function boot() {
  try {
    await installPanel();
    console.log("[boot] kra_inspector panel installed");
  } catch (e) {
    console.error("[boot] FAILED:", e);
    console.error(e && e.stack);
  }
})();
"""


_MODULE_SOURCES = {
    **pgkit_modules(),
    "ki_client.js": KI_CLIENT_JS,
    "ki_panel.js":  KI_PANEL_JS,
    "_boot.js":     _BOOT_JS,
}

BOOT_MODULE = "_boot.js"


def module_sources():
    return dict(_MODULE_SOURCES)


def render():
    return render_or_exit(
        lambda: page(
            title          = "KRA Inspector",
            panel_title    = "KRA Inspector",
            panel_body     = KI_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = KI_CSS,
            status_text    = "idle",
        ),
        label = "kra_inspector_html.py",
    )