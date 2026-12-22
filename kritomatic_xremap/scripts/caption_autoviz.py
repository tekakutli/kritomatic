#!/usr/bin/env python3
"""Auto-viz: render an annotated HTML for a JSON caption.

Standalone module — knows how to take an image path + caption JSON
text and produce a self-contained HTML file (optionally opening it in
the browser). Doesn't know about prompts, models, or servers; those
live in caption_server.py.

Public API:
    viz_caption_json(image_path, caption_text, open_browser=False)
        -> str | None  (HTML path on success, None if not applicable)

Silent no-op for:
  * caption_text doesn't parse as JSON
  * parsed JSON is not a dict
  * parsed JSON has no top-level arrays of {bbox, ...} items
  * caption_viz.py can't be loaded

These cases mean "this caption isn't a viz-friendly JSON" — not
errors. Warnings go to stderr only for genuine failures (caption_viz
module missing / render exception).

For the primary flow, caption_server.caption_image_via_server calls
this automatically after a successful JSON-prompt caption. For
explicit re-renders (e.g. from a saved caption JSON on disk), call it
directly.

Output: <image_stem>_<schema_type>_viz.html next to the source image.
With open_browser=True, opens via webbrowser.open() (routes to
xdg-open → default browser on Linux).
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent


def _load_caption_viz(viz_path: Path | None = None):
    """Dynamically load caption_viz.py (sibling file).

    Uses importlib so this module can be used whether caption_autoviz is
    reached via sys.path or via importlib from caption_server.
    """
    if viz_path is None:
        viz_path = _HERE / "caption_viz.py"
    resolved = Path(viz_path).resolve()
    spec = importlib.util.spec_from_file_location(
        "kritomatic_caption_viz", str(resolved)
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load caption_viz from {resolved}")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


def viz_caption_json(
    image_path: str | Path,
    caption_text: str,
    *,
    open_browser: bool = False,
) -> str | None:
    """Render an annotated HTML viz for a JSON caption.

    Returns the HTML path on success, None if the caption isn't
    applicable for visualization (not JSON, or JSON without bbox arrays).

    Warnings go to stderr only for genuine failures: caption_viz.py
    missing, region discovery error, or render error. Parse and shape
    mismatches are silent — they mean "no viz for this caption", not
    "something went wrong".

    Output: <image_stem>_<schema_type>_viz.html next to the source image.
    With open_browser=True, the HTML is opened via webbrowser.open()
    (routes to xdg-open → default browser on Linux).
    """
    # -- Load caption_viz.
    try:
        viz = _load_caption_viz()
    except Exception as e:
        print(f"WARNING: caption_viz import failed: {e}", file=sys.stderr)
        return None

    # -- Parse caption JSON. Silent no-op if not JSON — the caption was
    # returned but wasn't structured; nothing to visualize.
    try:
        layout = json.loads(caption_text)
    except (ValueError, TypeError):
        return None
    if not isinstance(layout, dict):
        return None

    # -- Discover bbox arrays. Silent if none — this schema simply isn't
    # a bbox-based one.
    try:
        arrays = viz._discover_region_arrays(layout)
    except Exception as e:
        print(f"WARNING: region discovery failed: {e}", file=sys.stderr)
        return None
    if not arrays:
        return None

    # -- Render.
    try:
        image_p = Path(image_path).expanduser().resolve()
        schema = layout.get("schema_type")
        name_hint = (
            schema if isinstance(schema, str) and schema.strip()
            else arrays[0][0]
        )
        html_path = image_p.with_name(f"{image_p.stem}_{name_hint}_viz.html")
        viz._render_html(image_p, layout, html_path)
    except Exception as e:
        print(f"WARNING: caption_viz render failed: {e}", file=sys.stderr)
        return None

    # -- Optional browser open.
    if open_browser:
        try:
            import webbrowser
            webbrowser.open(html_path.as_uri())
        except Exception as e:
            print(f"WARNING: could not open browser: {e}", file=sys.stderr)

    return str(html_path)