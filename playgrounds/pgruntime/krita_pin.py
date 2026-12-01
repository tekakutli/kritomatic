"""Pinned target document state machine.

Both rmbg and inpaint pin the target document on the first daemon
response that reports one, so downstream commands follow the pinned
doc rather than `Krita.instance().activeDocument()` — the latter can
be stolen mid-session by another playground activating its own tab
(notably controlnets' Push-to-Krita, which calls
`create_new_with_dimensions` → `addView`).

Extracted from the two playgrounds' local implementations, which were
byte-identical except for the log prefix.

WIRE SHAPE
==========
    · `capture` pins once from `data.document`.
    · `send` injects the pin on every subsequent call; on a
      "document … not found" response, clears the pin and retries
      unpinned once, re-capturing from activeDocument().
    · `rebind_handler` is the manual escape hatch (user clicks
      "⟲ Rebind doc" after switching Krita tabs back).

DISPATCH
========
`send` dispatches on command type — same three branches both
playgrounds had:

    · `get_document_composite_b64` with explicit `name`:
        direct send, capture
    · `get_document_composite_b64` without `name`:
        send_with_pin, doc_arg="name"
    · `comfy_status`:
        direct send (no pin, no capture)
    · everything else:
        send_with_pin, doc_arg="document"

USAGE
=====
    from pgruntime import daemon_client, daemon_routes, krita_pin

    _pin = krita_pin.make(daemon_client, log_prefix="rmbg")
    _h   = daemon_routes.daemon_route_handlers(send=_pin.send)

    ROUTES = {
        ...
        "/rebind_document": _pin.rebind_handler,
    }
"""

from __future__ import annotations

import threading
from collections import namedtuple


PinnedSender = namedtuple("PinnedSender", ["send", "rebind_handler"])


def make(krita_client, *, log_prefix: str = "playground") -> PinnedSender:
    """Construct a pinned sender for one playground.

    `krita_client` is a module or object exposing
    `send(command, timeout=...) -> dict` — the usual
    `pgruntime.daemon_client` surface.

    Returns `PinnedSender(send, rebind_handler)` — pass `send` to
    `daemon_route_handlers(send=...)`; mount `rebind_handler` at
    `/rebind_document`.
    """
    state = {"target_document_name": ""}
    lock = threading.Lock()

    def _log(msg: str) -> None:
        print(f"[{log_prefix}] {msg}", flush=True)

    def _capture(resp) -> None:
        if not isinstance(resp, dict) or not resp.get("success"):
            return
        with lock:
            if state["target_document_name"]:
                return
            data = resp.get("data") or {}
            doc = data.get("document")
            if isinstance(doc, str) and doc:
                state["target_document_name"] = doc
                _log(f"pinned target document: {doc!r}")

    def _send_with_pin(command, doc_arg="document", timeout=30.0):
        with lock:
            pin = state["target_document_name"]

        if pin:
            payload = {**command, doc_arg: pin}
            resp = krita_client.send(payload, timeout=timeout)
            msg = (resp.get("message") or "").lower()
            stale = (not resp.get("success")) and ("document" in msg)
            if not stale:
                _capture(resp)
                return resp
            with lock:
                if state["target_document_name"] == pin:
                    state["target_document_name"] = ""
                    _log(f"pin {pin!r} stale; rebinding to active")

        resp = krita_client.send(command, timeout=timeout)
        _capture(resp)
        return resp

    def send(command, timeout=60.0):
        ctype = command.get("type")
        if ctype == "get_document_composite_b64":
            if command.get("name"):
                resp = krita_client.send(command, timeout=timeout)
                _capture(resp)
                return resp
            return _send_with_pin(command, doc_arg="name", timeout=timeout)
        if ctype == "comfy_status":
            return krita_client.send(command, timeout=timeout)
        return _send_with_pin(command, doc_arg="document", timeout=timeout)

    def rebind_handler(_payload):
        with lock:
            old = state["target_document_name"]
            state["target_document_name"] = ""

        try:
            resp = krita_client.send(
                {"type": "get_document_composite_b64"}, timeout=30.0,
            )
            _capture(resp)
        except Exception:
            pass

        with lock:
            new = state["target_document_name"]

        _log(f"rebind: was {old!r}, now {new!r}")
        return {
            "success": True,
            "message": f"Rebind: was {old!r}, now {new!r}",
            "data": {"previous": old, "current": new},
        }

    return PinnedSender(send=send, rebind_handler=rebind_handler)