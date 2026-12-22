# kritomatic_nodes/taggedtexts/__init__.py
"""
Two-way bridge to the `taggedtexts` playground.

    TaggedTextProvider  — pull a text by tag (source)
    TaggedTextSink      — push a text under a tag (sink)

Provider is the source: it takes a tag, dials the playground, returns
the text registered under that tag.  Sink is the inverse: it takes an
incoming STRING, pushes it to the playground under its tag, and passes
the string through.

THE SINK'S `text` INPUT
=======================
`text` is `optional=True` + `force_input=True`:

  · `force_input=True` → renders as a connection socket, never a
    widget.  A widget here would show an editable field on the node
    and push its empty default on every run, silently overwriting
    the slot.  This is the same structural constraint that Image
    inputs have (they cannot be widgets at all).

  · `optional=True` → the socket does NOT have to be connected.
    ComfyUI's prompt validation will not reject the node for
    leaving it empty.  When nothing is wired in, `execute()` gets
    `None`.

Behaviour:

  · `text` connected (non-None) → push that value to the playground
    under `tag`, pass it through downstream.  Classic sink semantics.

  · `text` NOT connected (None) → pull the current text for `tag`
    from the playground and pass it through downstream.  No push
    (the value is already there; pushing it back would be a no-op
    that adds noise to history).  This is the "the string comes
    from the playground" mode — the node still does its job without
    an upstream connection.

Both nodes error loudly on failure.  The provider has no fallback (it
must produce a string); the sink errors on push failure rather than
silently passing through, because the alternative hides the fact that
the push didn't happen.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from comfy_api.latest import ComfyExtension, io

from pgruntime.ports import base_url_for as _base_url_for


_DEFAULT_PLAYGROUND_URL = _base_url_for("taggedtexts")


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
#  Provider — pull text by tag
# ============================================================================

class TaggedTextProvider(io.ComfyNode):

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="TaggedTextProvider",
            display_name="Tagged Text (Playground)",
            category="text",
            description=(
                "Pulls a text string from the `taggedtexts` playground "
                "by tag name.  The tag widget is saved into the workflow; "
                "re-running later re-pulls whatever text is currently "
                "registered under that tag in the playground."
            ),
            inputs=[
                io.String.Input(
                    "tag",
                    default="",
                    tooltip=(
                        "Tag name to look up in the playground.  Must "
                        "match a slot's tag exactly."
                    ),
                ),
                io.String.Input(
                    "playground_url",
                    default=_DEFAULT_PLAYGROUND_URL,
                    optional=True,
                    tooltip=(
                        "Base URL of the taggedtexts playground."
                    ),
                ),
            ],
            outputs=[
                io.String.Output("text"),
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
                "[TaggedTextProvider] 'tag' is empty.  Set it to the tag "
                "name configured in the taggedtexts playground."
            )
        playground_url = (
            playground_url or _DEFAULT_PLAYGROUND_URL
        ).strip()

        try:
            resp = _post_json(
                playground_url.rstrip("/") + "/get_text_by_tag",
                {"tag": tag},
            )
        except Exception as e:
            raise RuntimeError(
                f"[TaggedTextProvider] playground unreachable at "
                f"{playground_url!r}: {e}"
            ) from e

        if not resp.get("success"):
            raise RuntimeError(
                f"[TaggedTextProvider] tag {tag!r} not available: "
                f"{resp.get('message', 'unknown')}.  "
                f"Open the taggedtexts playground, add a slot with "
                f"this tag, and type text into it."
            )

        text = resp.get("text", "")
        print(
            f"[TaggedTextProvider] tag={tag!r} "
            f"({len(text)} chars) from {playground_url}",
            flush=True,
        )
        return io.NodeOutput(text)


# ============================================================================
#  Sink — push text under a tag, or pull-and-passthrough when no upstream
# ============================================================================

class TaggedTextSink(io.ComfyNode):

    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="TaggedTextSink",
            display_name="Tagged Text Sink (Playground)",
            category="text",
            description=(
                "Pushes an incoming STRING to the `taggedtexts` "
                "playground under a tag.  If a slot with this tag "
                "exists, its text is overwritten (previous text goes "
                "to the slot's history).  If the tag doesn't exist, a "
                "new slot is created.  Passes the string through "
                "unchanged.  The `text` input is optional — connect "
                "an upstream STRING to push that value; leave it "
                "unconnected to pull the current text from the "
                "playground instead (no push, just passthrough)."
            ),
            inputs=[
                io.String.Input(
                    "text",
                    optional=True,
                    force_input=True,
                    tooltip=(
                        "STRING to push.  Optional — connect an upstream "
                        "node's STRING output to push that value; leave "
                        "unconnected to pull the current text for `tag` "
                        "from the playground and pass it through."
                    ),
                ),
                io.String.Input(
                    "tag",
                    default="",
                    tooltip=(
                        "Tag name to push under (or pull from, when "
                        "`text` is not connected).  If a slot with this "
                        "tag already exists it is overwritten; if not, "
                        "a new slot is created."
                    ),
                ),
                io.String.Input(
                    "playground_url",
                    default=_DEFAULT_PLAYGROUND_URL,
                    optional=True,
                    tooltip="Base URL of the taggedtexts playground.",
                ),
            ],
            outputs=[
                io.String.Output("text"),
            ],
        )

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        # Side-effect node (and, when text is not connected, a
        # pull from external state).  Must fire on every execution,
        # even when every input is byte-identical to the last run.
        return str(time.time())

    @classmethod
    def execute(cls, text=None, tag="", playground_url=_DEFAULT_PLAYGROUND_URL):
        tag = (tag or "").strip()
        if not tag:
            raise RuntimeError(
                "[TaggedTextSink] 'tag' is empty.  Set it to the tag "
                "name to push under (or pull from)."
            )
        playground_url = (
            playground_url or _DEFAULT_PLAYGROUND_URL
        ).strip()
        base = playground_url.rstrip("/")

        # ---- Mode 1: text is connected — push that value ----
        if text is not None:
            if not isinstance(text, str):
                text = str(text)

            try:
                resp = _post_json(
                    base + "/set_text_by_tag",
                    {"tag": tag, "text": text},
                    timeout=10.0,
                )
            except Exception as e:
                raise RuntimeError(
                    f"[TaggedTextSink] playground unreachable at "
                    f"{playground_url!r}: {e}"
                ) from e

            if not resp.get("success"):
                raise RuntimeError(
                    f"[TaggedTextSink] push failed: "
                    f"{resp.get('message', 'unknown')}"
                )

            created = bool(resp.get("created", False))
            print(
                f"[TaggedTextSink] {'created' if created else 'updated'} "
                f"tag={tag!r} ({len(text)} chars) at {playground_url}",
                flush=True,
            )
            return io.NodeOutput(text)

        # ---- Mode 2: text is NOT connected — pull from playground ----
        # No push: the value is already in the playground.  Pushing
        # it back would be a no-op that adds noise to the slot's
        # history (the server dedupes by value, but a pull-push loop
        # on every run is still wasted work).
        try:
            resp = _post_json(
                base + "/get_text_by_tag",
                {"tag": tag},
            )
        except Exception as e:
            raise RuntimeError(
                f"[TaggedTextSink] playground unreachable at "
                f"{playground_url!r}: {e}"
            ) from e

        if not resp.get("success"):
            raise RuntimeError(
                f"[TaggedTextSink] tag {tag!r} not available: "
                f"{resp.get('message', 'unknown')}.  "
                f"Either connect a STRING to `text`, or open the "
                f"taggedtexts playground and add a slot with this tag."
            )

        pulled = resp.get("text", "")
        print(
            f"[TaggedTextSink] pulled tag={tag!r} "
            f"({len(pulled)} chars) from {playground_url} "
            f"(no upstream text — passthrough mode)",
            flush=True,
        )
        return io.NodeOutput(pulled)


# ============================================================================
#  Extension — used only if this module is imported standalone; the
#  pack-level entry point registers these nodes via kritomatic_nodes's
#  get_node_list().  Kept here for symmetry with the rest of the pack.
# ============================================================================

class KritomaticExtension(ComfyExtension):
    async def get_node_list(self):
        return [TaggedTextProvider, TaggedTextSink]
