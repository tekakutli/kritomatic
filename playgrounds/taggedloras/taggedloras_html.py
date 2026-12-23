"""HTML assembly + module manifest for the taggedloras playground."""

import sys

from pgkit.html_shell import page
from pgkit.js_check   import JsSyntaxError
from pgkit.modules    import pgkit_modules

from .tl_base   import TL_CSS, TL_BODY
from .tl_client import TL_CLIENT_JS
from .tl_panel  import TL_PANEL_JS


_BOOT_JS = r"""
import { installPanel } from "./tl_panel.js";

(async function boot() {
    try {
        await installPanel();
        console.log("[boot] taggedloras panel installed");
    } catch (e) {
        console.error("[boot] FAILED:", e);
        console.error(e && e.stack);
    }
})();
"""


_MODULE_SOURCES = {
    **pgkit_modules(),
    "tl_client.js": TL_CLIENT_JS,
    "tl_panel.js":  TL_PANEL_JS,
    "_boot.js":     _BOOT_JS,
}

BOOT_MODULE = "_boot.js"


def module_sources():
    return dict(_MODULE_SOURCES)


def render():
    try:
        return page(
            title          = "Tagged LoRAs",
            panel_title    = "Tagged LoRAs",
            panel_body     = TL_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = TL_CSS,
            status_text    = "idle",
        )
    except JsSyntaxError as err:
        print(file=sys.stderr)
        print("=" * 60, file=sys.stderr)
        loc = f"{err.label}:{err.lineno}" if err.lineno else err.label
        print(f"JS syntax error in {loc}", file=sys.stderr)
        print(f"  {err.message}", file=sys.stderr)
        if err.raw:
            for line in err.raw.splitlines():
                print(f"  | {line}", file=sys.stderr)
        print("=" * 60, file=sys.stderr)
        sys.exit(1)