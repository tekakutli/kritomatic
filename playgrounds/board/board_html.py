"""
board_html.py — assemble the board's HTML page and module manifest.

Entry point.  `render()` is the only public function; it asks pgkit's
`page()` to build the shell, passing the project's `_MODULE_SOURCES`
dict (one entry per JS file) and the name of the boot module.

BOOT MODULE — DEFENSIVE BY DESIGN
=================================
`_boot.js` uses dynamic `import()` inside an async IIFE for every
dependency, and wraps each import and each wiring step in its own
try/catch.  See the file's own docstring for what each log line means.

SYNTAX ERRORS
=============
`page()` runs `pgkit.js_check.check_js` on every module before
assembling HTML.  A syntax error is reported by `pgruntime.html
.render_or_exit` in the standard shared format and exits with status
1; no HTML is written and no server starts.
"""

from .pg_base        import PG_CSS, PG_PANEL_BODY
from .pg_core        import CORE_JS
from .pg_view_board  import VIEW_BOARD_JS
from .pg_krita       import KRITA_JS
from .pg_panel_fields   import PG_PANEL_FIELDS_JS
from .pg_panel_lists    import PG_PANEL_LISTS_JS
from .pg_panel_scrubs   import PG_PANEL_SCRUBS_JS
from .pg_panel_bindings import PG_PANEL_BINDINGS_JS
from .pg_scene       import SCENE_JS
from .pg_dispatch    import DISPATCH_JS
from .pg_crops       import CROPS_JS
from .pg_grid        import GRID_JS

from pgkit.html_shell  import page
from pgkit.modules     import pgkit_modules
from pgruntime.html    import render_or_exit


_BOOT_JS = r"""
// _boot.js — defensive dynamic-import boot.
//
// Every dependency is loaded with `await import(path)` inside an
// async IIFE.  Each import and each wiring step logs on its own
// console line.  Success messages use console.log; failures use
// console.error, which pgkit/panel_core.js mirrors to the server
// terminal through its console override.  A module failure produces
// exactly one error line:
//
//     [boot] FAIL import <key> -> <error>
//     [boot] BOOT ABORTED: <error>
//
// and no wiring steps run.
//
// Import order: panel_core FIRST so its console override installs
// before any subsequent import can fail.

(async () => {
  const log  = (...a) => console.log("[boot]", ...a);
  const fail = (label, e) => {
    console.error("[boot]", "FAIL", label, "\u2192",
                  (e && e.message) || e);
  };

  log("starting");

  const importAll = async (entries) => {
    const out = {};
    for (const [key, path] of entries) {
      try {
        out[key] = await import(path);
        log("import", key, "ok");
      } catch (e) {
        fail("import " + key, e);
        throw e;
      }
    }
    return out;
  };

  const step = (name, fn) => {
    try {
      fn();
      log(name, "ok");
    } catch (e) {
      fail(name, e);
    }
  };

  try {
    const m = await importAll([
      ["pc",       "./pgkit/panel_core.js"],
      ["core",     "./pg_core.js"],
      ["fields",   "./pg_panel_fields.js"],
      ["lists",    "./pg_panel_lists.js"],
      ["view",     "./pg_view_board.js"],
      ["scene",    "./pg_scene.js"],
      ["krita",    "./pg_krita.js"],
      ["scrubs",   "./pg_panel_scrubs.js"],
      ["crops",    "./pg_crops.js"],
      ["grid",     "./pg_grid.js"],
      ["disp",     "./pg_dispatch.js"],
      ["bindings", "./pg_panel_bindings.js"],
      ["shell",    "./pgkit/shell.js"],
      ["rc",       "./pgkit/remote_client.js"],
    ]);

    step("_setDraw",
         () => m.core._setDraw(m.disp.draw));
    step("setPanelDraw",
         () => m.pc.setPanelDraw(m.disp.draw));
    step("setRemoteDraw",
         () => m.rc.setRemoteDraw(m.disp.draw));
    step("setRemoteSelect",
         () => m.rc.setRemoteSelect(m.bindings.pgkitHandleSelect));
    step("setRemoteDeselect",
         () => m.rc.setRemoteDeselect(() => {
           m.core.board.selectedIdx = -1;
           m.lists.syncFileList();
         }));

    step("installShellControls",
         () => m.shell.installShellControls());
    step("installPanelBindings",
         () => m.bindings.installPanelBindings());
    step("boardBootSync",
         () => m.bindings.boardBootSync());
    step("resize",
         () => m.core.resize());

    log("BOOT COMPLETE");
  } catch (e) {
    console.error("[boot]", "BOOT ABORTED:", (e && e.message) || e);
    if (e && e.stack) {
      console.error("[boot]", "STACK:",
                    e.stack.split("\n").slice(0, 4).join(" | "));
    }
  }
})();
"""


_MODULE_SOURCES = {
    **pgkit_modules(),
    "pg_core.js":             CORE_JS,
    "pg_view_board.js":       VIEW_BOARD_JS,
    "pg_krita.js":            KRITA_JS,
    "pg_panel_fields.js":     PG_PANEL_FIELDS_JS,
    "pg_panel_lists.js":      PG_PANEL_LISTS_JS,
    "pg_panel_scrubs.js":     PG_PANEL_SCRUBS_JS,
    "pg_panel_bindings.js":   PG_PANEL_BINDINGS_JS,
    "pg_scene.js":            SCENE_JS,
    "pg_dispatch.js":         DISPATCH_JS,
    "pg_crops.js":            CROPS_JS,
    "pg_grid.js":             GRID_JS,
    "_boot.js":               _BOOT_JS,
}

BOOT_MODULE = "_boot.js"


def module_sources():
    return dict(_MODULE_SOURCES)


def render():
    return render_or_exit(
        lambda: page(
            title          = "Board — files on a canvas",
            panel_title    = "Board",
            panel_body     = PG_PANEL_BODY,
            module_sources = _MODULE_SOURCES,
            boot_module    = BOOT_MODULE,
            extra_css      = PG_CSS,
            status_text    = "ready",
        ),
        label = "board_html.py",
    )