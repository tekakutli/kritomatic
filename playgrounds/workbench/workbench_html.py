"""
workbench_html.py — assemble the workbench's HTML page.

The workbench is not a playground.  It has no canvas, no sidebar, and
no pgkit shell.  This module writes its own page: WB_CSS from
wb_base.py, WB_BODY from wb_base.py, the shared Manage-playgrounds
modal CSS + body from pgruntime/hub_manage_ui.py, and the
concatenation of three JS strings in this order:

    HUB_CONTROL_JS     (pgruntime/hub_control)   — shared with remote_panel
    HUB_MANAGE_UI_JS   (pgruntime/hub_manage_ui) — shared with remote_panel
    WB_CLIENT_JS       (wb_client)               — workbench-specific

The three are concatenated into one classic `<script>` block.  All
top-level function declarations across the three are hoisted, so
`createHubControl` (from the first) is callable from the second's
`createHubManageUI` calls, and `createHubManageUI` (from the second)
is callable from the third's top-level `_hubManageModal = ...`
assignment.

Ordering matters: HUB_CONTROL_JS must precede HUB_MANAGE_UI_JS
(which references `openPlayground` / `launchAndOpen` from
hub_control).  HUB_MANAGE_UI_JS must precede WB_CLIENT_JS (which
calls `createHubManageUI(hubCtrl, ...)` at its bottom IIFE).

LOG MIRRORING — INLINE, NOT VIA pgkit/panel_core.js
===================================================
The workbench's own server (port 8781) is a pgkit server —
`make_handler` installs `POST /__log` on it automatically.  But the
workbench's HTML is not module-based: `wb_client.js`, `hub_control.js`,
and `hub_manage_ui.js` are concatenated into one `<script>` block,
and all three are designed to run as classic scripts (globals, not
exports).  Making the page import `pgkit/panel_core.js` as an ES
module would require turning all three into modules — a substantial
refactor for a management tool that already surfaces its errors in
its own banner.

Instead, the inline script in the `<head>` below installs the same
console.error / console.warn overrides and the same window.onerror /
window.onunhandledrejection hooks that `pgkit/panel_core.js`
installs.  The only differences are the prefix derivation (this
page has no playground-specific `document.title`, so the prefix is
fixed to "workbench") and the shape of the opt-out handling (see
next paragraph).  The mirror target — `POST ./__log` — is identical
to remote_panel's and to every playground's, so the same
`_handle_log` on the workbench's own server prints the message to
the terminal.

Why this matters for the hub-killed-from-shell scenario: without the
mirror, `wb_client.py`'s "hub disconnected, attempting to reconnect…"
(console.warn) and "reconnect failed for 8000ms; hub is offline"
(console.error) only appear in the browser's DevTools console.  A
developer killing the hub from a shell sees the workbench tab freeze
silently in the browser and nothing in the terminal.  With the
mirror, the same terminal that ran `python workbench_playground.py`
prints:

    [workbench] console-warn: [wb hub] disconnected, attempting to reconnect…
    [workbench] console-error: [wb hub] reconnect failed for 8000ms; hub is offline

...the moment each event happens.  Same for the `console.error` calls
inside `hub_control.js`'s `logError` (which surfaces `onPlaygrounds`
callback exceptions) and inside `hub_manage_ui.js`'s `statusBad`
(which surfaces hub-command failures).

Opt-out parity with pgkit/panel_core.js:

    ?pgkit_no_mirror=1         master kill — silences every mirror
                               path (console.error, console.warn,
                               window.onerror, unhandledrejection).
                               Honoured here.

    ?pgkit_no_mirror_warn=1    narrow kill — silences only the
                               console.warn mirror.  Honoured here.

    ?pgkit_no_mirror_boot=1    boot-log kill.  NOT honoured here:
                               the workbench has no boot modules
                               and emits nothing tagged `[boot]`,
                               so there is nothing to silence.

Because the override installs BEFORE wb_client.js, hub_control.js,
and hub_manage_ui.js (it is a plain `<script>` in the `<head>`,
before the concatenated script at the bottom of `<body>`), every
`console.error` and `console.warn` from any of those files is
captured from the very first line.

The `<head>` script is guarded against re-installation
(`if (window.__pgkitMirrorInstalled) return;`) so a reload or an
SPA-like re-render cannot double-wrap `console.error`.

Note on the shared variables: `remote_panel` and `workbench` are
served from separate origins (`http://hub:8780/remote_panel/...` vs
`http://hub:8780/workbench/...`), so both pages can use the same
`window.__pgkitMirrorInstalled` guard name without interfering.
The guard is only meaningful *within* a single page load.
"""

import os
import sys

_HERE   = os.path.dirname(os.path.abspath(__file__))
_PARENT = os.path.dirname(_HERE)
for _p in (_HERE, _PARENT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from wb_base   import WB_CSS, WB_BODY
from wb_client import WB_CLIENT_JS
from pgruntime.hub_control   import HUB_CONTROL_JS
from pgruntime.hub_manage_ui import (
    HUB_MANAGE_UI_CSS, HUB_MANAGE_UI_BODY, HUB_MANAGE_UI_JS,
)


# The inline mirror installer.  A classic `<script>` in `<head>` so it
# executes before the concatenated body block.  Same mechanism as
# pgkit/panel_core.js's override and remote_panel_html.py's copy.
#
# The prefix is hardcoded to "workbench" rather than derived from
# document.title (remote_panel derives it from a title that happens
# to start with "Remote panel").  The workbench has no per-page
# naming, and every line this page emits is workbench-specific, so a
# hardcoded prefix is correct and simpler.
_MIRROR_JS = r"""
(function installPgkitMirror() {
  if (window.__pgkitMirrorInstalled) return;
  window.__pgkitMirrorInstalled = true;

  // Two opt-outs, matching pgkit/panel_core.js as far as applies to
  // this page:
  //
  //   pgkit_no_mirror       → master kill, disables everything.
  //   pgkit_no_mirror_warn  → silences console.warn mirroring only.
  //
  // pgkit_no_mirror_boot is not honoured here: the workbench has no
  // boot modules and emits nothing tagged [boot], so there is
  // nothing to silence.
  var disabled = false;
  var warnDisabled = false;
  try {
    var u = new URL(window.location.href);
    disabled = u.searchParams.get("pgkit_no_mirror") === "1";
    warnDisabled = disabled || u.searchParams.get("pgkit_no_mirror_warn") === "1";
  } catch (_) { /* file:// or exotic envs */ }
  if (disabled) return;

  function postLog(message, cls) {
    var text = String(message == null ? "" : message);
    if (!text) return;
    try {
      fetch("./__log", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: text,
          class: String(cls || ""),
          prefix: "workbench",
        }),
      }).catch(function () {});
    } catch (_) {}
  }

  function argsToString(args) {
    var out = [];
    for (var i = 0; i < args.length; i++) {
      var a = args[i];
      if (a instanceof Error) {
        out.push(a.stack || String(a));
      } else if (typeof a === "object" && a !== null) {
        try { out.push(JSON.stringify(a)); }
        catch (_) { out.push(String(a)); }
      } else {
        out.push(String(a));
      }
    }
    return out.join(" ");
  }

  var origErr = console.error.bind(console);
  var origWarn = console.warn.bind(console);

  console.error = function () {
    origErr.apply(null, arguments);
    try {
      postLog(argsToString(arguments), "console-error");
    } catch (_) {}
  };
  console.warn = function () {
    origWarn.apply(null, arguments);
    if (warnDisabled) return;
    try {
      postLog(argsToString(arguments), "console-warn");
    } catch (_) {}
  };

  window.addEventListener("error", function (ev) {
    var err = ev && ev.error;
    var msg = (err && err.stack) ? err.stack : (ev && ev.message);
    if (msg) postLog(msg, "js-error");
  });
  window.addEventListener("unhandledrejection", function (ev) {
    var r = ev && ev.reason;
    var msg = (r && r.stack) ? r.stack : String(r);
    postLog(msg, "js-rejection");
  });
})();
"""


def render():
    return (
        "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n"
        "<meta charset=\"utf-8\">\n<title>Workbench</title>\n"
        "<script>\n"
        + _MIRROR_JS
        + "\n</script>\n"
        "<style>\n"
        + HUB_MANAGE_UI_CSS + "\n"
        + WB_CSS + "\n"
        "</style>\n"
        "</head>\n<body>\n"
        + WB_BODY
        + HUB_MANAGE_UI_BODY
        + "<script>\n\"use strict\";\n"
        + HUB_CONTROL_JS   + "\n"
        + HUB_MANAGE_UI_JS + "\n"
        + WB_CLIENT_JS + "\n</script>\n"
        "</body>\n</html>\n"
    )