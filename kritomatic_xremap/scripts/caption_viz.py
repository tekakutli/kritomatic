#!/usr/bin/env python3
"""
caption_viz.py — render any caption JSON output as an annotated image.

Usage:
    python3 caption_viz.py IMAGE --layout JSON [--png] [--open] [--out PATH]

The schema is auto-discovered: every top-level array whose items contain
a `bbox` field gets rendered. Works for any prompt that emits a `bbox`-
based schema — Layout JSON, Text Placement, Manga Panels, Faces, Text
Blobs, Content Bounds, and any future prompt you add — with no edits to
this file.

The `--layout` flag is legacy (originally for Layout JSON) and now
accepts any caption JSON output. `--json` is an alias.

Opportunistic visual features (activate when the field is present):

  suitability (float 0-1)   -> border opacity 0.35 .. 1.0
  text_color (hex)          -> preview text inside the box in that color
  needs_scrim: true         -> small ◐ badge in the label
  array name contains
    "avoid"                 -> red hatched (dashed border + diagonal fill)
  parent_id / parent_panel  -> parent drawn first, child on top (z-order)
  reading_order             -> "#N" prefix in the label
  document.reading_direction, eye_path, face_count, text_blob_count,
  color_mode, primary_language, page_notes, notes
                            -> shown in the header

Interactive (click behavior):
  * Box with a `text` field → click box body → copy text to clipboard.
  * Box with NO `text` field → click box body → crop the region (download
    PNG). This is the default for content_bounds, faces, text_placement,
    manga_panels (panels/embedded_images), and non-text layout regions.
  * Any box → click the ✂ button → crop the region, regardless of text.
  * .avoid zones are informational only (not clickable).
  * Hover → tooltip with descriptive field; ⧉ hint on copyable boxes;
    ✂ button on boxes ≥ 0.5% of canvas.

Crop is synchronous — canvas.toDataURL() → anchor.click() happens inside
the user click handler with no awaits in between, so the download is
never blocked by the browser's user-gesture policy. File lands in
Downloads as <image_stem>_<region_id>.png.

Default output filename uses the JSON's `schema_type` (or first array
name if missing): <image_stem>_<schema>_viz.html.

The HTML path is printed to stdout (so `xdg-open $(...)` works).
Diagnostics go to stderr.
"""

import argparse
import base64
import hashlib
import json
import math
import sys
from collections import Counter
from pathlib import Path

# ------------------------------------------------------------------ presets

PRESET_TYPE_COLORS = {
    "title":        "#e11d48",
    "subtitle":     "#f97316",
    "body":         "#eab308",
    "bullet_list":  "#84cc16",
    "caption":      "#22c55e",
    "table":        "#14b8a6",
    "chart":        "#06b6d4",
    "image":        "#3b82f6",
    "logo":         "#8b5cf6",
    "header":       "#a855f7",
    "footer":       "#d946ef",
    "slide_number": "#ec4899",
    "callout":      "#f43f5e",
    "button":       "#fb923c",
    "cta":          "#fbbf24",
    "decorative":   "#94a3b8",
    "headline":     "#e11d48",
    "subheadline":  "#f97316",
    "tagline":      "#a855f7",
    "credit":       "#94a3b8",
    "pull_quote":   "#06b6d4",
    "regular":      "#3b82f6",
    "spillover":    "#06b6d4",
    "flashback":    "#f59e0b",
    "inset":        "#8b5cf6",
    "speech":       "#22c55e",
    "thought":      "#84cc16",
    "shout":        "#ef4444",
    "whisper":      "#a855f7",
    "narration":    "#eab308",
    "sfx":          "#f43f5e",
    "footnote":     "#94a3b8",
    "chapter_title":"#ec4899",
    "page_number":  "#64748b",
    "phone_screen":     "#ec4899",
    "tv_screen":        "#06b6d4",
    "mirror":           "#a855f7",
    "photograph":       "#f97316",
    "book_page":        "#eab308",
    "painting":         "#f59e0b",
    "video_call":       "#22c55e",
    "social_media_ui":  "#ec4899",
    "flashback_frame":  "#f59e0b",
    "inset_frame":      "#8b5cf6",
    "direct":       "#3b82f6",
    "reflection":   "#a855f7",
    "displayed":    "#ec4899",
    "frontal":      "#3b82f6",
    "three_quarter":"#06b6d4",
    "profile":      "#8b5cf6",
    "back":         "#64748b",
    "label":        "#f97316",
    "sign":         "#3b82f6",
    "watermark":    "#64748b",
    "subtitle":     "#22c55e",
    "ui_text":      "#ec4899",
    "handwriting":  "#a855f7",
    "content":      "#22c55e",
    "empty":        "#64748b",
    "letterbox":    "#64748b",
    "pillarbox":    "#64748b",
    "white_margin": "#94a3b8",
    "black_bar":    "#475569",
    "solid_color":  "#64748b",
    "transparent":  "#94a3b8",
    "scan_edge":    "#94a3b8",
    "frame":        "#f59e0b",
    "composition_border": "#f59e0b",
    "vignette":     "#64748b",
    "background":   "#64748b",
    "shadow":       "#475569",
    "avoid":        "#ef4444",
    "unknown":      "#64748b",
    "other":        "#64748b",
}

PREVIEW_TEXT = {
    "headline":    "HEADLINE",
    "subheadline": "Subheadline",
    "body":        "Body text lorem ipsum…",
    "caption":     "caption",
    "cta":         "→ CALL TO ACTION",
    "tagline":     "TAGLINE",
    "credit":      "credit",
    "pull_quote":  "\u201cquote\u201d",
}

_PREVIEW_SIZE = {"large": 15, "medium": 11, "small": 9, "tiny": 7}

# Minimum normalized area (in 0-1000² units; canvas = 1,000,000) for a
# box to show a ✂ button. Click-to-crop works regardless of size when
# there's no text — the button is only about visual discoverability.
_CROP_BTN_MIN_AREA = 5000  # 0.5% of canvas


# ------------------------------------------------------------------ helpers

def eprint(*a, **k):
    print(*a, file=sys.stderr, **k)


def clamp(v, lo=0, hi=1000):
    try:
        return max(lo, min(hi, int(round(float(v)))))
    except (TypeError, ValueError):
        return lo


def esc(s):
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _hsl_to_rgb(h, s, l):
    h = h / 360.0
    s = s / 100.0
    l = l / 100.0
    if s == 0:
        r = g = b = l
    else:
        def hue2rgb(p, q, t):
            if t < 0: t += 1
            if t > 1: t -= 1
            if t < 1 / 6: return p + (q - p) * 6 * t
            if t < 1 / 2: return q
            if t < 2 / 3: return p + (q - p) * (2 / 3 - t) * 6
            return p
        q = l * (1 + s) if l < 0.5 else l + s - l * s
        p = 2 * l - q
        r = hue2rgb(p, q, h + 1 / 3)
        g = hue2rgb(p, q, h)
        b = hue2rgb(p, q, h - 1 / 3)
    return int(r * 255), int(g * 255), int(b * 255)


def _color_for_type_hex(type_str: str) -> str:
    if type_str in PRESET_TYPE_COLORS:
        return PRESET_TYPE_COLORS[type_str]
    h = hashlib.md5(type_str.encode("utf-8")).digest()
    hue = ((h[0] << 8) | h[1]) % 360
    sat = 55 + (h[2] % 30)
    light = 55 + (h[3] % 15)
    r, g, b = _hsl_to_rgb(hue, sat, light)
    return f"#{r:02x}{g:02x}{b:02x}"


def _hex_to_rgb(hex_color):
    if (not isinstance(hex_color, str)
            or not hex_color.startswith("#")
            or len(hex_color) != 7):
        return (100, 116, 139)
    try:
        return (int(hex_color[1:3], 16),
                int(hex_color[3:5], 16),
                int(hex_color[5:7], 16))
    except ValueError:
        return (100, 116, 139)


def _clamp_bbox(bbox):
    if not isinstance(bbox, (list, tuple)) or len(bbox) < 4:
        return None
    x1, y1, x2, y2 = (clamp(v) for v in bbox[:4])
    if x2 <= x1 or y2 <= y1:
        return None
    return (x1, y1, x2, y2)


def _mime_for(path: Path) -> str:
    return {
        ".png":  "image/png",
        ".jpg":  "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif":  "image/gif",
    }.get(path.suffix.lower(), "application/octet-stream")


def _load_font(size: int):
    from PIL import ImageFont
    for p in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "C:\\Windows\\Fonts\\arialbd.ttf",
    ):
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    return ImageFont.load_default()


# ------------------------------------------------------------------ schema discovery

def _discover_region_arrays(layout: dict) -> list[tuple[str, list[dict]]]:
    arrays = []
    for key, val in layout.items():
        if key in ("document", "schema_type"):
            continue
        if not isinstance(val, list):
            continue
        items = [x for x in val if isinstance(x, dict) and "bbox" in x]
        if items:
            arrays.append((key, items))
    return arrays


def _is_avoid(array_name: str, item: dict) -> bool:
    if "avoid" in array_name.lower():
        return True
    if "what" in item and not any(f in item for f in ("type", "kind", "role")):
        return True
    return False


def _pick_type_and_subtype(array_name: str, item: dict) -> tuple[str, str | None]:
    if _is_avoid(array_name, item):
        return "avoid", None

    for field in ("type", "kind", "role"):
        v = item.get(field)
        if isinstance(v, str) and v.strip():
            return v.strip(), None

    source = item.get("source")
    angle = item.get("angle")
    if isinstance(source, str) and source.strip():
        subtype = angle.strip() if isinstance(angle, str) and angle.strip() else None
        return source.strip(), subtype

    if isinstance(angle, str) and angle.strip():
        return angle.strip(), None

    cat = item.get("category")
    if isinstance(cat, str) and cat.strip():
        return cat.strip(), None

    return "other", None


def _pick_metric(item: dict) -> str:
    for field in ("confidence", "suitability"):
        v = item.get(field)
        if isinstance(v, (int, float)):
            v = max(0.0, min(1.0, float(v)))
            return f"{int(round(v * 100))}%"
    return ""


def _pick_id(array_name: str, item: dict, idx: int) -> str:
    v = item.get("id")
    if isinstance(v, str) and v.strip():
        return v.strip()
    prefix = (array_name or "x")[:2]
    return f"{prefix}{idx + 1}"


def _build_label(array_name: str, item: dict, idx: int) -> str:
    parts = []

    ro = item.get("reading_order")
    if isinstance(ro, (int, float)) and ro > 0:
        parts.append(f"#{int(ro)}")

    parts.append(_pick_id(array_name, item, idx))

    type_str, subtype_str = _pick_type_and_subtype(array_name, item)
    parts.append(type_str)

    if subtype_str:
        parts.append(subtype_str)

    metric = _pick_metric(item)
    if metric:
        parts.append(metric)

    if _is_avoid(array_name, item) and item.get("what"):
        what = str(item["what"])
        if len(what) > 30:
            what = what[:28] + "…"
        parts.append(what)

    return " · ".join(parts)


def _build_tooltip(item: dict) -> str:
    for field in ("text", "reasoning", "content_description", "description",
                  "visual_description", "reason", "what", "notes", "alignment"):
        v = item.get(field)
        if isinstance(v, str) and v.strip():
            return v.strip()[:400].replace("\n", " ⏎ ")

    meta = item.get("metadata")
    if isinstance(meta, dict):
        for field in ("visual_description", "content_description", "description"):
            v = meta.get(field)
            if isinstance(v, str) and v.strip():
                return v.strip()[:400].replace("\n", " ⏎ ")

    face_parts = []
    for field in ("angle", "visibility", "source", "expression"):
        v = item.get(field)
        if isinstance(v, str) and v.strip():
            face_parts.append(f"{field}={v.strip()}")
    if face_parts:
        return " | ".join(face_parts)

    cb_parts = []
    for field in ("edge", "kind", "color", "uniform"):
        v = item.get(field)
        if v is None or v == "" or isinstance(v, (dict, list)):
            continue
        cb_parts.append(f"{field}={v}")
    if cb_parts:
        return " | ".join(cb_parts)

    return ""


def _build_copy_text(item: dict) -> str:
    """Return the string copied on click. Empty if there's no text.

    Only the `text` field is copyable. When absent or empty, the click
    on the box body triggers a crop instead. Tooltip fallback (which
    produced useless strings like "kind=content | uniform=True") was
    removed on purpose.
    """
    t = item.get("text")
    if isinstance(t, str) and t.strip():
        return t
    return ""


def _draw_order(items: list[dict]) -> list[dict]:
    def key(pair):
        idx, item = pair
        parent = item.get("parent_id") or item.get("parent_panel")
        has_parent = 1 if parent is not None else 0
        ro = item.get("reading_order")
        ro_val = int(ro) if isinstance(ro, (int, float)) else 999
        return (has_parent, ro_val, idx)
    return [item for _, item in sorted(enumerate(items), key=key)]


def _preview_text_for(item: dict) -> str:
    role = item.get("role") or item.get("type") or "text"
    if not isinstance(role, str):
        role = "text"
    return PREVIEW_TEXT.get(role, role)


def _build_header_meta(layout: dict) -> str:
    doc = layout.get("document") or {}
    parts = []
    schema = layout.get("schema_type")
    if isinstance(schema, str) and schema.strip():
        parts.append(schema.strip())
    for k in ("layout_type", "orientation"):
        v = doc.get(k)
        if isinstance(v, str) and v.strip():
            parts.append(v.strip())
    w, h = doc.get("width"), doc.get("height")
    if isinstance(w, (int, float)) and isinstance(h, (int, float)):
        parts.append(f"{int(w)}×{int(h)}")
    return " · ".join(parts) if parts else "(no metadata)"


def _build_header_extras(layout: dict) -> list[str]:
    doc = layout.get("document") or {}
    extras = []
    if isinstance(doc.get("reading_direction"), str) and doc["reading_direction"].strip():
        extras.append(f"reading_direction: {doc['reading_direction']}")
    if isinstance(doc.get("color_mode"), str) and doc["color_mode"].strip():
        extras.append(f"color_mode: {doc['color_mode']}")
    if isinstance(doc.get("primary_language"), str) and doc["primary_language"].strip():
        extras.append(f"primary_language: {doc['primary_language']}")
    if isinstance(doc.get("face_count"), (int, float)):
        extras.append(f"face_count: {int(doc['face_count'])}")
    if isinstance(doc.get("text_blob_count"), (int, float)):
        extras.append(f"text_blob_count: {int(doc['text_blob_count'])}")
    if isinstance(doc.get("page_notes"), str) and doc["page_notes"].strip():
        extras.append(f"page_notes: {doc['page_notes']}")
    if isinstance(doc.get("notes"), str) and doc["notes"].strip():
        extras.append(f"notes: {doc['notes']}")
    return extras


# ------------------------------------------------------------------ HTML render

def _render_html(image_path: Path, layout: dict, out_path: Path) -> None:
    img_bytes = image_path.read_bytes()
    b64 = base64.b64encode(img_bytes).decode("ascii")
    mime = _mime_for(image_path)

    arrays = _discover_region_arrays(layout)

    legend_counts = Counter()
    for arr_name, items in arrays:
        for item in items:
            t, _ = _pick_type_and_subtype(arr_name, item)
            legend_counts[t] += 1
    legend_items = sorted(legend_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    legend_html = "".join(
        f'<span><span class="sw" style="background:{_color_for_type_hex(t)}">'
        f'</span>{esc(t)} <span class="cnt">×{n}</span></span>'
        for t, n in legend_items
    )

    box_bits = []
    z_counter = 0
    for arr_name, items in arrays:
        ordered = _draw_order(items)
        for idx, item in enumerate(ordered):
            bbox = _clamp_bbox(item.get("bbox"))
            if bbox is None:
                continue
            x1, y1, x2, y2 = bbox
            z_counter += 1

            type_str, _ = _pick_type_and_subtype(arr_name, item)
            is_avoid = _is_avoid(arr_name, item)
            color_hex = _color_for_type_hex(type_str)
            color_rgb = _hex_to_rgb(color_hex)

            label = _build_label(arr_name, item, idx)
            tooltip = _build_tooltip(item)
            rid = _pick_id(arr_name, item, idx)

            label_transform = "translateY(0)" if y1 < 40 else "translateY(-100%)"

            border_alpha = 1.0
            if isinstance(item.get("suitability"), (int, float)):
                suit = max(0.0, min(1.0, float(item["suitability"])))
                border_alpha = 0.35 + suit * 0.65

            pos_style = (
                f"left:{x1/10:.2f}%;top:{y1/10:.2f}%;"
                f"width:{(x2-x1)/10:.2f}%;height:{(y2-y1)/10:.2f}%;"
                f"z-index:{z_counter}"
            )

            if is_avoid:
                box_bits.append(
                    f'<div class="avoid" '
                    f'style="{pos_style}" '
                    f'title="{esc(tooltip)}">'
                    f'<span class="lbl">{esc(label)}</span>'
                    f'</div>'
                )
                continue

            copy_text = _build_copy_text(item)
            copy_attr = (
                f' data-copy="{esc(copy_text)}"' if copy_text else ''
            )
            copyable_class = ' copyable' if copy_text else ''

            scrim_badge = ""
            if item.get("needs_scrim") is True:
                scrim_badge = '<span class="badge-scrim" title="needs scrim / shadow">◐</span>'

            preview_html = ""
            if isinstance(item.get("text_color"), str):
                tc = item["text_color"]
                size_class = item.get("size_class") or "medium"
                preview_size = _PREVIEW_SIZE.get(size_class, 11)
                preview_html = (
                    f'<div class="preview" '
                    f'style="color:{esc(tc)};font-size:{preview_size}px">'
                    f'{esc(_preview_text_for(item))}</div>'
                )

            if border_alpha < 1.0:
                r, g, b = color_rgb
                border_color = f"rgba({r},{g},{b},{border_alpha:.2f})"
            else:
                border_color = color_hex

            area = (x2 - x1) * (y2 - y1)
            crop_btn = ""
            if area >= _CROP_BTN_MIN_AREA:
                crop_btn = '<button class="crop-btn" title="Crop this region">✂</button>'

            box_bits.append(
                f'<div class="box{copyable_class}"{copy_attr} '
                f'data-region="{esc(rid)}" '
                f'data-bbox="{x1},{y1},{x2},{y2}" '
                f'style="{pos_style};border-color:{border_color}" '
                f'title="{esc(tooltip)}">'
                f'<span class="lbl" '
                f'style="color:{color_hex};transform:{label_transform}">'
                f'{esc(label)}{scrim_badge}</span>'
                f'{preview_html}'
                f'{crop_btn}'
                f'</div>'
            )

    header_meta = _build_header_meta(layout)
    header_extras = _build_header_extras(layout)
    extras_html = ""
    if header_extras:
        extras_html = (
            '<p class="meta">'
            + " · ".join(esc(e) for e in header_extras)
            + "</p>"
        )

    doc = layout.get("document") or {}
    eye_path = doc.get("eye_path")
    eyepath_html = ""
    if isinstance(eye_path, str) and eye_path.strip():
        eyepath_html = f'<p class="eyepath">👁 {esc(eye_path)}</p>'

    raw_json = esc(json.dumps(layout, ensure_ascii=False, indent=2))
    image_stem_js = json.dumps(image_path.stem)

    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Caption viz · {esc(image_path.name)}</title>
<style>
  :root {{ color-scheme: dark; }}
  body {{
    margin: 16px;
    font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif;
    background: #0f172a; color: #e2e8f0;
  }}
  h1 {{ font-size: 14px; font-weight: 600; margin: 0 0 8px; color: #cbd5e1; }}
  .eyepath {{ margin: 0 0 8px; font-size: 12px; color: #94a3b8; font-style: italic; }}
  .meta {{ margin: 0 0 12px; font-size: 12px; color: #94a3b8; }}
  .legend {{
    display: flex; flex-wrap: wrap; gap: 8px 14px;
    margin-bottom: 10px; font-size: 12px;
  }}
  .legend span {{ display: inline-flex; align-items: center; gap: 5px; }}
  .legend .sw {{ width: 12px; height: 12px; border-radius: 2px; display: inline-block; }}
  .legend .cnt {{ color: #64748b; }}
  .hint {{ margin: 0 0 14px; font-size: 12px; color: #64748b; }}
  .viz {{
    position: relative; display: inline-block; line-height: 0;
    border-radius: 4px; box-shadow: 0 2px 20px rgba(0,0,0,0.4);
  }}
  .viz img {{ display: block; max-width: 100%; height: auto; }}

  .box {{
    position: absolute; box-sizing: border-box;
    border: 2px solid; border-radius: 3px;
    cursor: pointer; transition: background 0.08s;
    background: rgba(255,255,255,0.03);
  }}
  .box:hover {{ background: rgba(255,255,255,0.12); }}
  .box > .lbl {{
    position: absolute; top: 0; left: 0;
    background: rgba(15,23,42,0.94);
    font-size: 10px; line-height: 1.4;
    padding: 3px 6px; border-radius: 3px;
    white-space: nowrap; pointer-events: none;
    display: inline-flex; align-items: center; gap: 4px;
  }}
  .box .badge-scrim {{ color: #fbbf24; font-size: 11px; }}
  .box .preview {{
    position: absolute; left: 8px; top: 32px; right: 8px;
    font-weight: 700; line-height: 1.2;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    text-shadow: 0 1px 2px rgba(0,0,0,0.85);
    pointer-events: none;
  }}

  /* Copy affordance — visible on hover for copyable boxes */
  .box.copyable:hover::after {{
    content: '⧉';
    position: absolute;
    top: 0; right: 0;
    background: rgba(15,23,42,0.94);
    color: #94a3b8;
    padding: 2px 6px;
    font-size: 12px;
    line-height: 1.3;
    border-radius: 0 3px 0 3px;
    pointer-events: none;
    font-weight: 700;
  }}

  /* Crop button — real clickable target, bottom-right, on hover */
  .crop-btn {{
    position: absolute;
    bottom: 0; right: 0;
    background: rgba(15,23,42,0.94);
    color: #fbbf24;
    border: none;
    padding: 3px 8px;
    font-size: 14px;
    line-height: 1;
    cursor: pointer;
    opacity: 0;
    transition: opacity 0.1s, background 0.1s, color 0.1s;
    border-radius: 3px 0 3px 0;
    font-weight: 700;
    font-family: inherit;
    z-index: 5;
  }}
  .box:hover .crop-btn,
  .crop-btn:focus,
  .crop-btn:hover {{ opacity: 1; }}
  .crop-btn:hover {{
    background: rgba(15,23,42,1);
    color: #f59e0b;
  }}

  .box.copied, .box.saved {{ animation: pulse 0.45s ease; }}
  @keyframes pulse {{
    0%   {{ background: rgba(34,197,94,0.55); }}
    100% {{ background: rgba(255,255,255,0.03); }}
  }}

  .avoid {{
    position: absolute; box-sizing: border-box;
    border: 2px dashed #ef4444; border-radius: 3px;
    background: repeating-linear-gradient(
      45deg,
      rgba(239,68,68,0.16), rgba(239,68,68,0.16) 8px,
      transparent 8px, transparent 16px
    );
    pointer-events: none;
  }}
  .avoid > .lbl {{
    position: absolute; top: 0; left: 0;
    background: rgba(15,23,42,0.94); color: #fca5a5;
    font-size: 10px; line-height: 1.4; padding: 2px 5px;
    border-radius: 3px; white-space: nowrap;
  }}

  #toast {{
    position: fixed;
    left: 50%; bottom: 24px;
    transform: translateX(-50%) translateY(20px);
    background: rgba(15,23,42,0.96);
    color: #f1f5f9;
    padding: 10px 16px;
    border-radius: 6px;
    font-size: 13px;
    border: 1px solid #334155;
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.18s, transform 0.18s;
    z-index: 9999;
    max-width: 80vw;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    box-shadow: 0 4px 20px rgba(0,0,0,0.5);
  }}
  #toast.show {{
    opacity: 1;
    transform: translateX(-50%) translateY(0);
  }}

  details {{ margin-top: 18px; }}
  summary {{ cursor: pointer; color: #94a3b8; font-size: 12px; }}
  pre {{
    background: #1e293b; padding: 10px 12px; border-radius: 4px;
    font-size: 11px; overflow: auto; max-height: 500px;
    color: #cbd5e1; border: 1px solid #334155;
  }}
</style>
</head>
<body>
<h1>{esc(image_path.name)} — {esc(header_meta)}</h1>
{eyepath_html}
{extras_html}
<div class="legend">{legend_html}</div>
<p class="hint">💡 Click a box to copy text if it has any, otherwise to crop the region. Click ✂ to always crop. Hover for a tooltip.</p>
<div class="viz">
  <img alt="" src="data:{mime};base64,{b64}">
  {''.join(box_bits)}
</div>
<details>
  <summary>Raw JSON</summary>
  <pre>{raw_json}</pre>
</details>
<div id="toast"></div>
<script>
var IMAGE_STEM = {image_stem_js};

(function () {{
  const toast = document.getElementById('toast');
  let toastTimer = null;

  function showToast(msg) {{
    if (!toast) return;
    toast.textContent = msg;
    toast.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove('show'), 2800);
  }}

  function flashBox(box, cls) {{
    if (!box) return;
    box.classList.add(cls);
    setTimeout(() => box.classList.remove(cls), 600);
  }}

  // ---- sync legacy copy (works on file:// where navigator.clipboard
  //      is unavailable because it's not a secure context)
  function legacyCopy(text) {{
    try {{
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.left = '-9999px';
      ta.style.top = '0';
      document.body.appendChild(ta);
      ta.focus();
      ta.select();
      const ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return ok;
    }} catch (e) {{
      return false;
    }}
  }}

  // ---- copy text to clipboard. Called SYNCHRONOUSLY from the click
  //      handler so the user gesture is preserved when we call
  //      navigator.clipboard.writeText (which needs gesture context).
  function copyTextToClipboard(text) {{
    if (!text) return Promise.resolve(false);
    if (navigator.clipboard && window.isSecureContext) {{
      try {{
        return navigator.clipboard.writeText(text).then(
          () => true,
          () => legacyCopy(text)
        );
      }} catch (e) {{
        return Promise.resolve(legacyCopy(text));
      }}
    }}
    return Promise.resolve(legacyCopy(text));
  }}

  // ---- synchronous crop download. No Promises, no awaits: everything
  //      runs inside the click handler's user-gesture context, so the
  //      browser's "must be user-initiated" policy for downloads is
  //      satisfied. Uses canvas.toDataURL (synchronous) — NOT toBlob
  //      which would break the gesture context.
  function canvasCropSync(bbox, filename) {{
    const img = document.querySelector('.viz img');
    if (!img) throw new Error('no source image');
    if (!img.complete) throw new Error('image not loaded yet');
    const W = img.naturalWidth, H = img.naturalHeight;
    if (!W || !H) throw new Error('image has no dimensions');
    const [x1, y1, x2, y2] = bbox;
    const px1 = Math.max(0, Math.round(x1 / 1000 * W));
    const py1 = Math.max(0, Math.round(y1 / 1000 * H));
    const px2 = Math.min(W, Math.round(x2 / 1000 * W));
    const py2 = Math.min(H, Math.round(y2 / 1000 * H));
    const w = px2 - px1, h = py2 - py1;
    if (w <= 0 || h <= 0) throw new Error('empty bbox');
    const canvas = document.createElement('canvas');
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(img, px1, py1, w, h, 0, 0, w, h);
    const dataUrl = canvas.toDataURL('image/png');
    const a = document.createElement('a');
    a.href = dataUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    return {{ w: w, h: h }};
  }}

  function doCrop(box) {{
    const bbox = box.dataset.bbox.split(',').map(Number);
    const id = box.dataset.region || 'crop';
    const filename = IMAGE_STEM + '_' + id + '.png';
    try {{
      const res = canvasCropSync(bbox, filename);
      showToast('✓ Saved: ' + filename + ' (' + res.w + '×' + res.h + ')');
      flashBox(box, 'saved');
    }} catch (e) {{
      showToast('✗ Crop failed: ' + (e && e.message ? e.message : 'unknown'));
    }}
  }}

  // ---- click handler. NOT async — everything up to the gesture-needing
  //      operations runs synchronously.
  document.addEventListener('click', (e) => {{
    // Explicit crop button — always crops.
    const cropBtn = e.target.closest('.crop-btn');
    if (cropBtn) {{
      const box = cropBtn.closest('.box');
      if (box) {{
        doCrop(box);
        return;
      }}
    }}

    // Box body click.
    const box = e.target.closest('.box');
    if (!box) return;

    const copyText = box.dataset.copy;
    if (copyText) {{
      // Has text — copy it.
      copyTextToClipboard(copyText).then(ok => {{
        if (!ok) {{
          showToast('✗ Copy failed');
          return;
        }}
        const flat = copyText.replace(/\\n/g, ' ⏎ ');
        const preview = flat.length > 70 ? flat.slice(0, 67) + '…' : flat;
        showToast('✓ Copied: ' + preview);
        flashBox(box, 'copied');
      }});
    }} else {{
      // No text — crop the region (default action for content_bounds,
      // faces, text_placement, panels, and non-text layout regions).
      doCrop(box);
    }}
  }});
}})();
</script>
</body>
</html>
"""
    out_path.write_text(html, encoding="utf-8")


# ------------------------------------------------------------------ PNG helpers

def _draw_hatch_rect(draw, x1, y1, x2, y2, color_rgba, spacing=12, width=2):
    w, h = x2 - x1, y2 - y1
    if w <= 0 or h <= 0:
        return
    for x_start in range(x1 - h, x2, spacing):
        py1 = y1 + max(0, x1 - x_start)
        py2 = y2 - max(0, x_start + h - x2)
        if py1 >= py2:
            continue
        px1 = max(x1, x_start + (py1 - y1))
        px2 = min(x2, x_start + (py2 - y1))
        if px1 < px2:
            draw.line([(px1, py1), (px2, py2)],
                      fill=color_rgba, width=width)


def _draw_dashed_line(draw, p1, p2, color, width, dash, gap):
    x1, y1 = p1
    x2, y2 = p2
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy)
    if length <= 0:
        return
    ux, uy = dx / length, dy / length
    pos = 0.0
    while pos < length:
        end = min(pos + dash, length)
        sx, sy = x1 + ux * pos, y1 + uy * pos
        ex, ey = x1 + ux * end, y1 + uy * end
        draw.line([(sx, sy), (ex, ey)], fill=color, width=width)
        pos += dash + gap


def _draw_dashed_rect(draw, x1, y1, x2, y2, color, width=2, dash=8, gap=4):
    _draw_dashed_line(draw, (x1, y1), (x2, y1), color, width, dash, gap)
    _draw_dashed_line(draw, (x1, y2), (x2, y2), color, width, dash, gap)
    _draw_dashed_line(draw, (x1, y1), (x1, y2), color, width, dash, gap)
    _draw_dashed_line(draw, (x2, y1), (x2, y2), color, width, dash, gap)


# ------------------------------------------------------------------ PNG render

def _render_png(image_path: Path, layout: dict, out_path: Path) -> None:
    from PIL import Image, ImageDraw  # noqa: F401

    img = Image.open(image_path).convert("RGB")
    W, H = img.size
    draw = ImageDraw.Draw(img, "RGBA")
    font_size = max(11, int(min(W, H) / 55))
    font = _load_font(font_size)

    arrays = _discover_region_arrays(layout)

    for arr_name, items in arrays:
        ordered = _draw_order(items)
        for idx, item in enumerate(ordered):
            bbox = _clamp_bbox(item.get("bbox"))
            if bbox is None:
                continue
            x1, y1, x2, y2 = bbox
            px1, py1 = int(x1 / 1000 * W), int(y1 / 1000 * H)
            px2, py2 = int(x2 / 1000 * W), int(y2 / 1000 * H)

            type_str, _ = _pick_type_and_subtype(arr_name, item)
            is_avoid = _is_avoid(arr_name, item)
            color_hex = _color_for_type_hex(type_str)
            color_rgb = _hex_to_rgb(color_hex)

            if is_avoid:
                _draw_hatch_rect(draw, px1, py1, px2, py2,
                                 (*color_rgb, 130), spacing=12, width=2)
                _draw_dashed_rect(draw, px1, py1, px2, py2,
                                  color_rgb, width=2, dash=8, gap=4)
            else:
                suit = item.get("suitability")
                if isinstance(suit, (int, float)):
                    suit_v = max(0.0, min(1.0, float(suit)))
                    fill_alpha = int(20 + suit_v * 40)
                else:
                    fill_alpha = 40
                draw.rectangle([px1, py1, px2, py2],
                               fill=(*color_rgb, fill_alpha),
                               outline=color_rgb, width=3)

            label = _build_label(arr_name, item, idx)
            try:
                tb = draw.textbbox((0, 0), label, font=font)
                tw, th = tb[2] - tb[0], tb[3] - tb[1]
            except Exception:
                tw, th = len(label) * font_size // 2, font_size
            pad = 4
            ly = py1 - th - pad * 2
            if ly < 0:
                ly = py1
            draw.rectangle(
                [px1, ly, px1 + tw + pad * 2, ly + th + pad * 2],
                fill=(*color_rgb, 240),
            )
            draw.text((px1 + pad, ly + pad), label,
                      fill=(255, 255, 255), font=font)

    img.save(out_path)


# ------------------------------------------------------------------ main

def main():
    p = argparse.ArgumentParser(
        prog="caption_viz.py",
        description=(
            "Render any caption JSON output as an annotated image. "
            "Every top-level array whose items have a bbox is rendered. "
            "Click a box to copy text or crop the region."
        ),
    )
    p.add_argument("image", help="Source image path.")
    p.add_argument("--layout", "--json", "-l", dest="layout_json", required=True,
                   help="Caption JSON file (from caption_run.py). "
                        "Any prompt schema works — flag name is legacy.")
    p.add_argument("--out", "-o", default=None,
                   help="HTML output path "
                        "(default: <image_stem>_<schema>_viz.html next to image).")
    p.add_argument("--png", action="store_true",
                   help="Also write a flat PNG via Pillow (needs Pillow installed).")
    p.add_argument("--open", action="store_true",
                   help="Open the HTML in the default browser.")
    args = p.parse_args()

    image_path = Path(args.image).expanduser().resolve()
    layout_path = Path(args.layout_json).expanduser().resolve()

    if not image_path.is_file():
        eprint(f"error: image not found: {image_path}")
        return 1
    if not layout_path.is_file():
        eprint(f"error: layout json not found: {layout_path}")
        return 1

    try:
        layout = json.loads(layout_path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as e:
        eprint(f"error: cannot parse layout JSON: {e}")
        return 1

    if not isinstance(layout, dict):
        eprint(f"error: layout JSON must be an object, got "
               f"{type(layout).__name__}")
        return 1

    arrays = _discover_region_arrays(layout)
    if not arrays:
        eprint(f"error: no arrays of {{bbox, ...}} items found in {layout_path}")
        eprint("  hint: this file doesn't look like a caption JSON output; "
               "expected at least one top-level array of objects with a "
               "'bbox' field")
        return 1

    schema = layout.get("schema_type")
    name_hint = (
        schema if isinstance(schema, str) and schema.strip()
        else arrays[0][0]
    )

    html_path = (
        Path(args.out).expanduser().resolve()
        if args.out
        else image_path.with_name(f"{image_path.stem}_{name_hint}_viz.html")
    )

    _render_html(image_path, layout, html_path)
    print(html_path)

    if args.png:
        png_path = html_path.with_suffix(".png")
        try:
            _render_png(image_path, layout, png_path)
            print(png_path)
        except ImportError:
            eprint("error: --png requires Pillow (pip install pillow)")
            return 1

    if args.open:
        try:
            import webbrowser
            webbrowser.open(html_path.as_uri())
        except Exception as e:
            eprint(f"warning: could not open browser: {e}")

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        eprint("interrupted.")
        sys.exit(130)