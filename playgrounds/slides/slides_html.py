"""HTML assembly + module manifest for the slides playground."""

import sys

from pgkit.html_shell import page
from pgkit.js_check   import JsSyntaxError
from pgkit.modules    import pgkit_modules

from .sl_base   import SL_CSS, SL_BODY
from .sl_client import SL_CLIENT_JS
from .sl_view   import SL_VIEW_JS
from .sl_panel  import SL_PANEL_JS


_BOOT_JS = r"""
import { installPanel } from "./sl_panel.js";

(async function boot() {
    try {
        await installPanel();
        console.log("[boot] slides panel installed");
    } catch (e) {
        console.error("[boot] FAILED:", e);
        console.error(e && e.stack);
    }
})();
"""


_MODULE_SOURCES = {
    **pgkit_modules(),
    "sl_client.js": SL_CLIENT_JS,
    "sl_view.js":   SL_VIEW_JS,
    "sl_panel.js":  SL_PANEL_JS,
    "_boot.js":     _BOOT_JS,
}

BOOT_MODULE = "_boot.js"


def module_sources():
    return dict(_MODULE_SOURCES)


def render():
    try:
        return page(
            title          = "Slides",
            panel_title    = "Slides",
            panel_body     = SL_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = SL_CSS,
            status_text    = "idle",
        )
    except JsSyntaxError as err:
        print(file=sys.stderr)
        print("=" * 60, file=sys.stderr)
        print(f"JS syntax error in {err.label}", file=sys.stderr)
        print(f"  {err.message}", file=sys.stderr)
        print("=" * 60, file=sys.stderr)
        sys.exit(1)