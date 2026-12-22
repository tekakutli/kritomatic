"""Dynamic prompt registry for caption_server.py.

Any module in this package directory that defines both of these string
constants is auto-registered:

    PROMPT_LABEL: str   # label shown in the GUI dropdown / CLI --prompt
    PROMPT_TEXT:  str   # the full prompt text sent to the model

Optionally, a module may also declare:

    PROMPT_IS_JSON: bool   # True iff the expected output is a JSON object

Modules declaring PROMPT_IS_JSON=True are collected into
JSON_PROMPT_LABELS. caption_server.py exposes that set as JSON_PROMPTS,
which drives auto token-budget bumping and auto JSON validation in
caption_run.py. So no edit to caption_server.py is required when a new
JSON prompt is dropped in.

Modules are discovered in alphabetical order by filename.

Modules with neither PROMPT_LABEL nor PROMPT_TEXT are treated as helpers
and silently skipped (prefix their name with `_` to be explicit).
Modules that define only one of the two, or whose attributes are not
non-empty strings, produce a warning on stderr and are skipped.  Duplicate
PROMPT_LABEL values keep the first one (alphabetically) and warn about the
rest.

Add a new prompt by dropping a new file in ./prompts/, e.g.

    prompts/layout_json.py
    prompts/text_placement.py
    prompts/receipt_extract.py

Each must define PROMPT_LABEL and PROMPT_TEXT.  No edit to
caption_server.py is required.
"""
from __future__ import annotations

import importlib
import pkgutil
import sys
from pathlib import Path

_PKG_DIR = Path(__file__).resolve().parent


def _discover_prompts() -> tuple[dict[str, str], set[str]]:
    """Return (label→text registry, set of labels marked JSON-output)."""
    registry: dict[str, str] = {}
    json_labels: set[str] = set()

    for mod_info in sorted(pkgutil.iter_modules([str(_PKG_DIR)]),
                           key=lambda m: m.name):
        if mod_info.name.startswith("_"):
            continue

        try:
            mod = importlib.import_module(f".{mod_info.name}", package=__name__)
        except Exception as e:
            print(
                f"WARNING: prompts/{mod_info.name}.py failed to import: {e}",
                file=sys.stderr,
            )
            continue

        label = getattr(mod, "PROMPT_LABEL", None)
        text = getattr(mod, "PROMPT_TEXT", None)

        # Helper module (no prompt constants at all): silent skip.
        if label is None and text is None:
            continue

        if not isinstance(label, str) or not label.strip():
            print(
                f"WARNING: prompts/{mod_info.name}.py missing non-empty "
                f"str PROMPT_LABEL; skipped",
                file=sys.stderr,
            )
            continue

        if not isinstance(text, str) or not text.strip():
            print(
                f"WARNING: prompts/{mod_info.name}.py missing non-empty "
                f"str PROMPT_TEXT; skipped",
                file=sys.stderr,
            )
            continue

        if label in registry:
            print(
                f"WARNING: duplicate PROMPT_LABEL {label!r} from "
                f"prompts/{mod_info.name}.py; skipped",
                file=sys.stderr,
            )
            continue

        registry[label] = text

        # Optional JSON marker. Strict `is True` so a truthy non-bool
        # (e.g. accidental string) doesn't accidentally enable auto
        # JSON validation downstream.
        if getattr(mod, "PROMPT_IS_JSON", False) is True:
            json_labels.add(label)

    return registry, json_labels


PROMPT_REGISTRY: dict[str, str]
JSON_PROMPT_LABELS: set[str]
PROMPT_REGISTRY, JSON_PROMPT_LABELS = _discover_prompts()

__all__ = ["PROMPT_REGISTRY", "JSON_PROMPT_LABELS"]
