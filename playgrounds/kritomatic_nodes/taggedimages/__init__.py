# kritomatic_nodes/taggedimages/__init__.py
"""
TaggedImageProvider — pulls a single image from the `taggedimages`
playground at execution time, chosen by the `tag` widget.

The tag is stored in the workflow.  Re-running the workflow later
re-queries the playground and returns whatever image is currently
registered under that tag.  If the playground is unreachable or has
no matching tag, the node raises a clear error — there's no sensible
"pass through" for an image source, so failures are loud.

Cache invalidation (`IS_CHANGED`): returns `<tag>:<playground-version>`,
so re-running the same workflow re-pulls only when either the tag
widget changed or the playground state moved (slot added/removed,
image re-uploaded, tag renamed).
"""

from __future__ import annotations

import base64
import io as _io
import json
import urllib.error
import urllib.request

import numpy as np
import torch

from comfy_api.latest import ComfyExtension, io

from pgruntime.ports import base_url_for as _base_url_for


_DEFAULT_PLAYGROUND_URL = _base_url_for("taggedimages")


def _post_json(url, body, timeout=5.0):
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


class TaggedImageProvider(io.ComfyNode):

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="TaggedImageProvider",
            display_name="Tagged Image (Playground)",
            category="image",
            description=(
                "Pulls a single image from the `taggedimages` playground "
                "by tag name.  The tag widget is saved into the workflow; "
                "re-running later re-pulls whatever image is currently "
                "registered under that tag in the playground.  Fails "
                "cleanly when the tag is not registered or the playground "
                "is unreachable."
            ),
            inputs=[
                io.String.Input(
                    "tag",
                    default="",
                    tooltip=(
                        "Tag name to look up in the playground.  Must match "
                        "a slot's tag exactly; the playground logs a "
                        "warning (visible in its UI) when this name is "
                        "requested but not registered."
                    ),
                ),
                io.String.Input(
                    "playground_url",
                    default=_DEFAULT_PLAYGROUND_URL,
                    optional=True,
                    tooltip=(
                        "Base URL of the taggedimages playground.  Leave "
                        "default unless the playground is running on a "
                        "non-standard port."
                    ),
                ),
            ],
            outputs=[
                io.Image.Output("image"),
            ],
        )

    @classmethod
    def IS_CHANGED(cls, tag="", playground_url=_DEFAULT_PLAYGROUND_URL,
                   **kwargs):
        playground_url = (
            playground_url or _DEFAULT_PLAYGROUND_URL
        ).strip()
        try:
            v = _post_json(
                playground_url.rstrip("/") + "/version", {}, timeout=2.0,
            ).get("version") or "empty"
        except Exception:
            v = "unreachable"
        return f"{(tag or '').strip()}:{v}"

    @classmethod
    def execute(cls, tag="", playground_url=_DEFAULT_PLAYGROUND_URL):
        tag = (tag or "").strip()
        if not tag:
            raise RuntimeError(
                "[TaggedImageProvider] 'tag' is empty.  Set it to the tag "
                "name configured in the taggedimages playground."
            )
        playground_url = (
            playground_url or _DEFAULT_PLAYGROUND_URL
        ).strip()

        try:
            resp = _post_json(
                playground_url.rstrip("/") + "/get_image_by_tag",
                {"tag": tag},
            )
        except Exception as e:
            raise RuntimeError(
                f"[TaggedImageProvider] playground unreachable at "
                f"{playground_url!r}: {e}"
            ) from e

        if not resp.get("success"):
            raise RuntimeError(
                f"[TaggedImageProvider] tag {tag!r} not available: "
                f"{resp.get('message', 'unknown')}.  "
                f"Open the taggedimages playground, add a slot with "
                f"this tag, and load an image into it."
            )

        b64 = resp.get("b64") or ""
        if not b64:
            raise RuntimeError(
                f"[TaggedImageProvider] playground returned an empty "
                f"image for tag {tag!r}."
            )

        try:
            raw = base64.b64decode(b64)
            from PIL import Image
            pil = Image.open(_io.BytesIO(raw)).convert("RGB")
            arr = np.asarray(pil, dtype=np.float32) / 255.0
            tensor = torch.from_numpy(arr).unsqueeze(0)  # [1, H, W, 3]
        except Exception as e:
            raise RuntimeError(
                f"[TaggedImageProvider] failed to decode image for tag "
                f"{tag!r}: {e}"
            ) from e

        print(
            f"[TaggedImageProvider] tag={tag!r} "
            f"{tensor.shape[2]}\u00d7{tensor.shape[1]} "
            f"from {playground_url}",
            flush=True,
        )
        return io.NodeOutput(tensor)


class KritomaticExtension(ComfyExtension):
    async def get_node_list(self):
        return [TaggedImageProvider]