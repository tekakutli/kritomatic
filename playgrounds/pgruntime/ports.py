"""Central registry of playground ports.

Single source of truth for every playground port in this repo.  Each
playground's `_server.py` defines `PLAYGROUND_PORT = port_for("<id>")`;
its `_playground.py` does `PORT = <server>.PLAYGROUND_PORT`.  Cross-
playground URLs (controlnets → inpaint, multimask → inpaint, layout →
magi) use `base_url_for()` / `url_for()` instead of hardcoded
literals.

`kritomatic_nodes` (symlinked into ComfyUI's `custom_nodes/`) imports
from here too — see `kritomatic_nodes/__init__.py`'s sys.path
bootstrap.  Ports are validated unique at import time so a future
re-collision fails loudly instead of silently, and against
`RESERVED_PORTS` so a playground can never take over a port that
belongs to another tool on this machine.

`PLAYGROUND_PORTS` is grouped by functional category — section
comments explain what each block is for.  Port numbers are immutable
once assigned: changing one breaks running playgrounds, saved state
references, and the workbench's tab URLs.  Reorder the dict freely
(comments + grouping are what matter); never renumber.
"""

from __future__ import annotations

RESERVED_PORTS: dict[int, str] = {
    8765: "DeepSeek CLI pipe/type/enter",
    8766: "DeepSeek daemon OpenAI endpoint",
    8767: "DeepSeek daemon extension SSE/relay",
}

PLAYGROUND_PORTS: dict[str, int] = {
    # ---- Inpainting / outpainting / region masking --------------------
    # Krita canvas-driven mask editing.  Each produces a mask (or a
    # composite image) consumed by ComfyUI or by another playground.
    "rmbg":         8785,
    "inpaint":      8774,
    "outpaint":     8768,
    "segment":      8773,
    "multimask":    8776,

    # ---- Capture / replay ---------------------------------------------
    # Tools for capturing Krita operations (interceptor) and viewing
    # the captures (captured_gallery).
    "interceptor":  8775,
    "captured_gallery": 8786,

    # ---- Krita text-field embedding -----------------------------------
    # Text fields and text bodies placed on the Krita canvas and read
    # back out — free-form wall text, conical projections, boxed labels.
    "text_wall":    8784,
    "cone":         8783,
    "text_boxes":   8771,
    "glyphforge":   8795,

    # ---- Krita-aware image utilities ----------------------------------
    # Standalone image processing that reads or writes Krita documents.
    "watermark":    8794,
    "slides":       8796,
    "slides_casting": 8799,
    "kra_inspector": 8797,
    "kra_layers":   8798,

    # ---- Magi pipeline -------------------------------------------------
    # `magi` (crop + embed) produces the data `layout` consumes; the
    # two are paired and are usually run together.
    "magi":         8778,
    "layout":       8777,

    # ---- Structural / geometric editors -------------------------------
    # Spatial editors not directly tied to a Krita document.
    "board":        8770,

    # ---- Architectural / physical planning ----------------------------
    # Room layouts and cable routing.  Not part of the digital creative
    # pipeline — separate tools that live in this repo out of convenience.
    "room":         8769,
    "cable":        8782,

    # ---- ComfyUI workflow bridges -------------------------------------
    # Playgrounds that act as data providers / launchers for ComfyUI
    # custom nodes (in `kritomatic_nodes`) at workflow execution time.
    # `controlnets` was the first; `taggedimages`, `taggedtexts`,
    # `taggedloras`, and `workflows` followed.  The four "tagged" ones
    # share `pgruntime.tagged_state.TaggedStateStore` for state, save/
    # load, and version semantics (controlnets has its own machinery).
    # `comfyqueue` manages the ComfyUI queue itself.
    "controlnets":  8779,
    "taggedimages": 8787,
    "taggedtexts":  8789,
    "taggedloras":  8790,
    "workflows":    8788,
    "comfyqueue":   8791,

    # ---- Client-side / no-server --------------------------------------
    # Playgrounds with no HTTP module and no `ROUTES`.  The port entry
    # is a placeholder to keep the fixed-port surface single-sourced;
    # nothing actually binds.
    "pattern_gen":  8792,

    # ---- Standalone creative generators -------------------------------
    # Self-contained image/text rendering tools.  Unlike the no-server
    # block above, these do bind — they need state persistence (or, for
    # `text_gen`, to serve font files from disk).
    "text_gen":     8793,

    # ---- Orchestration / hub / panels ---------------------------------
    # Infrastructure that coordinates or presents other playgrounds.
    # The pgkit WebSocket hub, the workbench (iframe tab container),
    # and the remote panel all live here — none is a playground in the
    # usual sense, they're the layer above.
    "remote_panel": 8772,
    "hub":          8780,
    "workbench":    8781,
}


def _validate_unique() -> None:
    seen: dict[int, str] = {}
    for pid, port in PLAYGROUND_PORTS.items():
        if port in seen:
            raise RuntimeError(
                f"pgruntime.ports: port {port} assigned to both "
                f"{seen[port]!r} and {pid!r}"
            )
        seen[port] = pid


def _validate_not_reserved() -> None:
    for pid, port in PLAYGROUND_PORTS.items():
        if port in RESERVED_PORTS:
            raise RuntimeError(
                f"pgruntime.ports: {pid!r} claims port {port}, which "
                f"is reserved ({RESERVED_PORTS[port]}).  Pick a "
                f"different port."
            )


_validate_unique()
_validate_not_reserved()


def port_for(playground_id: str) -> int:
    try:
        return PLAYGROUND_PORTS[playground_id]
    except KeyError:
        raise KeyError(
            f"No port registered for playground {playground_id!r}. "
            f"Known: {sorted(PLAYGROUND_PORTS)}"
        ) from None


def base_url_for(playground_id: str) -> str:
    return f"http://127.0.0.1:{port_for(playground_id)}"


def url_for(playground_id: str, path: str = "") -> str:
    base = base_url_for(playground_id)
    if not path:
        return base
    return base + (path if path.startswith("/") else "/" + path)


def ws_url_for(target: str, path: str = "") -> str:
    """WebSocket variant of `url_for` — same port lookup, `ws://` scheme."""
    base = f"ws://127.0.0.1:{port_for(target)}"
    if not path:
        return base
    return base + (path if path.startswith("/") else "/" + path)
