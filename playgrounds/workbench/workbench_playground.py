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

The workbench's own `main()` keeps `open_browser=True` — the user
ran `python workbench_playground.py` and wants the workbench tab.
"""

import os
import signal
import subprocess
import sys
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
    return {"success": True, "playgrounds": _discover_playgrounds()}


def _handle_health(_payload):
    """Trivial liveness endpoint for the workbench tab's own probe.

    See this module's docstring, POST /health, and
    pgruntime/hub_control.py, SERVER LIVENESS PROBE.  Must not
    touch the filesystem, spawn work, or depend on _spawned — a
    healthy server answers this even when nothing else has ever
    been called.
    """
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


def main():
    # Install SIGINT / SIGTERM handlers BEFORE the server starts, so
    # a Ctrl+C during startup also runs the graceful shutdown path.
    # See the module docstring, SHUTDOWN BEHAVIOUR.
    signal.signal(signal.SIGINT,  _on_shutdown_signal)
    signal.signal(signal.SIGTERM, _on_shutdown_signal)

    with open(HTML_FILE, "w", encoding="utf-8") as f:
        f.write(workbench_html.render())
    print(f"Wrote {HTML_FILE}")
    print(f"  open : http://127.0.0.1:{PORT}/{HTML_FILE}")
    kit_serve(
        port         = PORT,
        open_browser = True,
        html_file    = HTML_FILE,
        routes       = ROUTES,
        hub_name     = "workbench",
        hub_role     = "panel",
    )


if __name__ == "__main__":
    main()