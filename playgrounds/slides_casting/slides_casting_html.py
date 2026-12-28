"""HTML assembly + module manifest for the slides_casting playground."""

import sys

from pgkit.html_shell import page
from pgkit.js_check   import JsSyntaxError
from pgkit.modules    import pgkit_modules

from .sc_base   import SC_CSS, SC_BODY
from .sc_client import SL_CLIENT_JS     # from slides, unchanged
from .sc_view   import SL_VIEW_JS       # from slides, unchanged
from .sc_panel  import SC_PANEL_JS
from .sc_source import SC_SOURCE_JS
from .sc_canvas import SC_CANVAS_JS


_BOOT_JS = r"""
import { installPanel }  from "./sc_panel.js";
import { installSource } from "./sc_source.js";
import { installCanvas } from "./sc_canvas.js";

(async function boot() {
  try {
    installSource();
    installCanvas();
    await installPanel();
    console.log("[boot] slides_casting panel installed");
  } catch (e) {
    console.error("[boot] FAILED:", e);
    console.error(e && e.stack);
  }
})();
"""


_MODULE_SOURCES = {
    **pgkit_modules(),
    "sc_client.js": SL_CLIENT_JS,   # unchanged — /scan_directory client
    "sc_view.js":   SL_VIEW_JS,     # unchanged — renderSlotCanvas
    "sc_panel.js":  SC_PANEL_JS,    # renamed from SL_PANEL_JS
    "sc_source.js": SC_SOURCE_JS,   # NEW — source dropzone
    "sc_canvas.js": SC_CANVAS_JS,   # NEW — right-side canvas area
    "_boot.js":     _BOOT_JS,
}

BOOT_MODULE = "_boot.js"


def module_sources():
    return dict(_MODULE_SOURCES)


def render():
    try:
        return page(
            title          = "Slides Casting",
            panel_title    = "Slides Casting",
            panel_body     = SC_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = SC_CSS,
            status_text    = "idle",
        )
    except JsSyntaxError as err:
        print(file=sys.stderr)
        print("=" * 60, file=sys.stderr)
        print(f"JS syntax error in {err.label}", file=sys.stderr)
        print(f"  {err.message}", file=sys.stderr)
        print("=" * 60, file=sys.stderr)
        sys.exit(1)