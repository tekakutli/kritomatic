"""Page assembly for the captured gallery.

Unlike most playgrounds, this page does not use `pgkit.html_shell.page`:

  · no canvas element
  · no `<div id="ui">` panel body (the shell's sidebar)
  · no shell controls (collapse / restore / H shortcut)
  · no `pgkit/shell.js`

The page is just a top bar, an error banner, and a grid container,
all styled by `cg_base.CSS` and populated by `cg_ui.js`.  The only
pgkit module imported is `pgkit/panel_core.js`, whose side effect at
load is to override console.error / console.warn / window.onerror /
unhandledrejection so browser-side errors reach the gallery's own
server terminal via `POST ./__log`.

The boot module is a tiny glue script that imports the panel_core
side effect and calls `installUI()`.  The UI is contained in its own
module so future refactors can split rendering from wiring without
touching the page builder.

`module_sources()` returns the module table; it is passed both to
`kit_serve(...)` (for serving at `/modules/...`) and pre-populated
with pgkit's own JS through `pgkit.modules.pgkit_modules()` so the
boot module's imports resolve.
"""

from pgkit.modules import pgkit_modules

from .cg_base   import CSS, BODY
from .cg_client import CLIENT_JS
from .cg_ui     import UI_JS


_BOOT_JS = r"""
import "./pgkit/panel_core.js";
import { installUI } from "./cg_ui.js";
installUI();
"""


_MODULE_SOURCES = {
    **pgkit_modules(),
    "cg_client.js": CLIENT_JS,
    "cg_ui.js":     UI_JS,
    "_boot.js":     _BOOT_JS,
}

BOOT_MODULE = "_boot.js"


def module_sources() -> dict:
    return dict(_MODULE_SOURCES)


def render() -> str:
    return (
        "<!DOCTYPE html>\n"
        "<html lang=\"en\">\n"
        "<head>\n"
        "<meta charset=\"utf-8\">\n"
        "<title>Captured Gallery</title>\n"
        "<style>\n"
        + CSS +
        "\n</style>\n"
        "</head>\n"
        "<body>\n"
        + BODY +
        "\n<script type=\"module\" src=\"modules/" + BOOT_MODULE
            + "\"></script>\n"
        "</body>\n"
        "</html>\n"
    )