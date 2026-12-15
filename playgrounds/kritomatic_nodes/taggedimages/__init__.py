# kritomatic_nodes/taggedimages/__init__.py
"""
Two-way bridge to the `taggedimages` playground.

    TaggedImageProvider  — pull a single image by tag (source)
    TaggedImageSink      — push a single image under a tag (sink)

Provider is the source: it takes a tag, dials the playground, returns
the image registered under that tag.  Sink is the inverse: it takes an
incoming IMAGE, encodes it to PNG, pushes it to the playground under
its tag, and passes the image through.  A sink push to a tag that
doesn't exist creates the slot; a push to an existing tag overwrites
its image (previous image goes to that slot's history, same as a
browser upload).

Both nodes error loudly on failure.  The provider has no fallback (it
must produce an image); the sink could in principle pass through on
push failure, but doing so would silently hide that the push didn't
happen — worse than an error, because the user thinks it worked.  If
you need soft-fail behaviour, connect the sink downstream of a
SaveImage or wrap the workflow appropriately.
"""

from __future__ import annotations

import base64
import io as _io
import json
import time
import urllib.error
import urllib.request

import numpy as np
import torch

from comfy_api.latest import ComfyExtension, io

from PIL import Image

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


# ============================================================================
#  Provider — pull image by tag
# ============================================================================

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


# ============================================================================
#  Sink — push image under a tag
# ============================================================================

def _tensor_to_png_b64(tensor):
    """Convert a ComfyUI IMAGE tensor to base64 PNG bytes.

    ComfyUI IMAGE convention: torch.Tensor of shape [B, H, W, C],
    dtype float32, range [0, 1].  Takes the first frame of the batch
    (playground slots hold one image each), converts to a uint8 RGB
    PNG, and returns (b64, width, height, batch_size).  Any channel
    layout that PIL's `Image.fromarray` accepts for the derived array
    (3-ch RGB, 4-ch RGBA, 1-ch L) is normalized to RGB — matching
    what the provider does on the pull side.

    Raises ValueError on malformed input — callers surface this as a
    RuntimeError so ComfyUI shows a clean error in the node's status.
    """
    if not hasattr(tensor, "shape"):
        raise ValueError(
            f"expected a tensor, got {type(tensor).__name__}"
        )
    if tensor.ndim != 4:
        raise ValueError(
            f"expected 4-D tensor [B, H, W, C], got {tensor.ndim}-D "
            f"with shape {tuple(tensor.shape)}"
        )

    arr = tensor[0].detach().cpu().numpy()

    if arr.dtype != np.float32:
        arr = arr.astype(np.float32)
    arr = np.clip(arr, 0.0, 1.0)
    arr = (arr * 255.0).round().astype(np.uint8)

    # PIL handles (H, W, 3) and (H, W, 4) directly.  For (H, W, 1),
    # drop the trailing axis so PIL sees (H, W) → mode "L".
    if arr.shape[2] == 1:
        arr = arr[:, :, 0]

    pil = Image.fromarray(arr)
    if pil.mode != "RGB":
        pil = pil.convert("RGB")

    buf = _io.BytesIO()
    pil.save(buf, "PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")

    return b64, pil.width, pil.height, int(tensor.shape[0])


class TaggedImageSink(io.ComfyNode):

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="TaggedImageSink",
            display_name="Tagged Image Sink (Playground)",
            category="image",
            description=(
                "Pushes an incoming IMAGE to the `taggedimages` "
                "playground under a tag.  If a slot with this tag "
                "exists, its image is overwritten (previous image goes "
                "to the slot's history).  If the tag doesn't exist, a "
                "new slot is created.  Passes the image through "
                "unchanged, so it can sit mid-pipeline without breaking "
                "the chain.  Runs on every graph execution — side-"
                "effect nodes always execute, regardless of cache."
            ),
            inputs=[
                io.Image.Input(
                    "image",
                    tooltip=(
                        "The image to push.  Only the first frame of a "
                        "batch is pushed (playground slots hold one "
                        "image each); subsequent frames are dropped "
                        "with a log line."
                    ),
                ),
                io.String.Input(
                    "tag",
                    default="",
                    tooltip=(
                        "Tag name to push under.  Whitespace is trimmed, "
                        "matching is case-sensitive.  If a slot with "
                        "this tag already exists it is overwritten; if "
                        "not, a new slot is created."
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
    def IS_CHANGED(cls, **kwargs):
        # Side-effect node.  The push must fire on every execution,
        # even when the incoming image and every other input is
        # byte-identical to the last run.  Returning a value that
        # changes on every call forces ComfyUI to re-execute this
        # node (and re-fire the push) instead of returning a cached
        # result.  This also re-executes anything downstream of the
        # passthrough — which is correct, because a re-pushed image
        # is a new observable state change.
        return str(time.time())

    @classmethod
    def execute(cls, image, tag="", playground_url=_DEFAULT_PLAYGROUND_URL):
        tag = (tag or "").strip()
        if not tag:
            raise RuntimeError(
                "[TaggedImageSink] 'tag' is empty.  Set it to the tag "
                "name to push under."
            )
        playground_url = (
            playground_url or _DEFAULT_PLAYGROUND_URL
        ).strip()

        if image is None:
            raise RuntimeError(
                "[TaggedImageSink] no image input — connect an IMAGE "
                "output to this node's image input."
            )

        try:
            b64, w, h, batch = _tensor_to_png_b64(image)
        except Exception as e:
            raise RuntimeError(
                f"[TaggedImageSink] failed to encode image: {e}"
            ) from e

        if batch > 1:
            print(
                f"[TaggedImageSink] batch size {batch} — pushing only "
                f"the first image; remaining {batch - 1} ignored "
                f"(playground slots hold one image each).",
                flush=True,
            )

        try:
            resp = _post_json(
                playground_url.rstrip("/") + "/set_image_by_tag",
                {"tag": tag, "image_b64": b64},
                timeout=15.0,
            )
        except Exception as e:
            raise RuntimeError(
                f"[TaggedImageSink] playground unreachable at "
                f"{playground_url!r}: {e}"
            ) from e

        if not resp.get("success"):
            raise RuntimeError(
                f"[TaggedImageSink] push failed: "
                f"{resp.get('message', 'unknown')}"
            )

        created = bool(resp.get("created", False))
        print(
            f"[TaggedImageSink] {'created' if created else 'updated'} "
            f"tag={tag!r} ({w}\u00d7{h}) at {playground_url}",
            flush=True,
        )

        return io.NodeOutput(image)


# ============================================================================
#  Extension — used only if this module is imported standalone; the
#  pack-level entry point registers these nodes via kritomatic_nodes's
#  get_node_list().  Kept here for symmetry with the rest of the pack.
# ============================================================================

class KritomaticExtension(ComfyExtension):
    async def get_node_list(self):
        return [TaggedImageProvider, TaggedImageSink]