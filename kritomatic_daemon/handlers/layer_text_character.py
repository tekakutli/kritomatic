"""
layer_text_character.py — character-range text formatting.

A character patch is identified by the presence of `character_ranges`
in the patch payload.  It is a list of `{start, end, style}` entries,
where `style` is a dict of character-applicable formatting fields.
The daemon rebuilds the text element wrapping each range's substring
in a `<tspan style="...">`.

Crucially, the rebuild preserves the original <text> opening tag's
unmanaged attributes and the original body's <tspan> positioning
metadata wherever the visible text has not changed.  Dropping those
positioning tspans is what made pushed files reopen with “no word
placement”.
"""

import html
import math
import re

from PyQt6.QtGui import QTransform

from ..utils.refresh import refresh


_TEXT_FRAGMENT_RE = re.compile(
    r'(<text\b[^>]*>)(.*?)(</text>)',
    re.DOTALL,
)

# Attributes Glyphforge manages on the outer <text> tag.  Anything
# else is preserved verbatim from the original SVG.
_MANAGED_TEXT_ATTRS = {
    "x", "y",
    "font-family", "font-size", "fill",
    "text-anchor", "dominant-baseline",
    "font-weight", "font-style",
    "stroke", "stroke-width", "paint-order",
    "style",
}


def _esc(text):
    return html.escape(str(text or ""), quote=False)


def _extra_text_attrs(svg):
    """Return every attribute on the original <text> opening tag that
    Glyphforge does not manage, as a raw ' name="value" ...' string.
    """
    m = re.search(r'<text\b([^>]*)>', svg)
    if not m:
        return ""
    out = []
    for name, value in re.findall(r'\b([a-zA-Z:_-]+)="([^"]*)"', m.group(1)):
        if name in _MANAGED_TEXT_ATTRS:
            continue
        out.append(f' {name}="{value}"')
    return "".join(out)


def _normalize_camel_to_snake(style_dict):
    if not isinstance(style_dict, dict):
        return {}
    map_ = {
        "fontFamily":    "font_family",
        "fontSize":      "font_size",
        "fontWeight":    "font_weight",
        "fontStyle":     "font_style",
        "letterSpacing": "letter_spacing",
        "strokeColor":   "stroke_color",
        "strokeWidth":   "stroke_width",
    }
    out = {}
    for k, v in style_dict.items():
        out[map_.get(k, k)] = v
    return out


def _build_character_style_snake(style_dict):
    parts = []

    def add(prop, key, suffix=""):
        val = style_dict.get(key)
        if val is None or val == "":
            return
        parts.append(f"{prop}: {val}{suffix};")

    add("font-family", "font_family")
    add("font-size", "font_size")
    add("fill", "color")
    add("font-weight", "font_weight")
    add("font-style", "font_style")
    add("letter-spacing", "letter_spacing", "px")
    add("stroke", "stroke_color")
    add("stroke-width", "stroke_width")

    return " ".join(parts)


def _wrap_text_with_tspans(text, ranges):
    """Return HTML-safe text with each range wrapped in a tspan."""
    if not ranges:
        return _esc(text)

    clean = []
    for r in ranges:
        try:
            start = max(0, int(r.get("start", 0)))
            end   = min(len(text), int(r.get("end", 0)))
        except (TypeError, ValueError):
            continue
        if end <= start:
            continue
        style = r.get("style") or ""
        clean.append({"start": start, "end": end, "style": style})
    if not clean:
        return _esc(text)

    clean.sort(key=lambda r: r["start"])

    out = []
    pos = 0
    for r in clean:
        start = r["start"]
        end   = r["end"]
        if start < pos:
            start = pos
        if start > pos:
            out.append(_esc(text[pos:start]))
        if r["style"]:
            out.append(
                f'<tspan style="{r["style"]}">'
                f'{_esc(text[start:end])}'
                f'</tspan>'
            )
        else:
            out.append(_esc(text[start:end]))
        pos = end
    if pos < len(text):
        out.append(_esc(text[pos:]))

    return "".join(out)


def _build_character_ranges_from_patch(patch):
    raw = patch.get("character_ranges") or []
    if not isinstance(raw, list):
        return []
    out = []
    for r in raw:
        if not isinstance(r, dict):
            continue
        style_snake = _normalize_camel_to_snake(r.get("style") or {})
        style_str = _build_character_style_snake(style_snake)
        out.append({
            "start": r.get("start", 0),
            "end":   r.get("end", 0),
            "style": style_str,
        })
    return out


def _preserved_body(svg, new_visible_text, replace_text):
    """Same contract as layer_text._preserved_body: keep the original
    body unless the visible text changed, and when it did change,
    re-fill existing <tspan>s rather than flattening them.
    """
    m = _TEXT_FRAGMENT_RE.search(svg)
    if not m:
        return html.escape(new_visible_text, quote=False)

    body = m.group(2)

    if not replace_text:
        return body

    if "<tspan" not in body:
        return html.escape(new_visible_text, quote=False)

    parts = []
    pos = 0
    for match in re.finditer(
        r'(<tspan\b[^>]*>)(.*?)(</tspan>)',
        body,
        re.DOTALL,
    ):
        open_tag, old_inner, close_tag = match.groups()
        literal = body[pos:match.start()]
        literal_plain = html.unescape(re.sub(r'<[^>]+>', '', literal))
        parts.append(html.escape(literal_plain, quote=False))
        pos = match.end()

        old_inner_plain = html.unescape(re.sub(r'<[^>]+>', '', old_inner))
        old_len = len(old_inner_plain)

        new_inner = new_visible_text[:old_len]
        new_visible_text = new_visible_text[old_len:]

        parts.append(open_tag)
        parts.append(html.escape(new_inner, quote=False))
        parts.append(close_tag)

    tail_plain = html.unescape(re.sub(r'<[^>]+>', '', body[pos:]))
    parts.append(html.escape(tail_plain, quote=False))

    if new_visible_text:
        parts.append(html.escape(new_visible_text, quote=False))

    return "".join(parts)


def handle_character_patch(doc, layer, old_shape, patch, current,
                           apply_transform_fn):
    svg = old_shape.toSvg()
    m = _TEXT_FRAGMENT_RE.search(svg)
    if not m:
        return {"success": False, "message": "text SVG fragment not found"}

    visible_text = current.get("text", "")

    def merged(key, default):
        if key in patch:
            return patch[key]
        return current.get(key, default)

    text         = merged("text", visible_text)
    font_family  = merged("font_family", "sans-serif")
    font_size    = merged("font_size", 12)
    color        = merged("color", "#000000")
    x            = merged("x", 0)
    y            = merged("y", 0)
    alignment    = merged("alignment", "left")
    font_weight  = merged("font_weight",  current.get("font_weight",  "normal"))
    font_style   = merged("font_style",   current.get("font_style",   "normal"))
    stroke_color = merged("stroke_color", current.get("stroke_color", ""))
    stroke_width = merged("stroke_width", current.get("stroke_width", 0))
    letter_spacing = merged("letter_spacing",
                            current.get("letter_spacing", 0))
    line_height  = merged("line_height",  current.get("line_height",  None))

    inline_size = current.get("inline_size", None)
    if "inline_size" in patch:
        try:
            inline_size = float(patch["inline_size"])
        except (TypeError, ValueError):
            inline_size = None
    if inline_size is not None:
        try:
            inline_size = float(inline_size)
        except (TypeError, ValueError):
            inline_size = None
    is_wrapped = inline_size is not None and inline_size > 0

    if isinstance(color, str) and not color.startswith("#"):
        color = "#" + color

    old_transform = None
    if hasattr(old_shape, "transformation"):
        try:
            old_transform = old_shape.transformation()
        except Exception:
            old_transform = None

    if "rotation_deg" in patch:
        rotation_deg = float(patch["rotation_deg"])
    elif old_transform is not None:
        rotation_deg = math.degrees(
            math.atan2(old_transform.m12(), old_transform.m11())
        )
    else:
        rotation_deg = 0

    ranges = _build_character_ranges_from_patch(patch)

    # If the visible text did not change and the patch is not
    # explicitly re-writing ranges, keep the original body verbatim —
    # this preserves Krita's positioning <tspan>s.
    text_changed = ("text" in patch) and (patch["text"] != visible_text)
    if not text_changed and not ranges:
        body = _preserved_body(svg, text, replace_text=False)
    else:
        # Character ranges are being applied.  We must rebuild the
        # body to inject the new tspans, but we still preserve any
        # positioning attributes on the original <text> tag via
        # extra_attrs.
        body = _wrap_text_with_tspans(text, ranges)

    text_align = ""
    if alignment == "center":
        text_align = ' text-anchor="middle" dominant-baseline="middle"'
    elif alignment == "left":
        text_align = ' text-anchor="start" dominant-baseline="middle"'
    elif alignment == "right":
        text_align = ' text-anchor="end" dominant-baseline="middle"'

    weight_attr = ""
    if font_weight and str(font_weight).lower() not in ("normal", "400"):
        weight_attr = f' font-weight="{font_weight}"'
    style_attr = ""
    if font_style and str(font_style).lower() != "normal":
        style_attr = f' font-style="{font_style}"'
    stroke_attr = ""
    if stroke_color and float(stroke_width or 0) > 0:
        stroke_attr = (
            f' stroke="{stroke_color}"'
            f' stroke-width="{stroke_width}"'
            f' paint-order="stroke fill"'
        )

    extra_style = []
    if line_height not in (None, ""):
        extra_style.append(f"line-height: {line_height};")
    if letter_spacing not in (None, "", 0, "0"):
        extra_style.append(f"letter-spacing: {letter_spacing}px;")
    extra_style_str = " ".join(extra_style)

    W = doc.width()
    H = doc.height()

    extra_attrs = _extra_text_attrs(svg)

    old_shape.remove()

    if is_wrapped:
        style_parts = [
            f"inline-size: {inline_size}",
            f"font-size: {font_size}",
            "white-space: pre-wrap",
        ]
        if extra_style_str:
            style_parts.append(extra_style_str)
        style_full = "; ".join(style_parts) + ";"
        svg = (
            f'<svg width="{W}" height="{H}" '
            f'xmlns="http://www.w3.org/2000/svg">'
            f'<text font-family="{font_family}" fill="{color}" '
            f'style="{style_full}"{text_align}'
            f'{weight_attr}{style_attr}{stroke_attr}'
            f'{extra_attrs}>'
            f'{body}'
            f'</text>'
            f'</svg>'
        )
    else:
        style_attr_full = (
            f' style="{extra_style_str}"' if extra_style_str else ''
        )
        svg = (
            f'<svg width="{W}" height="{H}" '
            f'xmlns="http://www.w3.org/2000/svg">'
            f'<text font-family="{font_family}" '
            f'font-size="{font_size}" fill="{color}" '
            f'x="{x}" y="{y}"{text_align}'
            f'{weight_attr}{style_attr}{stroke_attr}'
            f'{style_attr_full}{extra_attrs}>'
            f'{body}'
            f'</text>'
            f'</svg>'
        )

    layer.addShapesFromSvg(svg)

    marker = f">{text}<"
    new_shape = None
    # Iterate REVERSED — layer.shapes() returns bottom-to-top, so the
    # shape we just added is the LAST one.  Checking newest-first
    # avoids picking an older shape that shares the same text.
    for s in reversed(list(layer.shapes())):
        try:
            if marker in s.toSvg():
                new_shape = s
                break
        except Exception:
            continue
    if new_shape is None:
        shapes = list(layer.shapes())
        if shapes:
            new_shape = shapes[-1]

    if new_shape is not None:
        base_T = None
        if is_wrapped:
            if old_transform is not None:
                base_T = QTransform(
                    old_transform.m11(), old_transform.m12(),
                    old_transform.m13(),
                    old_transform.m21(), old_transform.m22(),
                    old_transform.m23(),
                    old_transform.m31(), old_transform.m32(),
                    old_transform.m33(),
                )
            else:
                base_T = QTransform()
                if rotation_deg:
                    base_T.rotate(rotation_deg)
                base_T.translate(x, y)
        else:
            if "rotation_deg" in patch:
                base_T = QTransform()
                base_T.translate(x, y)
                base_T.rotate(rotation_deg)
                base_T.translate(-x, -y)
            elif old_transform is not None:
                base_T = QTransform(
                    old_transform.m11(), old_transform.m12(),
                    old_transform.m13(),
                    old_transform.m21(), old_transform.m22(),
                    old_transform.m23(),
                    old_transform.m31(), old_transform.m32(),
                    old_transform.m33(),
                )
            else:
                base_T = QTransform()

        if base_T is not None and not base_T.isIdentity():
            if apply_transform_fn is not None:
                apply_transform_fn(new_shape, base_T)

    refresh(doc)

    return {
        "success": True,
        "message": "patched character ranges",
        "data": {
            "character_range_count": len(ranges),
        },
    }