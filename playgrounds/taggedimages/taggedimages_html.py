"""HTML assembly + module manifest for the taggedimages playground."""

import sys

from pgkit.html_shell import page
from pgkit.js_check   import JsSyntaxError
from pgkit.modules    import pgkit_modules

from .tg_base   import TG_CSS, TG_BODY
from .tg_client import TG_CLIENT_JS
from .tg_panel  import TG_PANEL_JS


_BOOT_JS = r"""
import { installPanel } from "./tg_panel.js";

(async function boot() {
    try {
        await installPanel();
        console.log("[boot] taggedimages panel installed");
    } catch (e) {
        console.error("[boot] FAILED:", e);
        console.error(e && e.stack);
    }
})();
"""


_MODULE_SOURCES = {
    **pgkit_modules(),
    "tg_client.js": TG_CLIENT_JS,
    "tg_panel.js":  TG_PANEL_JS,
    "_boot.js":     _BOOT_JS,
}

BOOT_MODULE = "_boot.js"


def module_sources():
    return dict(_MODULE_SOURCES)


def render():
    try:
        return page(
            title          = "Tagged Images",
            panel_title    = "Tagged Images",
            panel_body     = TG_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = TG_CSS,
            status_text    = "idle",
        )
    except JsSyntaxError as err:
        print(file=sys.stderr)
        print("=" * 60, file=sys.stderr)
        print(f"JS syntax error in {err.label}", file=sys.stderr)
        print(f"  {err.message}", file=sys.stderr)
        print("=" * 60, file=sys.stderr)
        sys.exit(1)