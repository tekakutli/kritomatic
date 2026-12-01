"""
workbench_html.py — assemble the workbench's HTML page.

The workbench is not a playground.  It has no canvas, no sidebar, and
no pgkit shell.  This module writes its own page: WB_CSS from
wb_base.py, WB_BODY from wb_base.py, the shared Manage-playgrounds
modal CSS + body from pgruntime/hub_manage_ui.py, and the
concatenation of four JS strings in this order:

    HUB_CONTROL_JS         (pgruntime/hub_control)   — shared with remote_panel
    HUB_MANAGE_UI_JS       (pgruntime/hub_manage_ui) — shared with remote_panel
    _WIRE_LIVENESS_PROBE_JS (this module)            — workbench-only wiring
    WB_CLIENT_JS           (wb_client)               — workbench-specific

The four are concatenated into one classic `<script>` block.  All
top-level function declarations across the four are hoisted, so
`createHubControl` (from the first) is callable from the second's
`createHubManageUI` calls, `createHubManageUI` (from the second) is
callable from the fourth's top-level `_hubManageModal = ...`
assignment, and the third can wrap `createHubControl` before the
fourth calls it.

Ordering matters: HUB_CONTROL_JS must precede HUB_MANAGE_UI_JS
(which references `openPlayground` / `launchAndOpen` from
hub_control).  HUB_MANAGE_UI_JS must precede WB_CLIENT_JS (which
calls `createHubManageUI(hubCtrl, ...)` at its bottom IIFE).
_WIRE_LIVENESS_PROBE_JS must sit between HUB_CONTROL_JS (which
defines both `createHubControl` and `installServerLivenessProbe`) and
WB_CLIENT_JS (which calls `createHubControl`) — see LIVENESS PROBE
WIRING below.

LIVENESS PROBE WIRING
=====================
The workbench tab is served by the workbench's own Python process on
port 8781, but typically *through the pgkit hub's proxy on port
8780*: the console prints `open http://127.0.0.1:8780/workbench/...`.
When the workbench process is killed from a terminal, the tab's WS
to the *hub* (a different process) stays open, the hub never removes
`workbench` from its `playgrounds` list, and no `shutdown_ack` or
`onDisconnected` fires — the tab just stops being able to reach its
own origin and nothing user-visible happens until the next fetch
fails.

`installServerLivenessProbe` (defined in pgruntime/hub_control.py,
SERVER LIVENESS PROBE) fixes this by polling `./health` on the tab's
own origin.  On sustained failure it calls `ctrl.markSelfDead(...)`,
which puts `hubCtrl` into the same "down" state the "Shut down hub"
button produces — including firing `onShutdownAck`, so whatever
banner/handler the workbench page wires to that callback fires
immediately.

`./health` is deliberately page-relative.  A bare `/health` from a
page served at `/workbench/workbench.html` would hit the hub's own
`/health`, which stays up when the workbench dies and defeats the
probe.  `./health` resolves to `/workbench/health` (via hub) or
`/health` (direct), both of which reach the workbench's actual
`/health` handler.

WB_CLIENT_JS creates its `hubCtrl` inside a bottom IIFE and does not
expose it globally, so the probe has to be attached at ctrl
construction time.  `_WIRE_LIVENESS_PROBE_JS` does this by wrapping
`createHubControl`: every ctrl this page builds gets a probe, and no
call site in WB_CLIENT_JS needs to know the probe exists.  The
wrapper preserves `createHubControl`'s contract (same args, same
return value) and is a no-op if either function is missing.

A fallback banner is injected at page load and shown on the
`pgkit-self-dead` window event (dispatched by markSelfDead).  It is
a last-resort visual: if wb_client already renders a banner keyed
off `isConnected()` / `onShutdownAck`, the user sees that banner
too; if not, the fallback ensures the user sees *something*.  Both
surfaces say the same thing, so having both is not confusing.

REANIMATION — RELOAD WHEN THE SERVER COMES BACK
===============================================
`workbench_playground.py` (see its REUSING AN EXISTING TAB
docstring) skips `webbrowser.open()` on startup if a browser tab
recently pinged us, so a Ctrl+C → restart loop does not spawn a
duplicate tab.  For that to be useful, the *existing* tab has to
bring itself back to life when the workbench server responds again.

The fallback-banner installer below attaches a background
reconnect poll on `pgkit-self-dead`: every 3 s it POSTs to
`./health`, and on a 2xx it calls `location.reload()`.  The
reloaded page connects a fresh WS to whatever hub is up at that
point and renders the live tab list.  The poll stops itself after
about 5 minutes of no response, so an abandoned tab does not poll
the port forever.

The poll reuses the same `./health` URL as the liveness probe, and
uses the mirror installed in `<head>` (LOG MIRRORING below) to
report "server back; reloading" to the terminal — so the user can
see in the terminal that the reanimation actually fired.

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

The liveness probe uses the mirror as its primary diagnostic
channel: its `console.warn` at install ("liveness probe starting:
POST ./health …") and on each probe failure show up in the terminal
that ran the workbench, so you can see exactly what URL the probe is
polling and whether it is failing for the right reason.  This is
essential when debugging why a probe does or does not fire — if the
"starting" line never appears, the wrapper did not run; if "failure
1/2" appears but "failure 2/2" does not, the server recovered; if
both appear but no banner shows, the banner UI is not wired to
`onShutdownAck` / `isConnected()` and the fallback banner is what
the user sees.  The reanimation poll's "server back; reloading" line
uses the same channel for the same reason.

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

import json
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


# Wires the server liveness probe onto every hubCtrl this page builds,
# using the correct relative URL.  See this module's docstring,
# LIVENESS PROBE WIRING.
#
# Why a wrapper and not an explicit `installServerLivenessProbe(hubCtrl)`
# at WB_CLIENT_JS's call site: WB_CLIENT_JS builds its hubCtrl inside
# a bottom IIFE and does not expose it globally, and WB_CLIENT_JS is
# out of this module's edit scope.  Wrapping `createHubControl` is
# the cleanest way to attach the probe without that edit and without
# assuming anything about WB_CLIENT_JS's internal structure — every
# ctrl the page makes gets a probe, from any call site, forever.
#
# `url: "./health"` is passed explicitly (matching hub_control.py's
# default) so the probe is correct regardless of whether a future
# edit changes the default.  A bare "/health" would hit the hub's
# own endpoint (page origin is the hub, not the workbench) and never
# fail — that was the bug the previous attempt shipped.
#
# The try/catch around installServerLivenessProbe is defence in
# depth: installServerLivenessProbe itself throws only on a missing
# markSelfDead, which cannot happen on a ctrl this page just
# created.  But if a future refactor makes it stricter, a probe-
# installation failure must not break the workbench UI — hence the
# console.error fallback so the failure still reaches the mirror
# and the terminal.
_WIRE_LIVENESS_PROBE_JS = r"""
(function wireWorkbenchLivenessProbe() {
  if (typeof createHubControl !== "function") return;
  if (typeof installServerLivenessProbe !== "function") return;
  var _origCreateHubControl = createHubControl;
  createHubControl = function (opts) {
    var ctrl = _origCreateHubControl(opts);
    try {
      installServerLivenessProbe(ctrl, { url: "./health" });
    } catch (e) {
      try {
        console.error(
          "[workbench] liveness probe install failed:", e
        );
      } catch (_) {}
    }
    return ctrl;
  };
})();
"""


# Fallback banner shown when the liveness probe declares the
# workbench's backing server dead.  Belt-and-suspenders: if
# wb_client already renders a banner keyed off isConnected() /
# onShutdownAck, the user sees that too; if not, this ensures the
# user sees *something*.  Both say the same thing, so having both is
# not confusing.
#
# The event `pgkit-self-dead` is dispatched by markSelfDead in
# hub_control.py; the listener is page-scoped and additive so it
# cannot conflict with any existing wb_client banner.
#
# REANIMATION
# ===========
# `show()` also starts a background reconnect poll.  See this
# module's docstring, REANIMATION — RELOAD WHEN THE SERVER COMES
# BACK.  The poll POSTs `./health` every 3 s; on the first 2xx it
# reloads the page, which reconnects a fresh WS to whatever hub is
# currently up.  Stops itself after ~5 minutes (100 attempts) so an
# abandoned tab does not poll forever.
#
# The `pgkit_self_dead_reconnect` guard is deliberately separate
# from `__pgkitSelfDeadBannerInstalled` so the poll cannot be
# restarted by a second `pgkit-self-dead` event even if the banner
# installer somehow ran twice — the poll's own recursion is the
# only thing that ever schedules itself after the first call.
_FALLBACK_BANNER_JS = r"""
(function installFallbackBanner() {
  if (window.__pgkitSelfDeadBannerInstalled) return;
  window.__pgkitSelfDeadBannerInstalled = true;

  function makeBanner() {
    var b = document.createElement("div");
    b.id = "__pgkitSelfDeadBanner";
    b.style.cssText = (
      "display:none;position:fixed;top:0;left:0;right:0;" +
      "z-index:2147483647;background:#3a1212;color:#ffb0bc;" +
      "padding:10px 16px;text-align:center;" +
      "font:700 12px/1.4 'JetBrains Mono','Fira Code',monospace;" +
      "letter-spacing:0.04em;border-bottom:2px solid #ff5a69;" +
      "box-shadow:0 2px 12px rgba(0,0,0,0.6);"
    );
    b.textContent = (
      "This workbench's server has stopped.  "
      + "The page will reload automatically when the server "
      + "returns.  If you closed the workbench process, restart "
      + "it with `python workbench_playground.py`."
    );
    return b;
  }

  function startReconnectPoll() {
    if (window.__pgkitReconnectPollStarted) return;
    window.__pgkitReconnectPollStarted = true;

    // 100 * 3 s = 5 min.  Long enough to survive a slow restart,
    // short enough that an abandoned tab does not keep polling.
    var attempts = 0;
    var MAX_ATTEMPTS = 100;

    async function poll() {
      attempts++;
      if (attempts > MAX_ATTEMPTS) {
        try {
          console.warn(
            "[liveness probe] reconnect poll exhausted after "
            + MAX_ATTEMPTS + " attempts; giving up"
          );
        } catch (_) {}
        return;
      }
      try {
        var res = await fetch("./health", {
          method:  "POST",
          headers: { "Content-Type": "application/json" },
          body:    "{}",
          cache:   "no-store",
        });
        if (res.ok) {
          try {
            console.warn(
              "[liveness probe] server back; reloading to reconnect"
            );
          } catch (_) {}
          // Give the mirror one microtask to POST the log line
          // before navigation tears the page down.  A 100 ms
          // delay is invisible to the user and reliably flushes
          // the fetch on every browser we've tested.
          setTimeout(function () { location.reload(); }, 100);
          return;
        }
      } catch (_) { /* still down */ }
      setTimeout(poll, 3000);
    }

    // First attempt 3 s after the banner shows — the server is
    // already known dead, so no point probing immediately.
    setTimeout(poll, 3000);
  }

  function show() {
    var existing = document.getElementById("__pgkitSelfDeadBanner");
    if (existing) {
      existing.style.display = "block";
    } else {
      var b = makeBanner();
      (document.body || document.documentElement).appendChild(b);
      b.style.display = "block";
    }
    startReconnectPoll();
  }

  // Attach as soon as <body> exists.  A no-op if markSelfDead never
  // fires; a visible banner the moment it does.
  if (document.body) {
    window.addEventListener("pgkit-self-dead", show);
  } else {
    document.addEventListener("DOMContentLoaded", function () {
      window.addEventListener("pgkit-self-dead", show);
    });
  }
})();
"""


def render(startup_playgrounds=None):
    """Assemble the workbench HTML page.

    `startup_playgrounds` is the list of playground names to embed as
    `window.__wbStartupPlaygrounds` for WB_CLIENT_JS's
    `wbProcessStartupPlaygrounds` to consume on load.  Pass an empty
    list (or None) to disable startup-open behaviour.  See
    workbench_playground.py's module docstring, STARTUP PLAYGROUNDS.
    """
    startup_json = json.dumps(list(startup_playgrounds or []))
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
        + "window.__wbStartupPlaygrounds = " + startup_json + ";\n"
        + HUB_CONTROL_JS            + "\n"
        + HUB_MANAGE_UI_JS          + "\n"
        + _WIRE_LIVENESS_PROBE_JS   + "\n"
        + WB_CLIENT_JS              + "\n"
        + _FALLBACK_BANNER_JS       + "\n"
        + "</script>\n"
        "</body>\n</html>\n"
    )