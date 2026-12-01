"""Interceptor playground — entry point.

    python interceptor_playground.py

Writes interceptor.html.

Also self-registers with the kritomatic daemon so that
comfy_generate's get_intercept_route() sees an entry with id="interceptor"
and routes through us.  The daemon's playground registry is in-memory —
a daemon restart clears it — so a re-register loop keeps us visible.
"""

import atexit
import os
import sys
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_PLAYGROUNDS = os.path.dirname(_HERE)

try:
    sys.path.remove(_HERE)
except ValueError:
    pass
if _PLAYGROUNDS not in sys.path:
    sys.path.insert(0, _PLAYGROUNDS)

from interceptor import interceptor_html, interceptor_server

from pgkit.server import serve_nonblocking
from pgruntime import daemon_client
from pgruntime.daemon_registry import (
    register as daemon_register,
    unregister as daemon_unregister,
)


HTML_FILE    = "interceptor.html"
PORT         = interceptor_server.PLAYGROUND_PORT
OPEN_BROWSER = True

# How often the re-register loop checks the daemon's playgrounds list.
# Cheap (one comfy_status round-trip), so a small value is fine.
_REREGISTER_INTERVAL_S = 5.0


def descriptor():
    """Return the run_all.py descriptor for this playground."""
    return {
        "name":           "interceptor",
        "port":           PORT,
        "html_file":      HTML_FILE,
        "html_render":    interceptor_html.render,
        "routes":         interceptor_server.ROUTES,
        "raw_routes":     {},
        "module_sources": interceptor_html.module_sources(),
    }


def _reregister_loop(url, port):
    """Keep the daemon's playgrounds registry in sync.

    The registry is in-memory: a daemon restart clears every entry.
    Without this loop, the interceptor falls out of the registry on
    every daemon restart and comfy_generate's get_intercept_route()
    stops routing through us — the exact failure that looks like
    "interceptor isn't detecting."

    Best-effort; the interceptor stays functional (its own HTTP
    server runs independently) even if the daemon stays unreachable
    forever.  The loop just keeps trying.
    """
    while True:
        time.sleep(_REREGISTER_INTERVAL_S)
        try:
            resp = daemon_client.send(
                {"type": "comfy_status"}, timeout=3.0,
            )
        except Exception:
            continue
        if not daemon_client.is_success(resp):
            continue
        data = resp.get("data") or {}
        playgrounds = data.get("playgrounds") or []
        present = any(
            isinstance(p, dict) and p.get("id") == "interceptor"
            for p in playgrounds
        )
        if present:
            continue
        ok = daemon_register(
            "interceptor", "Interceptor", url, port,
            retry_s=10.0, log_prefix="interceptor",
        )
        if ok:
            print("[interceptor] re-registered with daemon "
                  "(was missing from registry)", flush=True)


def main():
    html = interceptor_html.render()
    with open(HTML_FILE, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Wrote {HTML_FILE}")
    print(f"  routes   : {', '.join(sorted(interceptor_server.ROUTES))}")

    httpd, hub_conn, hub_url = serve_nonblocking(
        port           = PORT,
        open_browser   = OPEN_BROWSER,
        html_file      = HTML_FILE,
        html_render    = interceptor_html.render,
        routes         = interceptor_server.ROUTES,
        raw_routes     = {},
        module_sources = interceptor_html.module_sources(),
        hub_name       = "interceptor",
    )

    actual_port = httpd.server_address[1]
    url = f"http://127.0.0.1:{actual_port}"

    def _cleanup():
        try:
            daemon_unregister("interceptor", log_prefix="interceptor")
        except Exception:
            pass
        try:
            httpd.server_close()
        except Exception:
            pass
        if hub_conn is not None:
            try:
                hub_conn.stop_now()
            except Exception:
                pass
    atexit.register(_cleanup)

    def _initial_register():
        ok = daemon_register(
            "interceptor", "Interceptor", url, actual_port,
            retry_s=30.0, log_prefix="interceptor",
        )
        if ok:
            print(
                "  registered with daemon as 'interceptor' "
                "(routing will fire when a workflow is run)",
                flush=True,
            )
        else:
            print(
                "  WARNING: could not register with daemon within 30s; "
                "the interceptor's own routes work, but comfy_generate "
                "will not route through it until the daemon is up.",
                flush=True,
            )

    threading.Thread(
        target=_initial_register,
        name="interceptor-initial-register",
        daemon=True,
    ).start()

    threading.Thread(
        target=_reregister_loop,
        args=(url, actual_port),
        name="interceptor-reregister",
        daemon=True,
    ).start()

    try:
        httpd.serve_forever()
    finally:
        _cleanup()


if __name__ == "__main__":
    main()