# workbench/workbench_playground.py
"""Workbench — iframe tab container + playground launcher.

    python workbench/workbench_playground.py

Serves the workbench HTML at http://127.0.0.1:8781/workbench.html
and registers with the hub as `role="panel"` (not killable).

Additionally exposes three HTTP routes that the workbench page uses
to discover and start playgrounds, and to check its own server is
alive:

    POST /catalog   → {"success": true, "playgrounds": [{name, entry}, ...]}
                      Discovered by pkgutil.iter_modules over the
                      playgrounds/ directory.  Excludes packages
                      without a matching `<name>/<name>_playground.py`
                      file (so panels like remote_panel and this
                      workbench are omitted, and so are
                      non-playground directories like pgkit,
                      pgruntime, shared_cable_room).

    POST /start     → spawns `python <entry>` as a subprocess and
                      returns {"success": true, "pid": N}.
                      Detached via start_new_session=True so the
                      workbench tab can be closed without killing
                      the playground.  Does a fast-crash check
                      (proc.wait with a 300 ms timeout): if the
                      subprocess dies in that window (missing
                      dependency, syntax error, port already in use
                      — all happen within the first ~200 ms of
                      Python startup), returns {"success": false,
                      stderr: "..."} so the client can show the
                      failure reason.  If it's still alive at 300 ms
                      it is returned as success; the browser's own
                      registration poll handles the rest.

    POST /health    → {"success": true, "healthy": true,
                       "role": "workbench"}
                      Trivial liveness endpoint.  Polled by the
                      page's `installServerLivenessProbe` (see
                      pgruntime/hub_control.py, SERVER LIVENESS
                      PROBE) every couple of seconds.  If a
                      sustained run of probes fails, the tab knows
                      its own backing process is gone and puts its
                      hubCtrl into the same "down" state the
                      "Shut down hub" button produces.

STARTUP PLAYGROUNDS (--auto-open)
=================================
`--auto-open` reads `startup_playgrounds.txt` (located next to this
file) and starts/opens the listed playgrounds in the workbench as
soon as the page loads — the CLI equivalent of clicking +, picking
a name, and repeating.

The file format is one playground name per line.  Blank lines and
lines whose first non-whitespace character is `#` are skipped.
Duplicate names are collapsed (first occurrence wins), so line
order determines tab-creation order in the workbench.  Example:

    # workbench/startup_playgrounds.txt
    outpaint
    room
    # cable

Without `--auto-open`, the file is ignored — no startup
playgrounds are opened.  If `--auto-open` is passed but the file
does not exist, the server starts normally with a warning to
stderr.

Names are validated against the catalog before serving; unknown
names are warned about on stderr and skipped.  The server still
starts.

Valid names are embedded in the served HTML as
`window.__wbStartupPlaygrounds`.  WB_CLIENT_JS's
`wbProcessStartupPlaygrounds` reads the list once per page load,
waits up to 3 s for the hub WS to connect, then calls the same
`wbStartAndOpen` the + button uses for each name, in file order.

Start failures (playground crashed on launch, catalog changed
between startup and processing, hub offline and unable to come
back) surface through the existing workbench banner and the
terminal via the page's log mirror.  One failing name does not
abort the rest.

Re-processing on reload is safe: `wbStartAndOpen` is idempotent
for already-running playgrounds (it activates the tab instead of
restarting), so a reload caused by the hub-recovery path
converges to the same set of tabs.

SHUTDOWN BEHAVIOUR — SIGINT / SIGTERM
=====================================
Playgrounds started via POST /start run in their own session
(`start_new_session=True`), so they do not receive a Ctrl+C from
the terminal that launched the workbench.  Without an explicit
shutdown path, Ctrl+C on this process would:
  · interrupt the workbench's own serve_forever,
  · leave the hub running,
  · leave every spawned playground running as an orphan.

`_on_shutdown_signal` (installed for both SIGINT and SIGTERM in
`main()`) fixes this by mirroring the "Shut down hub" button's
effect (which sends `{type:"shutdown_hub"}` to the hub and cascades
to every registered playground): `_shutdown_hub_subprocess()` runs
`python -m pgkit.hub --shutdown` — the same invocation
`python run_all.py --shutdown-hub` uses — which asks the hub to
gracefully tell every registered playground to exit and then exit
itself.  Once that returns, `_terminate_spawned()` sweeps
`_spawned` for any playgrounds the hub did not catch (orphans
whose WS to the hub was already dead when the shutdown broadcast
arrived, or that never registered in the first place), sending
SIGTERM and escalating to SIGKILL after a few seconds.  Only then
does the handler raise `SystemExit` so the workbench's
serve_forever unwinds and the process exits.

`_SHUTTING_DOWN` is a one-shot guard: a second signal while the
first handler is running hits the flag and exits immediately, so
the user can escalate if the graceful shutdown is slow.

REUSING AN EXISTING TAB
=======================
A browser tab that already shows the workbench page does not need
a second tab opened next to it — but because the workbench page's
backing server is *this process*, a tab left over from a previous
run is dead.  Two cooperating changes solve this:

  1. **Server side (this file).** A ~/.pgkit/workbench_heartbeat
     file is refreshed on every request to `/health`, `/catalog`,
     and `/start`.  On startup, `_recent_tab_detected()` reads its
     mtime: if a tab was alive within `_RECENT_TAB_WINDOW_S` (30 s)
     we skip `webbrowser.open()` and print a hint.  The stale tab's
     own probe (see below) does the rest.

  2. **Client side (workbench_html.py, _FALLBACK_BANNER_JS).**
     When the liveness probe declares the server dead and
     `pgkit-self-dead` fires, the fallback banner starts a
     background poll of `./health`.  The moment a fresh server
     answers, the tab reloads — "reanimating" itself and
     reconnecting to the new hub.  No manual refresh.

Together: Ctrl+C, then `python workbench_playground.py`, and the
existing tab blinks back to life.  No duplicate tab.

DELAYED FALLBACK OPEN — WHY REUSE IS PROBABILISTIC
==================================================
The heartbeat file only proves *a tab pinged us recently*.  It
cannot distinguish "tab is open right now" from "tab was open a
few seconds ago, then the user closed it, then Ctrl+C'd".  A
browser does not send any signal when a tab closes, so the
server-side check has no way to know.

That produced a real, reproducible failure: a tab from a previous
session was closed manually (no signal reached us), then Ctrl+C'd,
then restarted within 30 s.  `_recent_tab_detected()` returned
True, we skipped `webbrowser.open()` — but no tab existed to
reload, so **no tab appeared at all**.  The user had to Ctrl+C and
restart after the 30 s window had elapsed.

`_schedule_fallback_open(delay_s, hub_url, hub_port)` closes that
hole.  When we skip the immediate open, we also spawn a daemon
thread that:

  · waits `delay_s` seconds (5 s — long enough for any real tab
    to notice the fresh server via its probe poll, which is on a
    3 s cadence),

  · checks the heartbeat again.  If it is fresh (< 3 s old), the
    existing tab reloaded and re-pinged `/health`; the background
    thread exits with no action,

  · otherwise, waits for the hub's TCP port to accept connections
    (the hub is spawned inside `kit_serve` on the main thread,
    concurrently with this daemon — on a slow machine it may not
    be up yet), then opens `hub_url` in the default browser and
    prints a one-line note.

The 5 s window is chosen so the *common* case (tab actually open,
server restart) never sees a delay — the tab reloads within 1–3 s,
its `/health` ping refreshes the heartbeat, and the fallback thread
finds a fresh timestamp and no-ops.  Only the stale-heartbeat case
(tab was closed) waits the full 5 s, and then recovers automatically
instead of silently doing nothing.

The fallback respects `PGKIT_NO_BROWSER=1`: if pgkit's browser
suppression is active (e.g. the workbench is being run by
`run_all.py`), the thread exits immediately rather than opening a
tab the rest of the stack is deliberately suppressing.

WHY THE HUB URL, NOT THE DIRECT URL  (v2 — this was the bug)
============================================================
An earlier version of this fallback opened the direct workbench
URL (`http://127.0.0.1:{PORT}/{HTML_FILE}`, port 8781).  That loads
the page fine but breaks its hub connection:

`createHubControl` derives its WS URL from `document.baseURI`:

    new URL("/__hub_ws", "http://127.0.0.1:8781/workbench.html")
    → ws://127.0.0.1:8781/__hub_ws

…which is the *workbench* server.  The workbench server has
`/remote` (WS for hub_client) but **no** `__hub_ws` route — pgkit's
hub does.  The WS is refused, `createHubControl` enters its
1 s → 2 s → 4 s → 8 s reconnect loop, `onDisconnected` keeps
firing, and the page loops the banner:

    "Hub disconnected — attempting to reconnect…"

forever.  The liveness probe still succeeds (`./health` resolves to
`8781/health`, which the workbench *does* serve), so
`pgkit-self-dead` never fires and the fallback banner never
triggers — the page just sits there, bugging the user, with a
"+" button that works but no visible tab.

pgkit's own `open_browser=True` path opens the **hub-proxied** URL
(`http://127.0.0.1:8780/workbench/workbench.html`), whose origin
*is* the hub, so `new URL("/__hub_ws", ...)` correctly resolves to
`ws://127.0.0.1:8780/__hub_ws`.  The fallback now uses the same URL
pgkit would have opened.

`_wait_for_port(hub_port, timeout_s=10.0)` bridges the one
remaining ordering hazard: the hub is spawned inside `kit_serve`,
and the fallback thread can wake before the hub is listening.
Waiting on a TCP connect (not an HTTP GET) is enough — the
workbench registers with the hub before `serve_forever` starts, so
if the hub is accepting TCP connections, `/workbench/workbench.html`
is already routable.

If the hub never comes up (pgkit failure), the fallback opens the
direct URL as a last resort and prints a clear warning.  The page
will show the "Hub disconnected" banner, but `+` still works (it
hits the workbench server's own `/start`), so the user can spawn a
playground whose hub_client will bring a fresh hub up — the same
recovery the banner text already suggests.

The opt-out `PGKIT_WORKBENCH_ALWAYS_NEW_TAB=1` forces a new tab
regardless (e.g. for users who always want a fresh tab on restart).

SUPPRESSING THE SPAWNED PLAYGROUND'S BROWSER TAB
================================================
Every playground's own `main()` calls `kit_serve(..., open_browser=True)`
or `serve_nonblocking(..., open_browser=OPEN_BROWSER)` with
`OPEN_BROWSER = True`.  When the workbench spawns that process, the
child would open its own browser tab on top of the iframe tab the
workbench creates — a duplicate.

`_handle_start` fixes this by setting `PGKIT_NO_BROWSER=1` in the
child's environment.  `pgkit.server._browser_enabled()` reads that
variable at the single place where `webbrowser.open()` is called,
and short-circuits.  See `pgkit/server.py`'s docstring, BROWSER
SUPPRESSION, for the full rationale.

The standalone case (`python outpaint/outpaint_playground.py`) is
unaffected: nothing sets `PGKIT_NO_BROWSER` in the user's shell, so
`_browser_enabled()` returns True and `webbrowser.open()` runs the
real browser.

The workbench's own `main()` keeps `open_browser=True` unless a
recent tab is detected — see REUSING AN EXISTING TAB above.
"""

import argparse
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import pkgutil

_HERE = os.path.dirname(os.path.abspath(__file__))
_PARENT = os.path.dirname(_HERE)
for _p in (_HERE, _PARENT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import workbench_html
from pgruntime.ports import port_for
from pgkit.server import serve as kit_serve

HTML_FILE = "workbench.html"
PORT      = port_for("workbench")

# One-shot guard for the shutdown signal handler.  See SHUTDOWN
# BEHAVIOUR in the module docstring.  Set by the first SIGINT/SIGTERM;
# a second signal arriving while the first handler is still running
# (e.g. while we're blocked in subprocess.run for the hub shutdown)
# hits this flag and exits immediately so the user can escalate.
_SHUTTING_DOWN = False

# Track subprocesses spawned by /start so a future /stop can reach
# them, and so /start can return the existing pid if a name is
# requested twice.  Not persisted across workbench restarts — the
# hub-registered `playgrounds` list is the source of truth for
# "what's running", and the client filters the catalog against it.
_spawned: dict = {}


# Path to the optional file read by `--auto-open`.  Lives next to
# this file so a checkout's startup config travels with the
# workbench.  See the module docstring, STARTUP PLAYGROUNDS
# (--auto-open).
_STARTUP_FILE = os.path.join(_HERE, "startup_playgrounds.txt")


# ============================================================================
#  Reuse-an-existing-tab support
# ============================================================================
#
# See the module docstring, REUSING AN EXISTING TAB.  A small file
# refreshed on every browser request lets the *next* startup decide
# whether a tab is likely still open.  This is the only cross-restart
# channel available: the tab itself is unreachable from Python while
# the server is down.

_HEARTBEAT_FILE = os.path.join(
    os.path.expanduser("~"), ".pgkit", "workbench_heartbeat"
)

# How recently a tab must have pinged us for the *next* startup to
# assume it is still open.  30 s covers a Ctrl+C → restart loop with
# margin (the tab's own probe gives up after ~3 s and stale heartbeats
# age from there), while not leaving a dead tab silently assumed-alive
# for minutes at a time.
_RECENT_TAB_WINDOW_S = 30.0

# How long the delayed fallback open waits before deciding "no tab
# reanimated, open a fresh one".  See the module docstring, DELAYED
# FALLBACK OPEN.  Must be longer than the page's own reconnect poll
# interval (3 s) so the *normal* reuse case wins the race cleanly;
# 5 s gives one full poll cycle plus margin for a loaded machine.
_FALLBACK_OPEN_DELAY_S = 5.0


def _hub_port():
    """Port of the pgkit hub, as understood by the workbench.

    Used by the delayed fallback open to construct the hub-proxied
    URL.  `port_for("hub")` is the canonical source; the 8780
    fallback matches pgkit's default hub port and is only used if an
    older pgruntime has no `hub` entry in its registry.

    See the module docstring, WHY THE HUB URL, NOT THE DIRECT URL
    (v2 — this was the bug), for why the fallback must go through
    the hub rather than hitting the workbench server directly.
    """
    try:
        return port_for("hub")
    except Exception:
        return 8780


def _record_heartbeat():
    """Refresh the heartbeat timestamp.  Called on every browser
    request to `/health`, `/catalog`, `/start`.

    Best-effort.  Failure is non-fatal — `_recent_tab_detected()` just
    returns False and we fall back to "open a fresh browser tab",
    which is the safe default.
    """
    try:
        os.makedirs(os.path.dirname(_HEARTBEAT_FILE), exist_ok=True)
        with open(_HEARTBEAT_FILE, "w") as f:
            f.write(str(time.time()))
    except Exception:
        pass


def _recent_tab_detected():
    """True iff a browser tab contacted us within the recent window.

    See the module docstring, REUSING AN EXISTING TAB.  The
    `PGKIT_WORKBENCH_ALWAYS_NEW_TAB=1` env var short-circuits to
    False, forcing `webbrowser.open()` on every startup.
    """
    if os.environ.get("PGKIT_WORKBENCH_ALWAYS_NEW_TAB") == "1":
        return False
    try:
        with open(_HEARTBEAT_FILE) as f:
            ts = float(f.read().strip())
        return (time.time() - ts) < _RECENT_TAB_WINDOW_S
    except Exception:
        return False


def _wait_for_port(port, timeout_s):
    """Block until a TCP connect to 127.0.0.1:port succeeds.

    Used by the fallback open to ensure the hub is listening before
    we open the hub-proxied URL.  A TCP-level check is enough: the
    workbench registers with the hub before `serve_forever` starts,
    so an accepting hub is a *routing-ready* hub for
    `/workbench/workbench.html`.

    Returns True on success, False on timeout.
    """
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return True
        except Exception:
            time.sleep(0.2)
    return False


def _schedule_fallback_open(delay_s, hub_url, hub_port):
    """Open `hub_url` if no tab reanimated within `delay_s` seconds.

    See the module docstring, DELAYED FALLBACK OPEN and WHY THE HUB
    URL, NOT THE DIRECT URL (v2 — this was the bug).  The 5 s window
    gives any live tab enough time to notice the fresh server via its
    own reconnect poll (3 s cadence) and refresh the heartbeat; if
    the heartbeat is still stale at the end of the window, no tab
    exists and we open one.

    The hub-proxied URL is used, NOT the direct workbench URL: the
    direct URL breaks the page's WS derivation (it resolves
    `/__hub_ws` to the workbench server, which does not proxy it),
    producing an endless "Hub disconnected — attempting to
    reconnect…" loop in the opened tab.

    Runs in a daemon thread so the 5 s wait does not block
    `kit_serve()` (which needs to bind and start serving so the
    reanimation poll can succeed in the normal case).

    Respects `PGKIT_NO_BROWSER=1` — same env var pgkit's own
    `_browser_enabled()` checks.  If the workbench is being run as
    a subprocess of something that has suppressed browser opening
    (e.g. `run_all.py`), we should not open one either.
    """
    if os.environ.get("PGKIT_NO_BROWSER") == "1":
        return

    def _run():
        time.sleep(delay_s)

        # Did a tab reanimate while we waited?  If the heartbeat was
        # refreshed within the last few seconds, yes — the existing
        # tab reloaded and re-pinged `/health`.  Nothing to do.
        try:
            mtime = os.path.getmtime(_HEARTBEAT_FILE)
            age = time.time() - mtime
            if age < 3.0:
                print(
                    "[workbench] existing tab reconnected; "
                    "not opening a new one",
                    flush=True,
                )
                return
        except FileNotFoundError:
            pass
        except Exception:
            pass

        # Wait for the hub to accept connections.  It is spawned
        # by `kit_serve` on the *main* thread, concurrently with
        # this daemon — on a slow machine it may not be up the
        # instant we wake.  See the module docstring, WHY THE HUB
        # URL, NOT THE DIRECT URL.
        if _wait_for_port(hub_port, timeout_s=10.0):
            url = hub_url
            print(
                f"[workbench] no tab reconnected within "
                f"{delay_s:.0f}s; opening a new one",
                flush=True,
            )
        else:
            # Hub never came up.  Fall back to the direct URL as a
            # last resort: the page loads and `+` still works
            # (`/start` is served by the workbench server, not the
            # hub), so the user can spawn a playground whose
            # hub_client will bring a fresh hub up.  The banner
            # text already tells them this.
            url = f"http://127.0.0.1:{PORT}/{HTML_FILE}"
            print(
                f"[workbench] hub port {hub_port} did not come up "
                f"within 10s; opening direct URL as fallback. "
                f"Hub WS will be broken until a playground spawns "
                f"a fresh hub.",
                flush=True,
            )

        try:
            import webbrowser
            webbrowser.open(url)
        except Exception as e:
            print(
                f"[workbench] fallback browser open failed: {e}",
                flush=True,
            )

    threading.Thread(
        target=_run, daemon=True, name="wb-fallback-open",
    ).start()


def _discover_playgrounds():
    """Return [{name, entry}] for every playground package.

    Uses `pkgutil.iter_modules` over `playgrounds/` — same discovery
    `run_all.py` uses — but does NOT import each entry module.
    Importing can have side effects (registering with the daemon,
    spawning threads) and we only need the file path for subprocess
    invocation.

    The `<name>/<name>_playground.py` existence check filters out
    subpackages that are not playgrounds: `pgkit`, `pgruntime`, and
    `shared_cable_room` are packages but have no playground entry,
    and `remote_panel`/`workbench`/`room`/`cable`/`remote_cli` have
    no `__init__.py` (so `iter_modules` skips them before the check
    even runs).  The result is exactly the set of playgrounds a
    user can meaningfully open in the workbench.
    """
    out = []
    for _, name, ispkg in pkgutil.iter_modules([_PARENT]):
        if not ispkg:
            continue
        entry = os.path.join(_PARENT, name, f"{name}_playground.py")
        if not os.path.isfile(entry):
            continue
        out.append({"name": name, "entry": entry})
    out.sort(key=lambda d: d["name"])
    return out


def _prune_dead():
    """Drop entries from _spawned whose subprocess has exited."""
    for k in list(_spawned.keys()):
        p = _spawned[k]
        if p.poll() is not None:
            del _spawned[k]


def _handle_catalog(_payload):
    _record_heartbeat()
    return {"success": True, "playgrounds": _discover_playgrounds()}


def _handle_health(_payload):
    """Trivial liveness endpoint for the workbench tab's own probe.

    See this module's docstring, POST /health, and
    pgruntime/hub_control.py, SERVER LIVENESS PROBE.  Must not
    touch the filesystem beyond the heartbeat timestamp, spawn work,
    or depend on _spawned — a healthy server answers this even when
    nothing else has ever been called.
    """
    _record_heartbeat()
    return {"success": True, "healthy": True, "role": "workbench"}


# How long `/start` blocks waiting for the child to crash.  See
# this module's docstring, POST /start.  A hardcoded 1.5 s used to
# live here and made every spawn feel 1.2 s slower than it needed to
# be: the child registers with the hub in 500–900 ms on a warm
# cache, well before the sleep was over, so the browser was idling
# on a sleep that had already served its purpose.
#
# 300 ms is enough to catch the class of failure this check exists
# for:
#   · SyntaxError / ImportError  — fail within ~50–150 ms of spawn
#   · port in use                — fails when serve_nonblocking
#                                  binds, ~150–250 ms
# Slow failures (disk contention, NFS, cold .pyc compile on a slow
# mount) slip past 300 ms, but those are rare and the browser's own
# 20 s registration-timeout banner still surfaces them.
_FAST_CRASH_WINDOW_S = 0.3


def _handle_start(payload):
    _record_heartbeat()

    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}
    name = (payload.get("name") or "").strip()
    if not name:
        return {"success": False, "message": "name required"}

    _prune_dead()

    existing = _spawned.get(name)
    if existing is not None and existing.poll() is None:
        return {"success": True, "pid": existing.pid,
                "message": f"{name} already running"}

    catalog = {d["name"]: d for d in _discover_playgrounds()}
    if name not in catalog:
        return {"success": False,
                "message": f"unknown playground {name!r}"}

    entry = catalog[name]["entry"]
    cwd   = os.path.dirname(entry)

    # Suppress the child's browser tab.  See the module docstring,
    # SUPPRESSING THE SPAWNED PLAYGROUND'S BROWSER TAB, and
    # pgkit/server.py's BROWSER SUPPRESSION section for why this
    # env var (and not BROWSER=/bin/true).
    env = os.environ.copy()
    env["PGKIT_NO_BROWSER"] = "1"

    try:
        proc = subprocess.Popen(
            [sys.executable, entry],
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            env=env,
        )
    except Exception as e:
        return {"success": False, "message": f"spawn failed: {e}"}

    # Fast-crash check.  See module docstring and _FAST_CRASH_WINDOW_S.
    # proc.wait() returns immediately if the process exits inside the
    # window, and raises TimeoutExpired otherwise — no polling loop
    # needed.  The pipe deadlock concern (child fills stderr before
    # exiting, nobody reads it, so .wait() blocks forever) doesn't
    # apply here: we bound .wait() with a 300 ms timeout, so even if
    # the child wedges on a full stderr buffer we return success and
    # let the browser's registration timeout be the backstop.
    try:
        proc.wait(timeout=_FAST_CRASH_WINDOW_S)
    except subprocess.TimeoutExpired:
        pass
    if proc.poll() is not None:
        try:
            _, err = proc.communicate(timeout=1)
        except Exception:
            err = b""
        return {
            "success": False,
            "message": f"{name} crashed on startup "
                       f"(exit {proc.returncode})",
            "stderr": (err.decode(errors="replace")[:4000] if err else ""),
        }

    _spawned[name] = proc
    return {"success": True, "pid": proc.pid,
            "message": f"started {name}"}


ROUTES = {
    "/catalog": _handle_catalog,
    "/health":  _handle_health,
    "/start":   _handle_start,
}


# ============================================================================
#  Graceful shutdown on SIGINT / SIGTERM
# ============================================================================
#
# See the module docstring, SHUTDOWN BEHAVIOUR.  Summary:
#   1. `_shutdown_hub_subprocess()` asks the hub to exit
#      (`python -m pgkit.hub --shutdown`, the same command
#      `python run_all.py --shutdown-hub` runs, and the same effect
#      the "Shut down hub" button produces via `shutdown_hub` over
#      the WS).  The hub tells every registered playground to exit
#      and then exits itself.
#   2. `_terminate_spawned()` sweeps `_spawned` for any playgrounds
#      the hub did not catch — orphans whose WS was already dead
#      when the shutdown broadcast arrived, or that never
#      registered — and terminates them directly (SIGTERM, then
#      SIGKILL after a 3 s grace window).
#   3. The handler raises SystemExit so the workbench's own
#      serve_forever unwinds and the process exits.


# How long we wait for `pgkit.hub --shutdown` to complete before
# giving up and moving on to the _spawned sweep.  A hub with ten
# registered playgrounds and a healthy local network finishes in
# 1–3 s; 20 s is generous margin for a loaded machine.  If it
# exceeds this, the sweep catches whatever the hub didn't.
_HUB_SHUTDOWN_TIMEOUT_S = 20.0

# How long we give each spawned playground to exit after SIGTERM
# before escalating to SIGKILL.  Playgrounds have SIGTERM handlers
# (installed by pgruntime.bootstrap or their own main()) that run
# cleanup; 3 s total for the whole sweep is plenty.
_SPAWNED_TERM_TIMEOUT_S = 3.0


def _shutdown_hub_subprocess():
    """Ask the hub to exit gracefully.

    Runs `python -m pgkit.hub --shutdown` as a subprocess — the same
    invocation `run_all.py`'s `_shutdown_hub()` uses, and the same
    effect the "Shut down hub" button has via the WS
    `{type:"shutdown_hub"}` message.

    `PYTHONPATH` is augmented with `_PARENT` (= `playgrounds/`)
    because the child is a fresh interpreter and does not inherit
    this process's `sys.path`.  Without this, `python -m pgkit.hub`
    raises ModuleNotFoundError on any machine where `pgkit` isn't
    installed system-wide.

    Best-effort.  Never raises.  If the hub isn't running (child
    exits non-zero), or the child times out, we log and return —
    `_terminate_spawned` will still catch any orphaned playgrounds.
    """
    env = os.environ.copy()
    prev = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = _PARENT + (os.pathsep + prev if prev else "")

    try:
        subprocess.run(
            [sys.executable, "-m", "pgkit.hub", "--shutdown"],
            env=env,
            timeout=_HUB_SHUTDOWN_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        print(
            f"[workbench] hub shutdown timed out after "
            f"{_HUB_SHUTDOWN_TIMEOUT_S:.0f}s; continuing to sweep "
            f"spawned playgrounds",
            flush=True,
        )
    except Exception as e:
        print(f"[workbench] hub shutdown failed: {e}", flush=True)


def _terminate_spawned():
    """Kill any spawned playgrounds still alive.

    Normally the hub shutdown cascade handles this — each spawned
    playground has a WS to the hub, receives a `shutdown` message,
    runs its own SIGTERM-equivalent cleanup, and exits.  Two cases
    leave survivors:

      · the playground crashed its WS before the shutdown broadcast
        arrived (network hiccup, daemon restart, OOM-killed WS
        thread — the process survives, the WS does not);

      · the playground never registered in the first place (a
        registration failure, or the hub was down at its launch
        and it gave up retrying).

    The sweep is cheap and defensive.  Sends SIGTERM first (which
    triggers the same SystemExit-and-cleanup path Ctrl+C would),
    then SIGKILL any stragglers after a total 3 s grace window.

    Idempotent and safe to call with an empty `_spawned`.
    """
    _prune_dead()
    if not _spawned:
        return

    for name, proc in list(_spawned.items()):
        if proc.poll() is not None:
            continue
        try:
            proc.terminate()
        except ProcessLookupError:
            # Raced with the child's own exit — nothing to do.
            pass
        except Exception as e:
            print(f"[workbench] terminate {name}: {e}", flush=True)

    deadline = time.time() + _SPAWNED_TERM_TIMEOUT_S
    for name, proc in list(_spawned.items()):
        remaining = max(0.1, deadline - time.time())
        try:
            proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except Exception:
                pass
    _spawned.clear()


def _on_shutdown_signal(signum, frame):
    """SIGINT / SIGTERM handler.

    See the module docstring, SHUTDOWN BEHAVIOUR.  Runs the same
    shutdown cascade the "Shut down hub" button triggers, sweeps
    any orphans, then raises SystemExit to unwind serve_forever.

    The `_SHUTTING_DOWN` flag is the escape hatch: a second signal
    arriving while the first handler is blocked (typically inside
    `subprocess.run` waiting on the hub) exits immediately without
    attempting a second sweep.  Users who press Ctrl+C twice get
    "abandon the graceful shutdown and get me out of here".
    """
    global _SHUTTING_DOWN
    if _SHUTTING_DOWN:
        raise SystemExit(0)
    _SHUTTING_DOWN = True

    print(
        "\n[workbench] shutdown signal — asking hub to stop all "
        "playgrounds, then exiting…",
        flush=True,
    )

    _shutdown_hub_subprocess()
    _terminate_spawned()

    print("[workbench] shutdown complete; exiting", flush=True)
    raise SystemExit(0)


def _load_startup_playgrounds():
    """Read the startup file and return an ordered, deduped list.

    See the module docstring, STARTUP PLAYGROUNDS (--auto-open).
    One playground name per line; blank lines and lines whose first
    non-whitespace character is `#` are skipped; duplicates are
    collapsed (first occurrence wins) so file order determines
    tab-creation order.

    Returns:
      · `None` — file not found or unreadable.  A missing file is
        silent here; the caller decides whether to warn based on
        whether `--auto-open` was passed.  Any other read error is
        printed to stderr from this function.
      · `[]` — file exists but yielded no names (empty, comments
        only, or all blank lines).
      · `[name, ...]` — the names, in file order, deduped.
    """
    out = []
    seen = set()
    try:
        with open(_STARTUP_FILE, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                if line in seen:
                    continue
                seen.add(line)
                out.append(line)
    except FileNotFoundError:
        return None
    except Exception as e:
        print(
            f"[workbench] warning: could not read "
            f"{_STARTUP_FILE}: {e}",
            file=sys.stderr,
            flush=True,
        )
        return None
    return out


def main():
    parser = argparse.ArgumentParser(
        prog="workbench_playground.py",
        description=(
            "Workbench — iframe tab container + playground launcher.  "
            "Serves the workbench HTML and registers with the pgkit hub "
            "as a non-killable panel."
        ),
    )
    parser.add_argument(
        "--auto-open",
        action="store_true",
        help=(
            "Read startup_playgrounds.txt (next to this file) and "
            "start the playgrounds listed there.  The file is one "
            "playground name per line; blank lines and lines "
            "starting with '#' are ignored.  Unknown names are "
            "skipped with a warning.  Without this flag the file is "
            "ignored."
        ),
    )
    args = parser.parse_args()

    # Read and validate the startup file when --auto-open is passed.
    # See the module docstring, STARTUP PLAYGROUNDS (--auto-open).
    # Names are validated against the catalog here so typos produce
    # immediate terminal feedback and the embedded page list only
    # contains names that currently resolve to a playground entry.
    # The client's wbStartAndOpen is still responsible for start-time
    # failures (crash on launch, catalog changed between startup and
    # processing, etc.).
    startup_names = []
    if args.auto_open:
        loaded = _load_startup_playgrounds()
        if loaded is None:
            # _load_startup_playgrounds already warned for non-
            # FileNotFoundError cases; distinguish a missing file so
            # a user who passed --auto-open without creating the
            # file gets a specific, actionable message.
            if not os.path.exists(_STARTUP_FILE):
                print(
                    f"[workbench] warning: --auto-open given but "
                    f"{_STARTUP_FILE} does not exist; no startup "
                    f"playgrounds will be opened",
                    file=sys.stderr,
                    flush=True,
                )
        elif loaded:
            try:
                catalog = {d["name"] for d in _discover_playgrounds()}
            except Exception as e:
                print(
                    f"[workbench] warning: could not enumerate "
                    f"catalog ({e}); passing startup names through "
                    f"unvalidated",
                    file=sys.stderr,
                    flush=True,
                )
                catalog = None
            for name in loaded:
                if catalog is None or name in catalog:
                    startup_names.append(name)
                else:
                    print(
                        f"[workbench] warning: unknown playground "
                        f"{name!r} (not in catalog); skipping",
                        file=sys.stderr,
                        flush=True,
                    )
            if startup_names:
                print(
                    f"[workbench] --auto-open: will start and open "
                    f"{len(startup_names)} playground(s): "
                    + ", ".join(startup_names),
                    flush=True,
                )

    # Install SIGINT / SIGTERM handlers BEFORE the server starts, so
    # a Ctrl+C during startup also runs the graceful shutdown path.
    # See the module docstring, SHUTDOWN BEHAVIOUR.
    signal.signal(signal.SIGINT,  _on_shutdown_signal)
    signal.signal(signal.SIGTERM, _on_shutdown_signal)

    with open(HTML_FILE, "w", encoding="utf-8") as f:
        f.write(workbench_html.render(startup_playgrounds=startup_names))
    print(f"Wrote {HTML_FILE}")
    print(f"  open : http://127.0.0.1:{PORT}/{HTML_FILE}")

    # Reuse an existing tab if one recently pinged us.  See the
    # module docstring, REUSING AN EXISTING TAB.  A recent heartbeat
    # means a browser tab was on this page just before we (re)started;
    # opening another tab would spam duplicates, and the existing
    # tab's reconnect poll (in workbench_html.py's fallback banner)
    # reloads the page itself the moment /health succeeds.
    reuse_existing = _recent_tab_detected()
    if reuse_existing:
        print(
            "  reusing existing workbench tab — it will reload "
            "automatically once the server is up.",
            flush=True,
        )
        # A stale heartbeat (tab closed manually before Ctrl+C) is
        # indistinguishable from a live one until the tab either
        # reloads or doesn't.  Wait 5 s for it to re-ping /health;
        # if it hasn't, open a browser.  See the module docstring,
        # DELAYED FALLBACK OPEN and WHY THE HUB URL, NOT THE DIRECT
        # URL (v2 — this was the bug).
        print(
            "  if no tab reconnects within 5s, a new one will open "
            "automatically.",
            flush=True,
        )
        hub_port = _hub_port()
        _schedule_fallback_open(
            _FALLBACK_OPEN_DELAY_S,
            f"http://127.0.0.1:{hub_port}/workbench/{HTML_FILE}",
            hub_port,
        )

    kit_serve(
        port         = PORT,
        open_browser = not reuse_existing,
        html_file    = HTML_FILE,
        routes       = ROUTES,
        hub_name     = "workbench",
        hub_role     = "panel",
    )


# TODO-AMBIGUITY: The instruction "make this new way the default"
# could be read as (a) the file-based mechanism replaces --open
# entirely, but still requires an explicit enabling flag, or
# (b) --auto-open should default to true so the file is read
# automatically and the user must opt out.  Interpreted as (a)
# because the same sentence's trailing clause says "if we pass an
# enabling flag", which strongly implies the flag is opt-in.
# If the intended behaviour is (b), flip `action="store_true"` to
# `action="store_false"` and rename the flag to `--no-auto-open`.
if __name__ == "__main__":
    main()