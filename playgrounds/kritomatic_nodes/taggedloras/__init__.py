# kritomatic_nodes/taggedloras/__init__.py
"""
TaggedLoRAChain — expand a playground tag-group's LoRA names into a
serial chain of LoraLoaderModelOnly nodes.

Multiple slots can share the same `tag` in the playground.  The node
pulls every slot whose `tag` matches, concatenates their texts in slot
order, and parses each non-empty line as a LoRA filename.  Each line
becomes one LoraLoaderModelOnly node, all at the configured strength,
in a serial chain spliced where this node sat.

Pass-through policy (same as ControlNetsConditioning):

  * Empty tag              → no lookup, model passes through.
  * Playground unreachable → warning logged, model passes through.
  * Tag not registered     → playground records missing tag (UI banner
                             shows it), model passes through.
  * Group has no LoRA lines → model passes through.

No errors raised for these cases — the workflow still runs, the LoRAs
are simply not applied.

Cache invalidation (`IS_CHANGED`): `<tag>:<strength>:<version>`.  The
version is the playground's state hash, so editing any slot in the tag
group (or adding/removing a slot with that tag) invalidates the cache
on the next run.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from comfy_api.latest import ComfyExtension, io
from comfy_execution.graph_utils import GraphBuilder

from pgruntime.ports import base_url_for as _base_url_for


_DEFAULT_PLAYGROUND_URL = _base_url_for("taggedloras")


def _post_json(url, body, timeout=5.0):
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def _parse_lora_names(text):
    """Return the list of LoRA names in `text`, one per line.

    Blank lines and `#`-comment lines are skipped.  Leading/trailing
    whitespace on each line is stripped.  Order is preserved.
    """
    names = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        names.append(line)
    return names


class TaggedLoRAChain(io.ComfyNode):

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="TaggedLoRAChain",
            display_name="Tagged LoRA Chain (Playground)",
            category="loaders",
            description=(
                "Reads all slots in the `taggedloras` playground whose "
                "tag matches the `tag` widget.  Each non-empty, non-# "
                "line across those slots' texts is a LoRA name.  "
                "Expands into a serial chain of `LoraLoaderModelOnly` "
                "nodes, one per name, all at the configured strength.  "
                "Multiple slots sharing the same tag are chained "
                "together in slot order.  If the tag is empty, "
                "missing, or the group has no names, passes the "
                "incoming MODEL through unchanged — same graceful "
                "degradation as ControlNetsConditioning."
            ),
            enable_expand=True,
            inputs=[
                io.Model.Input(
                    "model",
                    tooltip=(
                        "MODEL to apply the LoRAs to.  The chain "
                        "inserts between this input and the `model` "
                        "output."
                    ),
                ),
                io.String.Input(
                    "tag",
                    default="",
                    tooltip=(
                        "Tag name of the group to read LoRA names "
                        "from.  All slots with this tag contribute, in "
                        "slot order.  Empty tag = pass through."
                    ),
                ),
                io.Float.Input(
                    "strength",
                    default=1.0,
                    min=-10.0,
                    max=10.0,
                    tooltip=(
                        "Strength applied to every LoRA in the chain.  "
                        "Default 1.0."
                    ),
                ),
                io.String.Input(
                    "playground_url",
                    default=_DEFAULT_PLAYGROUND_URL,
                    optional=True,
                    tooltip=(
                        "Base URL of the taggedloras playground."
                    ),
                ),
            ],
            outputs=[
                io.Model.Output(
                    "model",
                    tooltip=(
                        "MODEL after the LoRA chain (or the original "
                        "input if no chain was built)."
                    ),
                ),
            ],
        )

    @classmethod
    def IS_CHANGED(cls, tag="", strength=1.0,
                   playground_url=_DEFAULT_PLAYGROUND_URL, **kwargs):
        playground_url = (
            playground_url or _DEFAULT_PLAYGROUND_URL
        ).strip()
        try:
            v = _post_json(
                playground_url.rstrip("/") + "/version", {}, timeout=2.0,
            ).get("version") or "empty"
        except Exception:
            v = "unreachable"
        return f"{(tag or '').strip()}:{strength}:{v}"

    @classmethod
    def execute(cls, model, tag="", strength=1.0,
                playground_url=_DEFAULT_PLAYGROUND_URL):
        tag = (tag or "").strip()
        if not tag:
            print(
                "[TaggedLoRAChain] 'tag' is empty — passing model "
                "through unchanged.",
                flush=True,
            )
            return io.NodeOutput(model)

        playground_url = (
            playground_url or _DEFAULT_PLAYGROUND_URL
        ).strip()

        try:
            resp = _post_json(
                playground_url.rstrip("/") + "/get_text_by_tag",
                {"tag": tag},
            )
        except Exception as e:
            print(
                f"[TaggedLoRAChain] playground unreachable at "
                f"{playground_url!r}: {e}; passing model through "
                f"unchanged.",
                flush=True,
            )
            return io.NodeOutput(model)

        if not resp.get("success"):
            print(
                f"[TaggedLoRAChain] tag {tag!r} not available: "
                f"{resp.get('message', 'unknown')}; passing model "
                f"through unchanged.",
                flush=True,
            )
            return io.NodeOutput(model)

        text = resp.get("text", "")
        slot_count = resp.get("slot_count", 1)
        names = _parse_lora_names(text)
        if not names:
            print(
                f"[TaggedLoRAChain] tag {tag!r} ({slot_count} slot(s)) "
                f"has no LoRA names — passing model through unchanged.",
                flush=True,
            )
            return io.NodeOutput(model)

        graph = GraphBuilder()
        current = model
        for name in names:
            node = graph.node(
                "LoraLoaderModelOnly",
                model=current,
                lora_name=name,
                strength_model=float(strength),
            )
            current = node.out(0)

        finalized = graph.finalize()
        print(
            f"[TaggedLoRAChain] tag={tag!r} strength={strength} "
            f"chain [{len(names)}] from {slot_count} slot(s): "
            f"{names} expanded to {len(finalized)} node(s).",
            flush=True,
        )
        return io.NodeOutput(current, expand=finalized)


class KritomaticExtension(ComfyExtension):
    async def get_node_list(self):
        return [TaggedLoRAChain]