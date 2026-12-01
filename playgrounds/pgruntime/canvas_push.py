"""Daemon event-bus → browser hub canvas push subscriber.

Both rmbg and inpaint subscribe to the same two daemon events and
forward them to every connected browser client as `patch` messages.
The bytes are identical between the two — the push forwarding
functions, the payload shapes, the field names, the log messages —
everything but the log prefix.

`event_bus.subscribe` is idempotent per (host, port, handler-keys)
tuple; the factory's per-instance handler set keeps the two
playgrounds' subscriptions independent.

WIRE SHAPE
==========
    paste_applied  →  patch / paste.applied
    canvas_update  →  patch / canvas.pushed

See inpaint's `inpaint_server.py` module docstring (CANVAS_PUSH
SUBSCRIBER) for the two-event structure's rationale — unchanged by
the extraction.

USAGE
=====
    from pgkit.remote_hub import Hub
    from pgruntime.canvas_push import make as make_canvas_push

    shared_hub = Hub()
    _push = make_canvas_push(shared_hub, log_prefix="rmbg")

    # In the entry point's on_ready hook, after `kit_serve` has bound:
    _push.start()
"""

from __future__ import annotations

from collections import namedtuple

from . import event_bus


CanvasPush = namedtuple("CanvasPush", ["start"])


def make(hub, *, log_prefix: str = "playground") -> CanvasPush:
    """Construct a canvas-push subscriber ready to `start()`.

    `hub` is the pgkit `Hub` instance the playground also passes to
    `kit_serve(hub=...)` — the same instance serves the `/remote`
    WebSocket the forwarded patches travel over.
    """
    def _log(msg: str) -> None:
        print(f"[{log_prefix}] {msg}", flush=True)

    def _forward_paste_applied(data: dict) -> None:
        if not isinstance(data, dict):
            return
        payload = {
            "hash":     data.get("hash"),
            "b64":      data.get("b64"),
            "paste_x":  int(data.get("paste_x") or 0),
            "paste_y":  int(data.get("paste_y") or 0),
            "width":    int(data.get("width") or 0),
            "height":   int(data.get("height") or 0),
            "doc_name": data.get("doc_name"),
        }
        if not payload["hash"] or not payload["b64"]:
            return
        try:
            hub.broadcast({
                "type": "patch",
                "values": {"paste.applied": payload},
            })
            _log(
                f"paste push forwarded: "
                f"{payload['width']}x{payload['height']} "
                f"at ({payload['paste_x']},{payload['paste_y']}) "
                f"hash={payload['hash']}"
            )
        except Exception as e:
            _log(f"paste push forward failed: {e}")

    def _forward_canvas_update(data: dict) -> None:
        if not isinstance(data, dict):
            return
        payload = {
            "hash":     data.get("hash"),
            "b64":      data.get("b64"),
            "width":    data.get("width"),
            "height":   data.get("height"),
            "doc_name": data.get("doc_name"),
        }
        if not payload["hash"] or not payload["b64"]:
            return
        try:
            hub.broadcast({
                "type": "patch",
                "values": {"canvas.pushed": payload},
            })
            _log(
                f"canvas push forwarded: "
                f"{payload['width']}x{payload['height']} "
                f"hash={payload['hash']}"
            )
        except Exception as e:
            _log(f"canvas push forward failed: {e}")

    def start() -> None:
        event_bus.subscribe(
            {
                "paste_applied": _forward_paste_applied,
                "canvas_update": _forward_canvas_update,
            },
            log_prefix=log_prefix,
        )

    return CanvasPush(start=start)