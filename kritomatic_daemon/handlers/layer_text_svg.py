"""
layer_text_svg.py — SVG parsing + preservation helpers for text shapes.

STABLE.  Pure stdlib (re, html).  No Krita/PyQt6 imports — this module
can be imported anywhere, including by pytest without a Krita runtime.

Every function here is about reading a Krita-emitted `<text>` element
and either:
  · extracting its managed attributes into a plain dict
    (`_parse_text_svg`), or
  · preserving the parts Glyphforge does not manage so a rebuild does
    not lose them (`_extra_text_attrs`, `_preserved_body`).

The preservation helpers are what keep Krita-private attributes
(`krita:*`, `xml:space`, `direction`, `writing-mode`) and per-word
`<tspan>` positioning alive across a rebuild.  Dropping them was what
made pushed files reopen with "no word placement".

Imported by:
  · layer_text.py              — uses _parse_text_svg, _extra_text_attrs,
                                 _preserved_body
  · layer_text_character.py    — uses _TEXT_FRAGMENT_RE, _extra_text_attrs,
                                 _preserved_body
"""

import html
import re


# ---- body extraction ----
_TEXT_BODY_RE = re.compile(r'<text[^>]*>(.*?)</text>', re.DOTALL)
_TAG_RE       = re.compile(r'<[^>]+>')

# ---- attribute parsing ----
_ATTR_RE       = re.compile(r'\b([a-zA-Z-]+)="([^"]*)"')
_STYLE_RE      = re.compile(r'style="([^"]*)"')
_STYLE_PROP_RE = re.compile(r'([a-zA-Z-]+)\s*:\s*([^;]+)')

# ---- outer <text> fragment (whole element with children) ----
_TEXT_FRAGMENT_RE = re.compile(
    r'(<text\b[^>]*>)(.*?)(</text>)',
    re.DOTALL,
)

# Attributes Glyphforge manages on the outer <text> tag.  Anything
# else found on it is preserved verbatim from the original SVG.
_MANAGED_TEXT_ATTRS = {
    "x", "y",
    "font-family", "font-size", "fill",
    "text-anchor", "dominant-baseline",
    "font-weight", "font-style",
    "stroke", "stroke-width", "paint-order",
    "style",
}


def _parse_text_svg(svg):
    """Extract the managed attributes of an SVG `<text>` element.

    Returns a dict.  Keys are only present when the source had them —
    no defaults are filled in.  `alignment` is always set (falls back
    to "left").
    """
    out = {}

    m = _TEXT_BODY_RE.search(svg)
    if m:
        raw = m.group(1)
        raw = _TAG_RE.sub('', raw)
        raw = html.unescape(raw)
        out['text'] = raw

    # Attribute + style parsing must be restricted to the OUTER <text>
    # opening tag only.  A <tspan fill="..."> must not override the
    # paragraph's fill, and a <tspan style="..."> must not pollute the
    # paragraph's style properties.
    m_open = re.search(r'<text\b([^>]*)>', svg)
    open_attrs = m_open.group(1) if m_open else ""
    attrs = dict(_ATTR_RE.findall(open_attrs))

    style_props = {}
    sm = _STYLE_RE.search(open_attrs)
    if sm:
        style_props = {k.strip(): v.strip()
                       for k, v in _STYLE_PROP_RE.findall(sm.group(1))}

    for key in ('x', 'y'):
        raw = attrs.get(key)
        if raw is not None:
            try:
                out[key] = float(raw)
            except ValueError:
                pass

    if 'fill' in attrs:
        out['color'] = attrs['fill']

    ff = attrs.get('font-family') or style_props.get('font-family')
    if ff:
        out['font_family'] = ff.strip("'\"")

    fs = attrs.get('font-size') or style_props.get('font-size')
    if fs:
        try:
            out['font_size'] = float(fs)
        except ValueError:
            pass

    anchor = attrs.get('text-anchor', '')
    if anchor == 'middle':
        out['alignment'] = 'center'
    elif anchor == 'end':
        out['alignment'] = 'right'
    else:
        out['alignment'] = 'left'

    if 'inline-size' in style_props:
        try:
            out['inline_size'] = float(style_props['inline-size'])
        except (TypeError, ValueError):
            pass
    if 'white-space' in style_props:
        out['white_space'] = style_props['white-space']

    fw = attrs.get('font-weight') or style_props.get('font-weight')
    if fw:
        out['font_weight'] = fw

    fst = attrs.get('font-style') or style_props.get('font-style')
    if fst:
        out['font_style'] = fst

    if 'stroke' in attrs:
        out['stroke_color'] = attrs['stroke']

    sw = attrs.get('stroke-width') or style_props.get('stroke-width')
    if sw is not None:
        try:
            out['stroke_width'] = float(sw)
        except ValueError:
            pass

    lh = attrs.get('line-height') or style_props.get('line-height')
    if lh:
        out['line_height'] = lh

    ls = attrs.get('letter-spacing') or style_props.get('letter-spacing')
    if ls:
        out['letter_spacing'] = ls

    return out


def _extra_text_attrs(svg):
    """Return every attribute on the outer <text> opening tag that
    Glyphforge does not manage, as a raw ' name="value" ...' string.

    This is what keeps Krita-private attributes (krita:*, xml:space,
    direction, writing-mode, etc.) alive across a rebuild.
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


def _preserved_body(svg, new_visible_text, replace_text):
    """Return the inner body of the original <text> element, with the
    visible text optionally replaced.

    Two modes:

      replace_text=False  — keep the original body exactly as-is,
                            including every <tspan> and its
                            x/y/dx/dy attributes.  Used for
                            translation-only and paragraph-attribute
                            patches, where the text content does not
                            change.

      replace_text=True   — replace the visible text but keep every
                            child <tspan> element and its attributes.
                            The character data inside each tspan is
                            re-split from new_visible_text using the
                            same lengths as the old character data.
                            This preserves per-word positioning while
                            allowing the string itself to change.

    If no <tspan> children exist, the body is simply the escaped
    visible text.
    """
    m = _TEXT_FRAGMENT_RE.search(svg)
    if not m:
        return html.escape(new_visible_text, quote=False)

    body = m.group(2)

    if not replace_text:
        return body

    if "<tspan" not in body:
        return html.escape(new_visible_text, quote=False)

    # Rebuild the body by walking the original tspan structure and
    # filling each tspan's character data from new_visible_text.
    # Lengths are taken from the old visible characters of each tspan.
    parts = []
    pos = 0
    for match in re.finditer(
        r'(<tspan\b[^>]*>)(.*?)(</tspan>)',
        body,
        re.DOTALL,
    ):
        open_tag, old_inner, close_tag = match.groups()
        # Literal text before this tspan (spaces, punctuation).
        literal = body[pos:match.start()]
        literal_plain = html.unescape(_TAG_RE.sub('', literal))
        parts.append(html.escape(literal_plain, quote=False))
        pos = match.end()

        old_inner_plain = html.unescape(_TAG_RE.sub('', old_inner))
        old_len = len(old_inner_plain)

        new_inner = new_visible_text[:old_len]
        new_visible_text = new_visible_text[old_len:]

        parts.append(open_tag)
        parts.append(html.escape(new_inner, quote=False))
        parts.append(close_tag)

    # Any trailing literal text after the last tspan.
    tail_plain = html.unescape(_TAG_RE.sub('', body[pos:]))
    parts.append(html.escape(tail_plain, quote=False))

    # If the new text is longer than the sum of tspan lengths, append
    # the remainder as plain text rather than dropping it.
    if new_visible_text:
        parts.append(html.escape(new_visible_text, quote=False))

    return "".join(parts)