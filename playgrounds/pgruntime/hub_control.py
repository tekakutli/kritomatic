"""pgruntime.hub_control — shared client-side hub control + workbench-open helpers.

Serves the JS string `HUB_CONTROL_JS`, which is concatenated into the
body `<script>` of both `remote_panel` and `workbench` pages *before*
their own page scripts.  Both pages are classic-script pages (not ES
modules); the shared snippet simply declares its API as top-level
functions, which become available to the page scripts that follow.

WHY NOT AN ES MODULE?
=====================
The playground pages use ES modules through `/modules/`, which is
served by each playground's own server.  `remote_panel` and
`workbench` are not playgrounds: their HTML is a single concatenated
`<script>` block, and every symbol they use (rpLog, flashStatus, rp*)
is defined by top-level function declarations.  Adding a module
loader to those two pages would mean re-importing every existing
symbol as a module import — a refactor with no benefit.  The shared
snippet follows the classic-script model the pages already use.

WHY PGRUNTIME, NOT PGKIT?
=========================
pgkit is the transport/shell layer (server, WS hub, HTML shell, log
mirroring).  pgruntime is the playground-runtime shared surface.  The
"open a playground in the workbench if running, else in a new tab"
convenience is a user-facing behavior — it uses the hub's management
WS to discover and launch playgrounds, but it is not a hub-protocol
primitive.  Placing it in pgruntime keeps it adjacent to the other
helpers playground-adjacent tooling uses (daemon client, ports,
event bus).  pgkit stays lean by contract.

WHAT IS EXPORTED
================
    createHubControl(opts)          — live control object
    installServerLivenessProbe(ctrl, opts)
                                    — tab-side self-probe; detects
                                      that the page's own backing
                                      server has died and puts the
                                      ctrl into the same "down"
                                      state `shutdown_hub` produces
    openInWorkbench(pg, ctx)        — pure helper, returns Window|null
    openInNewTab(pg, ctx)           — pure helper, returns Window|null
    openPlayground(pg, ctx)         — try workbench first, then new tab
    launchAndOpen(name, ctrl, opts) — start (if needed), then open

The control object returned by `createHubControl` opens a listener-
panel WS (`{type:"hello", role:"panel"}`) to the hub, owns its
reconnect logic, and exposes:

    getPlaygrounds()      last broadcast `playgrounds` list
    isConnected()         WS is open
    hubHttpBase()         "http://127.0.0.1:8780" (or null)
    findPlayground(name)  registration or null
    findLauncherFor(name) launcher registration whose .available
                          contains name, or null

    startPlayground(name, {timeoutMs?})    Promise<registration>
    stopPlayground(name)                    Promise<{success, message}>
    restartPlayground(name, {timeoutMs?})   Promise<registration>
    killPlayground(name, hard)              Promise<{success, message}>
    shutdownHub()                           Promise<{success, message}>

    markSelfDead(reason)  puts the ctrl into the "down" state that
                          shutdown_ack produces.  See
                          SELF-DEAD STATE below.  Idempotent; safe
                          to call more than once.
    close()               stop WS, disable reconnect

`startPlayground` awaits both the launcher_result and the resulting
`playgrounds` broadcast, so callers can immediately use the returned
registration.  It rejects on: hub not connected, launcher rejected,
timeout waiting for registration.  The other commands resolve to
`{success, message}` and never reject — callers get uniform error
reporting without try/catch.

The listener-panel WS is the same one that `remote_panel` and
`workbench` opened ad-hoc before this module existed.  The wire
protocol is unchanged — the hub treats it exactly as before.

CONNECTED-STATE CORRECTNESS
===========================
`state.connected` is what `isConnected()` returns.  It is set to
`true` on the WS `open` event and `false` on the WS `close` event.

The `shutdown_ack` path — where the hub acknowledged our own
`shutdown_hub` request — used to leave `state.connected` `true`,
because the WS close event was guarded by
`if (state.socket !== sock) return;` and the shutdown handler had
already nulled `state.socket` before the close event fired.  That
meant a caller that checked `isConnected()` after the hub had shut
down was told "yes", and any UI keyed off that fact showed
playgrounds that no longer existed.

`shutdown_ack` now sets `state.connected = false` explicitly before
closing the socket.  `isConnected()` returns `false` from the moment
the ack is processed; the Manage modal shows "not connected" on its
next render, the workbench's `+` button tooltip switches to the
"hub not up yet" text, and the workbench banner shows the hub-down
message immediately.

SELF-DEAD STATE
===============
The browser tab lives inside a page served by the workbench's *own*
Python process, not by the hub.  When you `kill` the workbench
process from a terminal:

  · the hub stays up (different process),
  · the hub's WS to this tab stays open (same tab, same socket —
    the TCP stack has no idea the process behind the page's HTTP
    server is gone),
  · the hub never removes `workbench` from its `playgrounds` list,
  · no `shutdown_ack`, no `onDisconnected`, no state change.

So the only observer that can tell the workbench server has died is
the tab itself.  `installServerLivenessProbe` fixes this by polling
a cheap endpoint on the tab's own origin; on sustained failure it
calls `ctrl.markSelfDead(reason)`, which performs the same state
transition `shutdown_ack` performs AND fires the same callbacks
(`opts.onShutdownAck` and `opts.onSelfDead`), so every existing UI
that reacts to "hub went away" — the Manage modal's disconnected
row, the workbench banner keyed off `isConnected()`, the `+` button
tooltip, any `onShutdownAck` handler — reacts to this identically.
Nothing else needs to change on the page.

`markSelfDead` does NOT fire `opts.onDisconnected`.  `onDisconnected`
is reserved for the transient-WS-close case that will trigger a
reconnect attempt; a dead backing server is not recoverable without
a page reload, so firing it would only mislead any UI that renders
"reconnecting…" on that callback.

REANIMATION AFTER A USER-TRIGGERED SHUTDOWN-HUB
===============================================
`markSelfDead` is idempotent for the `onShutdownAck` and
`onSelfDead` callbacks, but ALWAYS dispatches
`window.pgkit-self-dead`.  This second dispatch matters for the
"shut down hub from Manage, then restart the workbench CLI"
sequence:

  1. User clicks "Shut down hub" in the workbench's ⚙ Manage
     modal.  The hub acknowledges (`shutdown_ack`), the ctrl
     transitions to `state.shuttingDown = true`, the workbench
     page shows "⚠ Hub is not running…".  All correct — the hub
     is gone.
  2. User Ctrl+C's `workbench_playground.py`.  The workbench
     server dies.  The tab's liveness probe polls `./health`
     (hub-proxied, so `8780/workbench/health`) — already failing
     since step 1, since the hub is what proxies the URL.  After
     `failuresToDie` consecutive failures the probe calls
     `ctrl.markSelfDead(...)`.  This is the SECOND call —
     `state.shuttingDown` was already true from step 1.
  3. Without the re-dispatch below, this second `markSelfDead`
     would early-return, the `pgkit-self-dead` event would never
     fire, the fallback banner's reconnect poll would never start,
     and the tab would never reanimate.  The tab would sit on
     "⚠ Hub is not running…" forever, even after the workbench
     came back up with a fresh hub.
  4. With the re-dispatch, the reconnect poll runs.  User restarts
     `workbench_playground.py`.  New hub on 8780, new workbench
     server on 8781.  Poll's next `./health` succeeds (hub proxies
     to the fresh workbench server) → `location.reload()` → the
     tab "reanimates" and connects to the new hub.

The reconnect poll's own idempotency guard
(`window.__pgkitReconnectPollStarted`) and the fallback banner's
installer guard (`window.__pgkitSelfDeadBannerInstalled`) make
repeat dispatches harmless — the event listener attaches once and
the poll starts once, regardless of how many `markSelfDead` calls
precede them.

THE PROBE URL — WHY `./health`, NOT `/health`
=============================================
The workbench's HTML is served through the pgkit hub: the console
prints `open http://127.0.0.1:8780/workbench/workbench.html`.  The
page's origin is therefore `127.0.0.1:8780` (the hub), not
`127.0.0.1:8781` (the workbench process).  A fetch to `/health`
resolves to `http://127.0.0.1:8780/health` — the hub's own health
endpoint — which stays up when the workbench dies.  The default
`./health` is page-relative, so it resolves to:

    page at /workbench/workbench.html → /workbench/health
                                       → hub proxy → 8781/health
    page at /workbench.html           → /health
                                       → 8781/health

In both cases the fetch actually reaches the workbench process (via
hub proxy, or directly), so its failure genuinely means the workbench
process is gone.
"""

HUB_CONTROL_JS = r"""
/* ==========================================================================
   HUB CONTROL — shared between remote_panel and workbench
   ==========================================================================
   Concatenated into the body <script> block of both pages, before
   their own page scripts.  All exports are top-level function
   declarations so the page scripts that follow (also classic scripts)
   can call them unqualified.  See pgruntime/hub_control.py for the
   design rationale.
   ========================================================================== */

function createHubControl(opts) {
  opts = opts || {};

  var state = {
    socket:          null,
    url:             null,
    connected:       false,
    reconnectMs:     1000,
    reconnectTimer:  null,
    playgrounds:     [],
    shuttingDown:    false,
    pendingLauncher: new Map(),
    pendingShutdown: null,
    waiters:         [],
  };

  function logError(text) {
    try { console.error("[hub_control] " + text); } catch (_) {}
    if (typeof opts.onError === "function") {
      try { opts.onError(text); } catch (_) {}
    }
  }

  function deriveUrl() {
    if (opts.hubUrl) return opts.hubUrl;
    try {
      var u = new URL("/__hub_ws", document.baseURI);
      u.protocol = (u.protocol === "https:") ? "wss:" : "ws:";
      return u.toString();
    } catch (e) {
      return null;
    }
  }

  function connect() {
    if (state.reconnectTimer) {
      clearTimeout(state.reconnectTimer);
      state.reconnectTimer = null;
    }
    if (state.socket) {
      try { state.socket.close(); } catch (e) {}
      state.socket = null;
    }
    if (state.shuttingDown) return;
    if (!state.url) state.url = deriveUrl();
    if (!state.url) return;

    var sock;
    try { sock = new WebSocket(state.url); }
    catch (e) { scheduleReconnect(); return; }
    state.socket = sock;

    sock.addEventListener("open", function () {
      if (state.socket !== sock) return;
      state.connected = true;
      state.reconnectMs = 1000;
      try {
        sock.send(JSON.stringify({ type: "hello", role: "panel" }));
      } catch (e) {}
      if (typeof opts.onConnected === "function") {
        try { opts.onConnected(); } catch (_) {}
      }
    });

    sock.addEventListener("message", function (ev) {
      if (state.socket !== sock) return;
      var msg;
      try { msg = JSON.parse(ev.data); } catch (e) { return; }
      handleMessage(msg);
    });

    sock.addEventListener("close", function () {
      if (state.socket !== sock) return;
      state.connected = false;
      state.playgrounds = [];
      if (typeof opts.onDisconnected === "function") {
        try { opts.onDisconnected(); } catch (_) {}
      }
      if (!state.shuttingDown) scheduleReconnect();
    });

    sock.addEventListener("error", function () {});
  }

  function scheduleReconnect() {
    if (state.shuttingDown) return;
    if (state.reconnectTimer) return;
    state.reconnectTimer = setTimeout(function () {
      state.reconnectTimer = null;
      connect();
    }, state.reconnectMs);
    state.reconnectMs = Math.min(state.reconnectMs * 2, 10000);
  }

  function handleMessage(msg) {
    var t = msg.type;

    if (t === "playgrounds") {
      state.playgrounds = msg.playgrounds || [];
      if (typeof opts.onPlaygrounds === "function") {
        try { opts.onPlaygrounds(state.playgrounds); }
        catch (e) { logError("onPlaygrounds threw: " + e); }
      }
      /* Resolve waiters whose playground now exists. */
      for (var i = state.waiters.length - 1; i >= 0; i--) {
        var w = state.waiters[i];
        var reg = state.playgrounds.find(function (p) {
          return p.name === w.name && p.role === "playground";
        });
        if (reg) {
          clearTimeout(w.timeoutId);
          state.waiters.splice(i, 1);
          try { w.resolve(reg); } catch (_) {}
        }
      }
      return;
    }

    if (t === "launcher_result") {
      if (typeof opts.onLauncherResult === "function") {
        try { opts.onLauncherResult(msg); } catch (_) {}
      }
      var rid = msg.request_id;
      if (rid && state.pendingLauncher.has(rid)) {
        var p = state.pendingLauncher.get(rid);
        state.pendingLauncher.delete(rid);
        if (msg.success) {
          try { p.resolve(msg); } catch (_) {}
        } else {
          try { p.reject(new Error(msg.message || "launcher failed")); }
          catch (_) {}
        }
      }
      return;
    }

    if (t === "kill_result") {
      if (typeof opts.onKillResult === "function") {
        try { opts.onKillResult(msg); } catch (_) {}
      }
      return;
    }

    if (t === "shutdown_ack") {
      if (typeof opts.onShutdownAck === "function") {
        try { opts.onShutdownAck(); } catch (_) {}
      }
      if (state.pendingShutdown) {
        var finish = state.pendingShutdown.finish;
        state.pendingShutdown = null;
        if (finish) finish({ success: true, message: "hub is shutting down" });
      }
      // Mark disconnected explicitly.  See pgruntime/hub_control.py's
      // CONNECTED-STATE CORRECTNESS.  Without this line, isConnected()
      // returns true after the hub has told us it is going away,
      // because the WS close handler early-returns when state.socket
      // has already been nulled below.
      state.connected = false;
      state.shuttingDown = true;
      if (state.socket) {
        try { state.socket.close(); } catch (_) {}
        state.socket = null;
      }
      return;
    }

    if (t === "shutdown") {
      /* Unsolicited: hub is telling us it's going away even though we
         did not send shutdown_hub. */
      if (state.pendingShutdown) {
        var f2 = state.pendingShutdown.finish;
        state.pendingShutdown = null;
        if (f2) f2({ success: true, message: "hub is shutting down" });
      }
      state.connected = false;
      state.shuttingDown = true;
      if (state.socket) {
        try { state.socket.close(); } catch (_) {}
        state.socket = null;
      }
      return;
    }
  }

  function send(obj) {
    var s = state.socket;
    if (!s || s.readyState !== WebSocket.OPEN) return false;
    try { s.send(JSON.stringify(obj)); return true; }
    catch (e) { return false; }
  }

  function genReqId() {
    return "hub-" + Math.random().toString(36).slice(2, 10);
  }

  function waitForPlayground(name, timeoutMs) {
    return new Promise(function (resolve, reject) {
      var existing = state.playgrounds.find(function (p) {
        return p.name === name && p.role === "playground";
      });
      if (existing) { resolve(existing); return; }
      var w = { name: name, resolve: resolve, reject: reject, timeoutId: null };
      w.timeoutId = setTimeout(function () {
        var idx = state.waiters.indexOf(w);
        if (idx >= 0) state.waiters.splice(idx, 1);
        reject(new Error("playground " + name + " did not register within "
                         + timeoutMs + "ms"));
      }, timeoutMs);
      state.waiters.push(w);
    });
  }

  function launcherCommand(kind, name, timeoutMs) {
    timeoutMs = timeoutMs || 10000;
    return new Promise(function (resolve, reject) {
      var request_id = genReqId();
      var timeoutId = setTimeout(function () {
        if (state.pendingLauncher.has(request_id)) {
          state.pendingLauncher.delete(request_id);
          reject(new Error("launcher did not respond within "
                           + timeoutMs + "ms"));
        }
      }, timeoutMs);
      state.pendingLauncher.set(request_id, {
        resolve: function (m) { clearTimeout(timeoutId); resolve(m); },
        reject:  function (e) { clearTimeout(timeoutId); reject(e); },
        name: name,
        action: kind,
      });
      var ok = send({ type: kind, name: name, request_id: request_id });
      if (!ok) {
        clearTimeout(timeoutId);
        state.pendingLauncher.delete(request_id);
        reject(new Error("hub not connected"));
      }
    });
  }

  var api = {
    getPlaygrounds: function () { return state.playgrounds; },
    isConnected:    function () { return state.connected; },

    hubHttpBase: function () {
      if (!state.url) return null;
      try {
        var u = new URL(state.url);
        var proto = (u.protocol === "wss:") ? "https:" : "http:";
        return proto + "//" + u.host;
      } catch (e) { return null; }
    },

    findPlayground: function (name) {
      for (var i = 0; i < state.playgrounds.length; i++) {
        var p = state.playgrounds[i];
        if (p.name === name && p.role === "playground") return p;
      }
      return null;
    },

    findLauncherFor: function (name) {
      for (var i = 0; i < state.playgrounds.length; i++) {
        var p = state.playgrounds[i];
        if (p.role !== "launcher") continue;
        if ((p.available || []).indexOf(name) >= 0) return p;
      }
      return null;
    },

    startPlayground: async function (name, opts2) {
      opts2 = opts2 || {};
      var existing = api.findPlayground(name);
      if (existing) return existing;
      await launcherCommand("launcher_start", name);
      return await waitForPlayground(name, opts2.timeoutMs || 15000);
    },

    stopPlayground: function (name) {
      return new Promise(function (resolve) {
        if (!state.connected) {
          resolve({ success: false, message: "hub not connected" });
          return;
        }
        var ok = send({
          type: "launcher_stop",
          name: name,
          request_id: genReqId(),
        });
        resolve(ok
          ? { success: true,  message: "stop sent" }
          : { success: false, message: "send failed" });
      });
    },

    restartPlayground: async function (name, opts2) {
      opts2 = opts2 || {};
      await launcherCommand("launcher_restart", name);
      return await waitForPlayground(name, opts2.timeoutMs || 15000);
    },

    killPlayground: function (name, hard) {
      return new Promise(function (resolve) {
        if (!state.connected) {
          resolve({ success: false, message: "hub not connected" });
          return;
        }
        var ok = send({ type: "kill", name: name, hard: !!hard });
        resolve(ok
          ? { success: true,  message: "kill sent" }
          : { success: false, message: "send failed" });
      });
    },

    shutdownHub: function () {
      return new Promise(function (resolve) {
        if (!state.connected) {
          resolve({ success: false, message: "hub not connected" });
          return;
        }
        if (state.shuttingDown) {
          resolve({ success: false, message: "already shutting down" });
          return;
        }
        if (state.pendingShutdown) {
          resolve({ success: false, message: "shutdown already in flight" });
          return;
        }
        state.shuttingDown = true;
        var done = false;
        var timeoutId = null;
        function finish(result) {
          if (done) return;
          done = true;
          if (timeoutId) { clearTimeout(timeoutId); timeoutId = null; }
          state.pendingShutdown = null;
          if (!result.success) state.shuttingDown = false;
          resolve(result);
        }
        timeoutId = setTimeout(function () {
          finish({
            success: false,
            message: "no acknowledgment from hub within 5s",
          });
        }, 5000);
        state.pendingShutdown = { finish: finish };
        var ok = send({ type: "shutdown_hub" });
        if (!ok) finish({ success: false, message: "hub not connected" });
      });
    },

    /* Put the control into the same "down" state shutdown_ack puts it
       into, AND fire the same callbacks shutdown_ack fires.  Used by
       installServerLivenessProbe when the page's own backing server
       has gone away.  See pgruntime/hub_control.py's SELF-DEAD STATE.

       Firing onShutdownAck (not just the state change) is essential:
       the workbench page's banner UI is keyed off that callback, not
       just off polling isConnected().  Firing it here makes a dead
       backing server trigger the same banner a user-triggered
       "Shut down hub" produces.

       Does NOT fire onDisconnected — see SELF-DEAD STATE for why.

       Idempotent for state transitions and for the onShutdownAck /
       onSelfDead callbacks — a second call after state.shuttingDown
       is already true skips them.  But pgkit-self-dead is ALWAYS
       dispatched, because the workbench's reanimation poll needs it
       even when the ctrl is already shutting down from a prior
       user-triggered shutdown_hub.  See SELF-DEAD STATE /
       REANIMATION AFTER A USER-TRIGGERED SHUTDOWN-HUB. */
    markSelfDead: function (reason) {
      reason = reason || "self-dead";
      var firstCall = !state.shuttingDown;
      try {
        console.warn("[hub_control] markSelfDead: " + reason
                     + (firstCall ? "" : " (already shutting down)"));
      } catch (_) {}
      if (firstCall) {
        if (typeof opts.onShutdownAck === "function") {
          try { opts.onShutdownAck(); } catch (_) {}
        }
        if (typeof opts.onSelfDead === "function") {
          try { opts.onSelfDead(reason); } catch (_) {}
        }
      }
      // Always dispatch — see SELF-DEAD STATE / REANIMATION AFTER A
      // USER-TRIGGERED SHUTDOWN-HUB.  The workbench's reconnect poll
      // (workbench_html.py, _FALLBACK_BANNER_JS) is subscribed to
      // this event and must fire even when state.shuttingDown is
      // already true.
      try {
        window.dispatchEvent(new Event("pgkit-self-dead"));
      } catch (_) {}
      state.connected = false;
      state.shuttingDown = true;
      state.playgrounds = [];
      if (state.reconnectTimer) {
        clearTimeout(state.reconnectTimer);
        state.reconnectTimer = null;
      }
      if (state.socket) {
        try { state.socket.close(); } catch (_) {}
        state.socket = null;
      }
    },

    close: function () {
      state.shuttingDown = true;
      if (state.reconnectTimer) {
        clearTimeout(state.reconnectTimer);
        state.reconnectTimer = null;
      }
      if (state.socket) {
        try { state.socket.close(); } catch (e) {}
        state.socket = null;
      }
    },
  };

  connect();
  return api;
}

/* ==========================================================================
   SERVER LIVENESS PROBE — detect a dead backing process from the tab.

   The tab is served by the workbench's own Python process.  The WS to
   the hub lives in a *different* process, so a CLI kill of the
   workbench does not surface as a WS close and the page has no idea
   anything happened until its next HTTP call to its own origin fails.

   This helper polls a cheap endpoint on the tab's own origin.  On
   `failuresToDie` consecutive failures it calls
   `ctrl.markSelfDead(reason)`, which puts the ctrl into the same
   state `shutdown_ack` puts it into AND fires the same callbacks
   (`onShutdownAck`, `onSelfDead`).  Every existing UI keyed off
   `isConnected()` or off those callbacks reacts identically to a
   user-triggered "shut down hub".

   Usage (one line, immediately after createHubControl):

       var hubCtrl = createHubControl({ ... });
       installServerLivenessProbe(hubCtrl);

   Default url is `./health` — page-relative so it correctly resolves
   to the workbench's own `/health` whether the page is served through
   the hub proxy (`/workbench/health`) or directly (`/health`).  A
   bare `/health` would resolve to the hub's own endpoint, which stays
   up when the workbench dies and defeats the probe.

   Options:
     url            probe URL (default "./health")
     intervalMs     between probes (default 1500)
     failuresToDie  consecutive failures to declare dead (default 2)
     timeoutMs      per-probe timeout (default 1000)

   Returns { stop, probeNow, isAlive }.
   ========================================================================== */

function installServerLivenessProbe(ctrl, opts) {
  opts = opts || {};

  if (!ctrl || typeof ctrl.markSelfDead !== "function") {
    throw new Error(
      "installServerLivenessProbe: ctrl.markSelfDead required"
    );
  }

  var url           = opts.url           || "./health";
  var intervalMs    = opts.intervalMs    || 1500;
  var failuresToDie = opts.failuresToDie || 2;
  var timeoutMs     = opts.timeoutMs     || 1000;

  var failures = 0;
  var dead     = false;
  var timer    = null;
  var hasAbort = (typeof AbortController === "function");

  try {
    console.warn(
      "[liveness probe] starting: POST " + url
      + " every " + intervalMs + "ms, "
      + failuresToDie + " failure(s) to declare dead"
    );
  } catch (_) {}

  function schedule() {
    if (dead) return;
    timer = setTimeout(probe, intervalMs);
  }

  async function probe() {
    timer = null;
    if (dead) return;

    var abortCtrl  = null;
    var abortTimer = null;

    try {
      if (hasAbort) {
        abortCtrl  = new AbortController();
        abortTimer = setTimeout(function () {
          try { abortCtrl.abort(); } catch (_) {}
        }, timeoutMs);
      }

      var res = await fetch(url, {
        method:  "POST",
        headers: { "Content-Type": "application/json" },
        body:    "{}",
        cache:   "no-store",
        signal:  abortCtrl ? abortCtrl.signal : undefined,
      });

      if (!res.ok) {
        throw new Error("HTTP " + res.status);
      }

      // The endpoint returns JSON {success:true, healthy:true,
      // role:"workbench"}.  Verifying the shape catches the
      // pathological case where the hub serves some 200 fallback page
      // instead of the workbench's real /health — a raw body read
      // that fails JSON.parse is the same signal as a transport
      // failure: not us, treat as down.
      var data;
      try {
        data = await res.json();
      } catch (e) {
        throw new Error("non-JSON response from " + url);
      }
      if (!data || data.success !== true) {
        throw new Error(
          "unexpected /health body: " + JSON.stringify(data)
        );
      }

      if (failures > 0) {
        try {
          console.log(
            "[liveness probe] recovered after "
            + failures + " failure(s)"
          );
        } catch (_) {}
      }
      failures = 0;
    } catch (e) {
      failures += 1;
      try {
        console.warn(
          "[liveness probe] failure "
          + failures + "/" + failuresToDie + ": "
          + (e && e.message ? e.message : String(e))
        );
      } catch (_) {}
      if (failures >= failuresToDie) {
        dead = true;
        try {
          ctrl.markSelfDead(
            "server liveness probe failed " + failures + "x: "
            + (e && e.message ? e.message : String(e))
          );
        } catch (_) {}
        return;
      }
    } finally {
      if (abortTimer) clearTimeout(abortTimer);
    }

    schedule();
  }

  /* Do not probe immediately: give the page a paint cycle and a
     chance for the server to settle before the first check.  A dead
     server on page load is not the scenario this probe is for — the
     server must have been alive long enough to serve the page. */
  schedule();

  return {
    stop: function () {
      dead = true;
      if (timer) { clearTimeout(timer); timer = null; }
    },
    probeNow: probe,
    isAlive: function () { return !dead; },
  };
}

/* ==========================================================================
   OPEN HELPERS — pure, no state
   ========================================================================== */

function openInWorkbench(pg, ctx) {
  ctx = ctx || {};
  if (!pg || !pg.name) return null;
  if (!ctx.hubBase) return null;
  var wb = null;
  var list = ctx.playgrounds || [];
  for (var i = 0; i < list.length; i++) {
    var p = list[i];
    if (p.role === "panel" && p.name === "workbench") { wb = p; break; }
  }
  if (!wb) return null;
  var wbHtml = wb.html_file || "workbench.html";
  var target = ctx.targetWindow || "workbench";
  var url = ctx.hubBase + "/workbench/" + wbHtml
          + "#" + encodeURIComponent(pg.name);
  try { return window.open(url, target); }
  catch (e) { return null; }
}

function openInNewTab(pg, ctx) {
  ctx = ctx || {};
  if (!pg || !pg.name) return null;
  if (!ctx.hubBase) return null;
  var html = pg.html_file || (pg.name + "_playground.html");
  var url = ctx.hubBase + "/" + pg.name + "/" + html;
  try { return window.open(url, "_blank"); }
  catch (e) { return null; }
}

function openPlayground(pg, ctx) {
  return openInWorkbench(pg, ctx) || openInNewTab(pg, ctx);
}

async function launchAndOpen(name, ctrl, opts) {
  opts = opts || {};
  var pg = ctrl.findPlayground(name);
  if (!pg) {
    pg = await ctrl.startPlayground(name, { timeoutMs: opts.timeoutMs });
  }
  var ctx = {
    playgrounds:  ctrl.getPlaygrounds(),
    hubBase:      ctrl.httpBase ? ctrl.httpBase() : ctrl.hubHttpBase(),
    targetWindow: opts.targetWindow,
  };
  var win = null;
  if (opts.preferWorkbench !== false) {
    win = openInWorkbench(pg, ctx);
  }
  if (!win) win = openInNewTab(pg, ctx);
  return { pg: pg, win: win };
}
"""