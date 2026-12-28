import html
import json
import math
import re
from krita import Krita
from PyQt6.QtGui import QTransform
from PyQt6.QtCore import QPointF
from ..decorators import command, AutoDispatchHandler
from ..utils.refresh import refresh
from .layer_text_character import handle_character_patch


# ==========================================================================
# SVG parsing helpers
# ==========================================================================

_TEXT_BODY_RE = re.compile(r'<text[^>]*>(.*?)</text>', re.DOTALL)
_TAG_RE       = re.compile(r'<[^>]+>')
_ATTR_RE      = re.compile(r'\b([a-zA-Z-]+)="([^"]*)"')
_STYLE_RE     = re.compile(r'style="([^"]*)"')
_STYLE_PROP_RE = re.compile(r'([a-zA-Z-]+)\s*:\s*([^;]+)')

_INLINE_SIZE_RE  = re.compile(r'inline-size:\s*([0-9.]+)')
_TEXT_ANCHOR_RE  = re.compile(r'text-anchor="([^"]*)"')

# Matches the outer <text ...> ... </text> fragment including all
# children, so we can preserve the original markup when rebuilding.
_TEXT_FRAGMENT_RE = re.compile(
    r'(<text\b[^>]*>)(.*?)(</text>)',
    re.DOTALL,
)

# Attributes that Glyphforge manages.  Anything else found on the
# original <text> opening tag is preserved verbatim.
_MANAGED_TEXT_ATTRS = {
    "x", "y",
    "font-family", "font-size", "fill",
    "text-anchor", "dominant-baseline",
    "font-weight", "font-style",
    "stroke", "stroke-width", "paint-order",
    "style",
}


def _parse_text_svg(svg):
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


def _apply_transform(shape, qtransform):
    if not hasattr(shape, 'setTransformation'):
        return
    shape.setTransformation(qtransform)

    # setShapeChanged(True) FIRST — it's the cache-invalidation call.
    # All three are called; no early return.  The old code returned
    # after `update()` succeeded, silently skipping `setShapeChanged`.
    for method_name, args in (
        ('setShapeChanged', (True,)),
        ('update', ()),
        ('updateAbsoluteGeometry', ()),
    ):
        if hasattr(shape, method_name):
            try:
                getattr(shape, method_name)(*args)
            except Exception:
                continue


def _is_text_shape(shape):
    try:
        return '<text' in shape.toSvg()
    except Exception:
        return False


def _find_text_shape(layer):
    try:
        for s in layer.shapes():
            if _is_text_shape(s):
                return s
    except Exception:
        pass
    return None


def _collect_vector_layers(doc):
    found = []

    def walk(node):
        if node.type() == 'vectorlayer':
            found.append(node)
        for child in node.childNodes():
            walk(child)

    walk(doc.rootNode())
    return found


# ==========================================================================
# Preserving the original <text> opening tag
# ==========================================================================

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


# ==========================================================================
# Inline-size handle utilities
# ==========================================================================

_ALPHA = {'start': 0.0,  'middle': -0.5, 'end': -1.0}
_BETA  = {'start': 1.0,  'middle':  0.5, 'end':  0.0}
_GAMMA = {'start': 0.5,  'middle':  0.0, 'end': -0.5}


def _get_inline_size(shape):
    try:
        svg = shape.toSvg()
    except Exception:
        return None
    m = _INLINE_SIZE_RE.search(svg)
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def _get_anchor_mode(shape):
    try:
        svg = shape.toSvg()
    except Exception:
        return 'start'
    m = _TEXT_ANCHOR_RE.search(svg)
    if not m:
        return 'start'
    v = m.group(1)
    if v in ('start', 'middle', 'end'):
        return v
    if v == 'left':   return 'start'
    if v == 'right':  return 'end'
    if v == 'center': return 'middle'
    return 'start'


def _get_transformation(shape):
    if hasattr(shape, 'transformation'):
        try:
            t = shape.transformation()
            if t is not None:
                return t
        except Exception:
            pass
    return QTransform()


def _linear_sq(T):
    return T.m11() * T.m11() + T.m12() * T.m12()


def _make_transform_like(T, new_m31, new_m32):
    return QTransform(
        T.m11(), T.m12(), T.m13(),
        T.m21(), T.m22(), T.m23(),
        new_m31, new_m32, T.m33(),
    )


def _get_inline_size_from_svg(svg):
    m = _INLINE_SIZE_RE.search(svg)
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def _rebuild_inline_shape(layer, old_shape, new_I, new_T):
    svg = old_shape.toSvg()
    svg_new = _INLINE_SIZE_RE.sub(
        'inline-size: %.6f' % new_I, svg, count=1,
    )

    doc = Krita.instance().activeDocument()
    if doc is None:
        raise RuntimeError("no active document")
    wrapper = (
        '<svg width="%d" height="%d" xmlns="http://www.w3.org/2000/svg">'
        '%s</svg>'
    ) % (doc.width(), doc.height(), svg_new)

    layer.addShapesFromSvg(wrapper)

    new_shape = None
    for s in layer.shapes():
        try:
            s_I = _get_inline_size_from_svg(s.toSvg())
        except Exception:
            continue
        if s_I is None:
            continue
        if abs(s_I - new_I) < 1e-6:
            new_shape = s
            break
    if new_shape is None:
        raise RuntimeError("new shape not found after rebuild")

    new_shape.setTransformation(new_T)
    for m in ('update', 'updateAbsoluteGeometry'):
        if hasattr(new_shape, m):
            try:
                getattr(new_shape, m)()
                break
            except Exception:
                continue

    try:
        doc.refreshProjection()
    except Exception:
        pass

    old_shape.remove()

    return new_shape


# ==========================================================================
# Pixel-measured word boxes
#
# UNITS — why we multiply by resolution/72
# ========================================
# Krita's `shape.boundingBox()` returns the shape's bounds in 72-DPI
# "user units", NOT document pixels.  At 300 DPI (Krita's default) that
# means every reported coordinate is 300/72 = 4.16× smaller than where
# the ink actually lands in the document.  Empirically:
#
#   doc.resolution() == 300, wrapped text, tnst2.kra:
#       boundingBox()       92.2 × 159.1  user units
#       × 4.16              383.5 × 661.8 pixels   ← actual ink
#       actual pixel ink    383   × 662
#
#   doc.resolution() == 300, non-wrapped, synthetic "HELLO WORLD" at
#   font-size=40, x=100, y=250, dominant-baseline=middle:
#       boundingBox()       65.1 × 7.1    user units
#       × 4.16              270.8 × 29.5  pixels
#       actual pixel ink    270   × 28
#
# So: `bbox × (doc.resolution() / 72)` gives document pixels.  At 72
# DPI the multiplier is 1.0, so 72-DPI docs are unaffected.
#
# The shape's `transform()` matrix is redundant for these shapes: its
# translation (m31, m32) *equals* the shape's user-unit position already
# reported by `boundingBox()`.  Applying transform.map() on bbox corners
# gave us the same numbers we started with (still user units), never
# pixels — that was the whole "4.16× too small" bug.  We ignore the
# transform for coordinate calculation and only keep it for the record
# (diagnostic export / future rotated-shape work).
#
# The word-box clustering is done in DOC PIXEL space directly — no
# transform inversion needed either.  The `transform` argument is still
# accepted by the helpers below so the caller signature stays stable,
# but it is not used in the body.
# ==========================================================================

def _source_words(text):
    out = []
    i = 0
    n = len(text)
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        start = i
        while i < n and not text[i].isspace():
            i += 1
        out.append(text[start:i])
    return out


def _doc_scale(doc):
    """Return doc.resolution() / 72.0 — the user-units → pixels factor."""
    if doc is None:
        return 1.0
    try:
        s = float(doc.resolution()) / 72.0
    except Exception:
        return 1.0
    if not math.isfinite(s) or s <= 0:
        return 1.0
    return s


def _shape_doc_bbox(shape, doc, transform=None, text=None, inline_size=None):
    """Return the shape's bounding box in DOCUMENT PIXELS: (x, y, w, h).

    `shape.boundingBox()` is in 72-DPI user units.  Multiply by
    `doc.resolution() / 72` to get document pixels.

    The `transform`, `text`, and `inline_size` parameters are unused —
    they are kept on the signature so callers stay unchanged and so a
    future fix for rotated shapes has a place to hook in.  See the
    UNITS note above for why the transform is not applied.
    """
    try:
        b = shape.boundingBox()
    except Exception:
        return None
    if b is None or b.width() <= 0 or b.height() <= 0:
        return None

    scale = _doc_scale(doc)
    x = b.x() * scale
    y = b.y() * scale
    w = b.width() * scale
    h = b.height() * scale

    if w <= 0 or h <= 0:
        return None
    return (x, y, w, h)


def _split_ink_into_lines(ink):
    """Split ink into visual lines (y-clustering).

    Handles the case where subpixel jitter pushes an inter-line gap
    just below the initial threshold by post-splitting any line that
    is > 1.8× the median line height.
    """
    if not ink:
        return []
    ink_by_y = sorted(ink, key=lambda p: p[1])
    ys = [p[1] for p in ink_by_y]

    if len(ys) < 2:
        threshold = 1.0
    else:
        gaps = [ys[i + 1] - ys[i] for i in range(len(ys) - 1)]
        largest = max(gaps)
        threshold = max(2.0, largest * 0.5)

    lines = []
    cur = [ink_by_y[0]]
    prev_y = ink_by_y[0][1]
    for p in ink_by_y[1:]:
        if p[1] - prev_y > threshold:
            lines.append(cur)
            cur = [p]
        else:
            cur.append(p)
        prev_y = p[1]
    lines.append(cur)

    lines = _post_split_tall_lines(lines)
    return lines


def _render_wrapped_shape_to_image(shape, doc):
    """Render a wrapped text shape (inline-size + pre-wrap) to a QImage
    via QTextDocument, at document-pixel resolution.

    QD's font metrics are ~3% wider than Krita's, so QD can wrap a line
    earlier than Krita even at matching `inline_size`.  Two shapes that
    wrap differently can produce the SAME visual line count and thus the
    SAME height — height alone cannot distinguish "QD wrapped at
    'lets goeetard | test how'" from "Krita wrapped at 'lets goeetard
    test | how'".  Width does distinguish: the widest line differs.

    Validates each candidate against BOTH `shape.boundingBox().height()`
    AND `.width()` (Krita's actual rendered extent), each within 5%.

    Fallbacks (if no candidate matches both):
      · height only, pick the candidate whose ink width is closest to
        Krita's bbox width,
      · logical-line-count match,
      · first candidate that rendered.

    Returns (QImage, doc_bx, doc_by, visual_lines) — visual_lines are
    the QD's per-visual-line text (from `block.text()` sliced with
    block-relative `textStart`/`textLength`) so word mapping stays
    aligned when QD wraps a logical `\\n` line.  Returns (None, 0, 0,
    None) if the shape is not wrapped or rendering fails.
    """
    try:
        svg = shape.toSvg()
    except Exception:
        return None, 0, 0, None

    m = re.search(r'<text[^>]*>(.*?)</text>', svg, re.DOTALL)
    if not m:
        return None, 0, 0, None
    text = html.unescape(re.sub(r'<[^>]+>', '', m.group(1)))

    m_is = re.search(r'inline-size[:\s=]+["\']?([0-9.]+)', svg)
    if not m_is:
        return None, 0, 0, None
    inline_size = float(m_is.group(1))
    if inline_size <= 0:
        return None, 0, 0, None

    m_fs = re.search(r'font-size[:\s=]+["\']?([0-9.]+)', svg)
    font_size = float(m_fs.group(1)) if m_fs else 12.0

    m_ff = re.search(r'font-family[:\s=]+["\']?([^"\';]+)', svg)
    font_family = m_ff.group(1).strip() if m_ff else "sans-serif"

    try:
        from PyQt6.QtGui import QTextDocument, QFont, QImage, QPainter, QTextOption
        from PyQt6.QtCore import QRectF
    except Exception:
        return None, 0, 0, None

    scale = _doc_scale(doc)
    expected_line_count = len([l for l in text.split('\n') if l.strip()])

    expected_h = None
    expected_w = None
    try:
        b = shape.boundingBox()
        if b.height() > 0:
            expected_h = b.height() * scale
        if b.width() > 0:
            expected_w = b.width() * scale
    except Exception:
        pass

    def render_at(width, no_wrap):
        qd = QTextDocument()
        f = QFont(font_family)
        f.setPixelSize(int(round(font_size)))
        qd.setDefaultFont(f)
        qd.setPlainText(text)
        qd.setDocumentMargin(0)
        if no_wrap:
            opt = QTextOption()
            opt.setWrapMode(QTextOption.WrapMode.NoWrap)
            qd.setDefaultTextOption(opt)
        qd.setTextWidth(width)

        qd_w = qd.size().width()
        qd_h = qd.size().height()
        pw = int(math.ceil(qd_w * scale))
        ph = int(math.ceil(qd_h * scale))
        if pw <= 0 or ph <= 0:
            return None, None

        try:
            img = QImage(pw, ph, QImage.Format.Format_ARGB32)
            img.fill(0)
            p = QPainter(img)
            p.scale(scale, scale)
            qd.drawContents(p, QRectF(0, 0, qd_w, qd_h))
            p.end()
        except Exception:
            return None, None

        # QD's visual-line texts — one per visual line.  `line.textStart`
        # and `line.textLength` are offsets into the *block*, not the
        # document, so we slice `block.text()`.
        visual_lines = None
        try:
            visual_lines = []
            block = qd.begin()
            while block.isValid():
                blk_text = block.text()
                blk_layout = block.layout()
                for i in range(blk_layout.lineCount()):
                    line = blk_layout.lineAt(i)
                    ts = line.textStart()
                    tl = line.textLength()
                    visual_lines.append(blk_text[ts:ts + tl])
                block = block.next()
        except Exception:
            visual_lines = None

        return img, visual_lines

    def ink_extent(img):
        if img is None:
            return (-1, -1)
        ink = _ink_from_qimage(img, 0, 0)
        if not ink:
            return (0, 0)
        xs = [p[0] for p in ink]
        ys = [p[1] for p in ink]
        return (max(xs) - min(xs), max(ys) - min(ys))

    def ink_line_count(img):
        if img is None:
            return -1
        ink = _ink_from_qimage(img, 0, 0)
        if not ink:
            return 0
        return len(_split_ink_into_lines(ink))

    candidates = [
        (inline_size,        False),
        (inline_size * 1.05, False),
        (inline_size * 1.15, False),
        (inline_size * 1.30, False),
        (inline_size,        True),
    ]

    chosen = None
    chosen_lines = None

    # Primary: match BOTH height AND width against Krita's bbox.
    if expected_h and expected_h > 0 and expected_w and expected_w > 0:
        tol_h = max(20.0, expected_h * 0.05)
        tol_w = max(20.0, expected_w * 0.05)
        for width, no_wrap in candidates:
            img, vlines = render_at(width, no_wrap)
            if img is None:
                continue
            iw, ih = ink_extent(img)
            if abs(ih - expected_h) <= tol_h and abs(iw - expected_w) <= tol_w:
                chosen = img
                chosen_lines = vlines
                break

    # Fallback: match height only, pick the closest-width candidate.
    if chosen is None and expected_h and expected_h > 0:
        tol_h = max(20.0, expected_h * 0.10)
        best_score = float('inf')
        for width, no_wrap in candidates:
            img, vlines = render_at(width, no_wrap)
            if img is None:
                continue
            iw, ih = ink_extent(img)
            if abs(ih - expected_h) > tol_h:
                continue
            score = abs(iw - expected_w) if expected_w else 0.0
            if score < best_score:
                best_score = score
                chosen = img
                chosen_lines = vlines

    # Fallback: match logical line count.
    if chosen is None:
        for width, no_wrap in candidates:
            img, vlines = render_at(width, no_wrap)
            if img is None:
                continue
            if ink_line_count(img) == expected_line_count:
                chosen = img
                chosen_lines = vlines
                break

    # Last resort: first candidate that rendered.
    if chosen is None:
        for width, no_wrap in candidates:
            img, vlines = render_at(width, no_wrap)
            if img is not None:
                chosen = img
                chosen_lines = vlines
                break

    if chosen is None:
        return None, 0, 0, None

    b = shape.boundingBox()
    return chosen, b.x() * scale, b.y() * scale, chosen_lines


def _ink_from_qimage(img, origin_x, origin_y):
    """Extract ink pixel centers from a QImage, in doc-pixel space.

    The image's ink top-left is aligned to (origin_x, origin_y).  This
    compensates for any trailing whitespace QTextDocument leaves below
    the last line (verified: qd_h is ~11 doc units taller than Krita's
    bbox, but ink count matches to 0.2%).
    """
    ink = []
    try:
        bits = img.constBits()
        if hasattr(bits, "tobytes"):
            data = bits.tobytes()
        elif hasattr(bits, "setsize"):
            bits.setsize(img.sizeInBytes())
            data = bytes(bits)
        else:
            data = bytes(bits)
    except Exception:
        return ink

    w = img.width()
    h = img.height()
    if len(data) < w * h * 4:
        return ink

    for yy in range(h):
        base = yy * w * 4
        for xx in range(w):
            if data[base + xx * 4 + 3] > 0:
                ink.append((float(xx), float(yy)))

    if not ink:
        return ink

    img_min_x = min(p[0] for p in ink)
    img_min_y = min(p[1] for p in ink)
    dx = origin_x - img_min_x
    dy = origin_y - img_min_y
    return [(x + dx, y + dy) for x, y in ink]


def _post_split_tall_lines(lines):
    """Split any ink line taller than 1.8× the median line height.

    Catches the case where a subpixel-jittered gap made two visual
    lines merge into one cluster.  Splits at the largest internal
    y-gap, recursively if a sub-line is still too tall.
    """
    if len(lines) < 2:
        return lines

    heights = []
    for ln in lines:
        if ln:
            heights.append(max(p[1] for p in ln) - min(p[1] for p in ln))

    if not heights:
        return lines

    heights_sorted = sorted(heights)
    median_h = heights_sorted[len(heights_sorted) // 2]

    if median_h <= 0:
        return lines

    threshold = median_h * 1.8

    result = []
    stack = list(lines)
    while stack:
        cur = stack.pop(0)
        if not cur:
            continue
        h = max(p[1] for p in cur) - min(p[1] for p in cur)
        if h > threshold:
            sub = _split_tall_line(cur)
            if len(sub) == 1 and sub[0] is cur:
                # Couldn't split further
                result.append(cur)
            else:
                stack = sub + stack
        else:
            result.append(cur)
    return result


def _split_tall_line(line):
    """Split an overly-tall ink line at its largest internal y-gap.

    Returns [line] unchanged if no meaningful gap is found (min gap
    3 px — smaller than that is noise from anti-aliasing).
    """
    if len(line) < 2:
        return [line]

    line_by_y = sorted(line, key=lambda p: p[1])
    ys = [p[1] for p in line_by_y]

    best_gap = 0.0
    best_idx = -1
    for i in range(len(ys) - 1):
        g = ys[i + 1] - ys[i]
        if g > best_gap:
            best_gap = g
            best_idx = i

    if best_idx < 0 or best_gap < 3.0:
        return [line]

    split_y = (ys[best_idx] + ys[best_idx + 1]) / 2

    top = [p for p in line if p[1] < split_y]
    bottom = [p for p in line if p[1] >= split_y]

    if not top or not bottom:
        return [line]

    return [top, bottom]


def _cluster_line_by_x(line_pixels):
    xs = sorted(p[0] for p in line_pixels)
    x_span = xs[-1] - xs[0]
    threshold = max(4.0, x_span / 40.0)
    runs = []
    cur_start = xs[0]
    prev = xs[0]
    for x in xs[1:]:
        if x - prev > threshold:
            runs.append((cur_start, prev))
            cur_start = x
        prev = x
    runs.append((cur_start, prev))
    return runs


def _prune_external_runs(runs, font_size_at_doc_scale, target_words):
    """Discard rightmost ink runs separated by a gap much larger than
    word spacing — likely ink from another shape on the same layer
    falling inside this shape's read region.

    Threshold: 0.45 * font_size_at_doc_scale (doc pixels).  For 12pt
    text at 300 DPI this is ~22.5 px, above the observed internal word
    gap (<=20 px) and below the observed external-ink gap (>=25 px).

    Guard: only prune if we still have enough runs for `target_words`.
    This prevents dropping a legitimate word when a rare wide word-space
    happens to exceed the threshold.
    """
    if len(runs) < 2:
        return runs

    threshold = font_size_at_doc_scale * 0.45
    gaps = [runs[i + 1][0] - runs[i][1] for i in range(len(runs) - 1)]
    max_gap = max(gaps)

    if max_gap >= threshold:
        idx = gaps.index(max_gap)
        pruned = runs[:idx + 1]
        if len(pruned) >= target_words:
            return pruned
    return runs


def _fit_runs_per_line(runs, line_pixels, target):
    """Merge or split x-runs of ONE ink line to reach `target` count.

    Merge: greedy smallest-gap adjacent pair, repeat, until count == target
           (or count == 1 if target==0/unreachable).
    Split: greedy largest internal ink-gap within a run, repeat, until
           count == target (or no run can be split further).

    Same-line only — cross-line merging cannot happen because runs never
    carry a line index here; the caller processes one line at a time.
    """
    runs = list(runs)

    # --- merge down ---
    while len(runs) > target and len(runs) > 1:
        best_i = 0
        best_gap = runs[1][0] - runs[0][1]
        for i in range(1, len(runs) - 1):
            gap = runs[i + 1][0] - runs[i][1]
            if gap < best_gap:
                best_gap = gap
                best_i = i
        runs[best_i] = (runs[best_i][0], runs[best_i + 1][1])
        del runs[best_i + 1]

    # --- split up ---
    while len(runs) < target:
        best_i = -1
        best_gap = 0.0
        best_mid = None
        for i, (x0, x1) in enumerate(runs):
            band = [p for p in line_pixels if x0 - 0.5 <= p[0] <= x1 + 0.5]
            if len(band) < 2:
                continue
            xs = sorted(p[0] for p in band)
            for j in range(1, len(xs)):
                g = xs[j] - xs[j - 1]
                if g > best_gap:
                    best_gap = g
                    best_i = i
                    best_mid = (xs[j - 1] + xs[j]) / 2
        if best_i < 0:
            break
        x0, x1 = runs[best_i]
        runs[best_i:best_i + 1] = [
            (x0, best_mid - 0.5),
            (best_mid + 0.5, x1),
        ]

    return runs


def _words_from_pixels_common(layer, shape, transform, text,
                              doc=None, font_size=None):
    """Per-line word-box extraction.

    For wrapped text (inline-size + pre-wrap): renders the shape's own
    text to a QImage via QTextDocument at pixelSize — completely
    isolated ink, no cross-shape contamination, no heuristic needed.
    Ink count matches Krita's render to ~0.2% on test data.

    For pre-positioned text (and as fallback if Qt rendering fails):
    reads from `layer.projectionPixelData` with the line-split + prune
    pipeline (heuristic — external ink from other shapes on the same
    layer is pruned by gap size).
    """
    if doc is None:
        doc = Krita.instance().activeDocument()
    doc_w = doc.width()  if doc is not None else 0
    doc_h = doc.height() if doc is not None else 0

    if font_size is None:
        try:
            svg = shape.toSvg()
            m = re.search(r'font-size[:\s=]+["\']?([0-9.]+)', svg)
            font_size = float(m.group(1)) if m else 12.0
        except Exception:
            font_size = 12.0

    # --- Wrapped text: isolated QTextDocument render (exact) ---
    img, img_bx, img_by, qd_visual_lines = _render_wrapped_shape_to_image(shape, doc)
    text_line_words = None
    if img is not None:
        ink = _ink_from_qimage(img, img_bx, img_by)
        # Prefer QD's visual line texts — they carry the wrap points
        # that `text.split('\n')` doesn't know about.  When QD wrapped
        # a logical line (e.g. "lets gotard test how" → 2 visual lines),
        # ink_lines has more entries than `split('\n')` and the old
        # mapping squeezed words across wrong lines.
        if qd_visual_lines:
            text_line_words = [line.split() for line in qd_visual_lines]
    else:
        # --- Fallback: read layer pixels with line-split + prune ---
        doc_bbox = _shape_doc_bbox(shape, doc, transform)
        if doc_bbox is None:
            return []
        bbox_x, bbox_y, bbox_w, bbox_h = doc_bbox

        PAD = 2
        read_x  = max(0,     int(math.floor(bbox_x)) - PAD)
        read_y  = max(0,     int(math.floor(bbox_y)) - PAD)
        read_x2 = min(doc_w, int(math.ceil(bbox_x + bbox_w)) + PAD)
        read_y2 = min(doc_h, int(math.ceil(bbox_y + bbox_h)) + PAD)
        bw = read_x2 - read_x
        bh = read_y2 - read_y
        if bw <= 0 or bh <= 0:
            return []

        try:
            raw = layer.projectionPixelData(read_x, read_y, bw, bh)
        except Exception:
            return []
        if not raw:
            return []
        pixels = bytes(raw)
        if len(pixels) < bw * bh * 4:
            return []

        ink = []
        for yy in range(bh):
            base = yy * bw
            for xx in range(bw):
                if pixels[(base + xx) * 4 + 3] > 0:
                    ink.append((read_x + xx + 0.5, read_y + yy + 0.5))

    if not ink:
        return []

    ink_lines = _split_ink_into_lines(ink)

    if text_line_words is None:
        text_line_words = [line.split() for line in text.split('\n')]
    n_visible = min(len(ink_lines), len(text_line_words))

    font_size_at_doc_scale = font_size * _doc_scale(doc)

    result = []
    for li in range(n_visible):
        line_pixels = ink_lines[li]
        words_here  = text_line_words[li]
        target = len(words_here)
        if target == 0:
            continue

        runs = _cluster_line_by_x(line_pixels)
        runs = _prune_external_runs(runs, font_size_at_doc_scale, target)
        runs = _fit_runs_per_line(runs, line_pixels, target)

        for k, (x0, x1) in enumerate(runs):
            band = [p for p in line_pixels if x0 - 0.5 <= p[0] <= x1 + 0.5]
            if not band:
                continue
            lxs = [p[0] for p in band]
            lys = [p[1] for p in band]
            wx = min(lxs); wy = min(lys)
            ww = max(lxs) - wx; wh = max(lys) - wy
            corners = [
                [wx,      wy],
                [wx + ww, wy],
                [wx + ww, wy + wh],
                [wx,      wy + wh],
            ]
            label = words_here[k] if k < len(words_here) else ""
            result.append({'word': label, 'corners': corners})

    return result


def _words_from_pixels(layer, shape, transform, text,
                       doc=None, font_size=None):
    return _words_from_pixels_common(layer, shape, transform, text,
                                     doc=doc, font_size=font_size)


def _words_from_pixels_wrapped(layer, shape, transform, text,
                                inline_size=None, doc=None, font_size=None):
    return _words_from_pixels_common(layer, shape, transform, text,
                                     doc=doc, font_size=font_size)


def _bounds_from_words(word_boxes):
    xs = []
    ys = []
    for wb in word_boxes:
        for c in wb['corners']:
            xs.append(c[0])
            ys.append(c[1])
    if not xs:
        return {'x': 0, 'y': 0, 'w': 0, 'h': 0}
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    return {'x': x0, 'y': y0, 'w': x1 - x0, 'h': y1 - y0}


def _fallback_word_box(shape, transform, text, doc=None):
    """Fallback when ink clustering finds nothing.  Uses the same
    bbox × (resolution/72) doc-pixel rect the read region is built from."""
    doc_bbox = _shape_doc_bbox(shape, doc, transform)
    if doc_bbox is None:
        return []
    x, y, w, h = doc_bbox
    return [{
        'word': text,
        'corners': [
            [x,     y],
            [x + w, y],
            [x + w, y + h],
            [x,     y + h],
        ],
    }]


class LayerTextHandler(AutoDispatchHandler):

    # ------------------------------------------------------------------
    # add_vector_text
    # ------------------------------------------------------------------

    @command(
        category='layer',
        help_text='Add vector text to a vector layer',
        args={
            '--layer_name': {'type': 'str', 'required': True, 'help': 'Name of the target vector layer'},
            '--text': {'type': 'str', 'required': True, 'help': 'Text content'},
            '--font_family': {'type': 'str', 'default': 'sans-serif', 'help': 'Font family (e.g., Arial, sans-serif)'},
            '--font_size': {'type': 'int', 'default': 12, 'help': 'Font size in points'},
            '--x': {'type': 'float', 'default': 0, 'help': 'X position in pixels'},
            '--y': {'type': 'float', 'default': 0, 'help': 'Y position in pixels'},
            '--color': {'type': 'str', 'default': '#000000', 'help': 'Hex color (e.g., #ff0000)'},
            '--alignment': {'type': 'str', 'default': 'left', 'choices': ['left', 'center', 'right'], 'help': 'Text alignment'},
            '--rotation': {'type': 'float', 'default': 0,
                           'help': 'Rotation in degrees around (x, y); positive is '
                                   'clockwise.  Ignored when --transform is given.'},
            '--transform': {'type': 'str', 'required': False,
                            'help': 'Optional 6-element list [m11, m12, m21, m22, dx, dy] '
                                    'defining a full affine QTransform (Qt row-vector '
                                    'convention) to apply to the newly-created shape.  '
                                    'Replaces --rotation when given.'},
            '--inline_size': {'type': 'float', 'required': False,
                              'help': 'Optional wrap width.  When set, the text is '
                                      'created in Krita\'s SVG 2 "inline wrapped" '
                                      'mode and wraps automatically within this width.  '
                                      'Omit for the classic pre-positioned (SVG 1.1) '
                                      'text mode.'},
        }
    )
    def add_vector_text(self, params):
        try:
            app = Krita.instance()
            doc = app.activeDocument()
            if not doc:
                return {'success': False, 'message': 'No active document'}

            layer_name = params.get('layer_name', '')
            text = params.get('text', '')
            font_family = params.get('font_family', 'sans-serif')
            font_size = params.get('font_size', 12)
            x = params.get('x', 0)
            y = params.get('y', 0)
            color = params.get('color', '#000000')
            alignment = params.get('alignment', 'left')
            rotation = params.get('rotation', 0)
            transform_raw = params.get('transform', None)
            inline_size = params.get('inline_size', None)

            target_layer = doc.nodeByName(layer_name)
            if not target_layer:
                return {'success': False, 'message': f'Layer "{layer_name}" not found'}
            if target_layer.type() != 'vectorlayer':
                return {'success': False, 'message': f'Layer "{layer_name}" is not a vector layer'}

            canvas_width = doc.width()
            canvas_height = doc.height()

            if alignment == "center" and x == 0 and y == 0:
                x = canvas_width / 2
                y = canvas_height / 2

            text_align = ""
            if alignment == "center":
                text_align = ' text-anchor="middle" dominant-baseline="middle"'
            elif alignment == "left":
                text_align = ' text-anchor="start" dominant-baseline="middle"'
            elif alignment == "right":
                text_align = ' text-anchor="end" dominant-baseline="middle"'

            if not color.startswith('#'):
                color = '#' + color

            is_wrapped = False
            if inline_size is not None:
                try:
                    inline_size = float(inline_size)
                except (TypeError, ValueError):
                    inline_size = None
            if inline_size is not None and inline_size > 0:
                is_wrapped = True

            if is_wrapped:
                style = (
                    f'inline-size: {inline_size};'
                    f'font-size: {font_size};'
                    f'white-space: pre-wrap;'
                )
                svg = (
                    f'<svg width="{canvas_width}" height="{canvas_height}" '
                    f'xmlns="http://www.w3.org/2000/svg">'
                    f'<text font-family="{font_family}" fill="{color}" '
                    f'style="{style}"{text_align}>{text}</text>'
                    f'</svg>'
                )
            else:
                svg = (
                    f'<svg width="{canvas_width}" height="{canvas_height}" '
                    f'xmlns="http://www.w3.org/2000/svg">'
                    f'<text font-family="{font_family}" '
                    f'font-size="{font_size}" fill="{color}" '
                    f'x="{x}" y="{y}"{text_align}>{text}</text>'
                    f'</svg>'
                )

            target_layer.addShapesFromSvg(svg)
            shapes_after = list(target_layer.shapes())

            marker = f'>{text}<'
            new_shape = None
            for s in shapes_after:
                try:
                    if marker in s.toSvg():
                        new_shape = s
                        break
                except Exception:
                    continue
            if new_shape is None and shapes_after:
                new_shape = shapes_after[-1]

            if new_shape is not None:
                if is_wrapped:
                    if transform_raw:
                        try:
                            if isinstance(transform_raw, str):
                                vals = json.loads(transform_raw)
                            else:
                                vals = transform_raw
                            vals = [float(v) for v in vals]
                            if len(vals) == 6:
                                m11, m12, m21, m22, dx, dy = vals
                                dx2 = m11 * x + m21 * y + dx
                                dy2 = m12 * x + m22 * y + dy
                                t = QTransform(m11, m12, m21, m22, dx2, dy2)
                                _apply_transform(new_shape, t)
                        except Exception:
                            pass
                    else:
                        t = QTransform()
                        if rotation:
                            t.rotate(rotation)
                        t.translate(x, y)
                        _apply_transform(new_shape, t)
                else:
                    applied_transform = False
                    if transform_raw:
                        try:
                            if isinstance(transform_raw, str):
                                vals = json.loads(transform_raw)
                            else:
                                vals = transform_raw
                            vals = [float(v) for v in vals]
                            if len(vals) == 6:
                                m11, m12, m21, m22, dx, dy = vals
                                t = QTransform(m11, m12, m21, m22, dx, dy)
                                _apply_transform(new_shape, t)
                                applied_transform = True
                        except Exception:
                            pass

                    if not applied_transform and rotation:
                        t = QTransform()
                        t.translate(x, y)
                        t.rotate(rotation)
                        t.translate(-x, -y)
                        _apply_transform(new_shape, t)

            refresh(doc)

            return {
                'success': True,
                'message': f'Added text to "{layer_name}"',
                'data': {
                    'text': text, 'font': font_family, 'size': font_size,
                    'position': (x, y), 'rotation': rotation,
                    'canvas': (canvas_width, canvas_height),
                    'inline_size': inline_size if is_wrapped else None,
                    'mode': 'inline-wrapped' if is_wrapped else 'pre-positioned',
                },
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    # ------------------------------------------------------------------
    # add_vector_polygon
    # ------------------------------------------------------------------

    @command(
        category='layer',
        help_text='Add a polygon to a vector layer',
        args={
            '--layer_name': {'type': 'str', 'required': True,
                             'help': 'Name of the target vector layer'},
            '--points': {'type': 'str', 'required': True,
                         'help': 'JSON list of [x, y] coordinate pairs, e.g. '
                                 '"[[10,20],[30,20],[30,40],[10,40]]"'},
            '--fill': {'type': 'str', 'default': '#ffffff',
                       'help': 'Fill color (hex), or "none"'},
            '--fill_opacity': {'type': 'float', 'default': 1.0,
                               'help': 'Fill opacity (0.0 - 1.0)'},
            '--stroke': {'type': 'str', 'default': 'none',
                         'help': 'Stroke color (hex), or "none"'},
            '--stroke_width': {'type': 'float', 'default': 2.0,
                               'help': 'Stroke width in pixels'},
            '--stroke_opacity': {'type': 'float', 'default': 1.0,
                                 'help': 'Stroke opacity (0.0 - 1.0)'},
        }
    )
    def add_vector_polygon(self, params):
        try:
            app = Krita.instance()
            doc = app.activeDocument()
            if not doc:
                return {'success': False, 'message': 'No active document'}

            layer_name    = params.get('layer_name', '')
            points_raw    = params.get('points', '')
            fill          = params.get('fill', '#ffffff')
            fill_opacity  = float(params.get('fill_opacity', 1.0))
            stroke        = params.get('stroke', 'none')
            stroke_width  = float(params.get('stroke_width', 2.0))
            stroke_opacity = float(params.get('stroke_opacity', 1.0))

            target_layer = doc.nodeByName(layer_name)
            if not target_layer:
                return {'success': False,
                        'message': f'Layer "{layer_name}" not found'}
            if target_layer.type() != 'vectorlayer':
                return {'success': False,
                        'message': f'Layer "{layer_name}" is not a vector layer'}

            if isinstance(points_raw, str):
                pts = json.loads(points_raw)
            else:
                pts = points_raw

            if not pts or len(pts) < 3:
                return {'success': False,
                        'message': 'At least 3 points required'}

            points_attr = ' '.join(
                f'{float(p[0])},{float(p[1])}' for p in pts
            )

            canvas_width  = doc.width()
            canvas_height = doc.height()

            svg = (
                f'<svg width="{canvas_width}" height="{canvas_height}" '
                f'xmlns="http://www.w3.org/2000/svg">'
                f'<polygon points="{points_attr}" '
                f'fill="{fill}" fill-opacity="{fill_opacity}" '
                f'stroke="{stroke}" stroke-width="{stroke_width}" '
                f'stroke-opacity="{stroke_opacity}"/>'
                f'</svg>'
            )

            target_layer.addShapesFromSvg(svg)
            refresh(doc)

            return {
                'success': True,
                'message': f'Added polygon ({len(pts)} points) to '
                           f'"{layer_name}"',
                'data': {'layer_name': layer_name, 'point_count': len(pts)},
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    # ------------------------------------------------------------------
    # update_vector_text
    # ------------------------------------------------------------------

    @command(
        category='layer',
        help_text='Update existing text on a vector layer',
        args={
            '--layer_name': {'type': 'str', 'required': True, 'help': 'Name of the target vector layer'},
            '--old_text': {'type': 'str', 'required': True, 'help': 'Current text to replace'},
            '--new_text': {'type': 'str', 'required': True, 'help': 'New text content'}
        }
    )
    def update_vector_text(self, params):
        try:
            app = Krita.instance()
            doc = app.activeDocument()
            if not doc:
                return {'success': False, 'message': 'No active document'}

            layer_name = params.get('layer_name', '')
            old_text = params.get('old_text', '')
            new_text = params.get('new_text', '')

            target_layer = doc.nodeByName(layer_name)
            if not target_layer:
                return {'success': False, 'message': f'Layer "{layer_name}" not found'}
            if target_layer.type() != 'vectorlayer':
                return {'success': False, 'message': f'Layer "{layer_name}" is not a vector layer'}

            width = doc.width()
            height = doc.height()

            shape_to_remove = None
            original_svg = None
            transform = None

            for shape in target_layer.shapes():
                svg = shape.toSvg()
                if old_text in svg:
                    shape_to_remove = shape
                    original_svg = svg
                    if hasattr(shape, 'transformation'):
                        transform = shape.transformation()
                    break

            if shape_to_remove is None:
                return {'success': False, 'message': f'Text "{old_text}" not found on layer "{layer_name}"'}

            new_svg = original_svg.replace(old_text, new_text)
            complete_svg = f'''<svg width="{width}" height="{height}" xmlns="http://www.w3.org/2000/svg">
      {new_svg}
    </svg>'''

            shape_to_remove.remove()
            target_layer.addShapesFromSvg(complete_svg)

            if transform:
                all_shapes = list(target_layer.shapes())
                if all_shapes:
                    new_shape = all_shapes[-1]
                    if hasattr(new_shape, 'setTransformation'):
                        new_shape.setTransformation(transform)

            refresh(doc)

            return {'success': True, 'message': f'Updated text from "{old_text}" to "{new_text}" on "{layer_name}"'}

        except Exception as e:
            return {'success': False, 'message': str(e)}

    # ------------------------------------------------------------------
    # list_shapes
    # ------------------------------------------------------------------

    @command(
        category='layer',
        help_text='List all shapes on a vector layer (for debugging)',
        args={
            '--layer_name': {'type': 'str', 'required': True, 'help': 'Name of the vector layer'}
        }
    )
    def list_shapes(self, params):
        try:
            doc = Krita.instance().activeDocument()
            if not doc:
                return {'success': False, 'message': 'No active document'}

            layer_name = params.get('layer_name', '')
            target_layer = doc.nodeByName(layer_name)
            if not target_layer:
                return {'success': False, 'message': f'Layer "{layer_name}" not found'}

            shapes = []
            for shape in target_layer.shapes():
                shapes.append({'type': str(type(shape)), 'svg_preview': shape.toSvg()[:200]})

            return {'success': True, 'message': f'Found {len(shapes)} shapes', 'data': {'shapes': shapes}}
        except Exception as e:
            return {'success': False, 'message': str(e)}

    # ------------------------------------------------------------------
    # replace_all_text
    # ------------------------------------------------------------------

    @command(
        category='layer',
        help_text='Replace text across all vector layers',
        args={
            '--old_text': {'type': 'str', 'required': True, 'help': 'Text to find'},
            '--new_text': {'type': 'str', 'required': True, 'help': 'Text to replace with'},
            '--scope': {'type': 'str', 'default': 'all', 'choices': ['all', 'active'], 'help': 'Scope of search (all layers or active layer only)'}
        }
    )
    def replace_all_text(self, params):
        try:
            app = Krita.instance()
            doc = app.activeDocument()
            if not doc:
                return {'success': False, 'message': 'No active document'}

            old_text = params.get('old_text', '')
            new_text = params.get('new_text', '')
            scope = params.get('scope', 'all')

            width = doc.width()
            height = doc.height()

            vector_layers = []

            def find_vector_layers(node):
                if node.type() == 'vectorlayer':
                    vector_layers.append(node)
                for child in node.childNodes():
                    find_vector_layers(child)

            if scope == 'all':
                find_vector_layers(doc.rootNode())
            else:
                active = doc.activeNode()
                if active and active.type() == 'vectorlayer':
                    vector_layers.append(active)
                else:
                    return {'success': False, 'message': 'Active layer is not a vector layer'}

            if not vector_layers:
                return {'success': False, 'message': 'No vector layers found'}

            total_replacements = 0
            layers_modified = 0

            for layer in vector_layers:
                replacements_in_layer = 0
                shapes_data = []

                for shape in layer.shapes():
                    svg = shape.toSvg()
                    if old_text in svg:
                        transform = None
                        if hasattr(shape, 'transformation'):
                            transform = shape.transformation()

                        new_svg = svg.replace(old_text, new_text)
                        shapes_data.append((new_svg, transform))
                        replacements_in_layer += 1

                if replacements_in_layer > 0:
                    for shape in list(layer.shapes()):
                        shape.remove()

                    for svg, transform in shapes_data:
                        complete_svg = f'''<svg width="{width}" height="{height}" xmlns="http://www.w3.org/2000/svg">
      {svg}
    </svg>'''
                        layer.addShapesFromSvg(complete_svg)

                        if transform:
                            all_shapes = list(layer.shapes())
                            if all_shapes:
                                new_shape = all_shapes[-1]
                                if hasattr(new_shape, 'setTransformation'):
                                    new_shape.setTransformation(transform)

                    total_replacements += replacements_in_layer
                    layers_modified += 1
                    print(f"  \u2713 Updated {replacements_in_layer} text(s) in layer '{layer.name()}'")

            refresh(doc)

            return {
                'success': True,
                'message': f'Replaced "{old_text}" with "{new_text}" across {layers_modified} layer(s), {total_replacements} replacement(s)',
                'data': {
                    'old_text': old_text,
                    'new_text': new_text,
                    'layers_modified': layers_modified,
                    'total_replacements': total_replacements
                }
            }

        except Exception as e:
            return {'success': False, 'message': str(e)}

    # ------------------------------------------------------------------
    # extract_all_text
    # ------------------------------------------------------------------

    @command(
        category='layer',
        help_text='Extract all text from vector text objects in the document',
        args={
            '--layer_name': {'type': 'str', 'required': False, 'help': 'Specific layer name (optional, returns all layers if not specified)'},
            '--output': {'type': 'str', 'required': False, 'help': 'Output file path (optional, prints to console if not specified)'}
        }
    )
    def extract_all_text(self, params):
        """Extract all text from vector text objects in the document"""
        try:
            app = Krita.instance()
            doc = app.activeDocument()
            if not doc:
                return {'success': False, 'message': 'No active document'}

            layer_name = params.get('layer_name', None)
            output_file = params.get('output', None)

            vector_layers = []

            def find_vector_layers(node):
                if node.type() == 'vectorlayer':
                    vector_layers.append(node)
                for child in node.childNodes():
                    find_vector_layers(child)

            if layer_name:
                target = doc.nodeByName(layer_name)
                if not target:
                    return {'success': False, 'message': f'Layer "{layer_name}" not found'}
                if target.type() == 'vectorlayer':
                    vector_layers = [target]
                else:
                    return {'success': False, 'message': f'Layer "{layer_name}" is not a vector layer'}
            else:
                find_vector_layers(doc.rootNode())

            if not vector_layers:
                return {'success': False, 'message': 'No vector layers found'}

            results = []
            total_text_objects = 0

            for layer in vector_layers:
                layer_texts = []
                for shape in layer.shapes():
                    svg = shape.toSvg()
                    text_matches = re.findall(r'>([^<]+)<', svg)
                    if text_matches:
                        for text in text_matches:
                            if text.strip():
                                layer_texts.append(text.strip())
                                total_text_objects += 1

                if layer_texts:
                    results.append({
                        'layer_name': layer.name(),
                        'texts': layer_texts,
                        'count': len(layer_texts)
                    })

            output_lines = []
            output_lines.append(f"Document: {doc.fileName() if doc.fileName() else 'Untitled'}")
            output_lines.append(f"Total text objects found: {total_text_objects}")
            output_lines.append("")

            for layer_result in results:
                output_lines.append(f"Layer: {layer_result['layer_name']}")
                output_lines.append(f"  Text objects ({layer_result['count']}):")
                for i, text in enumerate(layer_result['texts'], 1):
                    output_lines.append(f"    {i}. {text}")
                output_lines.append("")

            output_text = "\n".join(output_lines)

            if output_file:
                with open(output_file, 'w', encoding='utf-8') as f:
                    f.write(output_text)
                return {
                    'success': True,
                    'message': f'Extracted {total_text_objects} text objects to {output_file}',
                    'data': {
                        'total_text_objects': total_text_objects,
                        'layers': len(results),
                        'output_file': output_file
                    }
                }
            else:
                print(output_text)
                return {
                    'success': True,
                    'message': f'Found {total_text_objects} text objects',
                    'data': {
                        'total_text_objects': total_text_objects,
                        'layers': len(results),
                        'details': results
                    }
                }

        except Exception as e:
            return {'success': False, 'message': str(e)}

    # ------------------------------------------------------------------
    # list_text_layers
    # ------------------------------------------------------------------

    @command(
        category='layer',
        help_text='List the names of every vector layer that contains at '
                  'least one text shape',
        args={}
    )
    def list_text_layers(self, params):
        try:
            doc = Krita.instance().activeDocument()
            if not doc:
                return {'success': False, 'message': 'No active document'}

            names = []
            for layer in _collect_vector_layers(doc):
                if _find_text_shape(layer) is not None:
                    names.append(layer.name())

            return {
                'success': True,
                'message': f'{len(names)} text layer(s)',
                'data': {'layers': names},
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    # ------------------------------------------------------------------
    # get_layer_text_metadata
    # ------------------------------------------------------------------

    @command(
        category='layer',
        help_text='Return full records for every text shape in a layer.  '
                  'Each record carries the shape\'s content, font, size, '
                  'color, position, alignment, rotation, and transform.',
        args={
            '--layer_name': {'type': 'str', 'required': True,
                             'help': 'Name of the vector layer'},
        }
    )
    def get_layer_text_metadata(self, params):
        try:
            doc = Krita.instance().activeDocument()
            if not doc:
                return {'success': False, 'message': 'No active document'}

            layer_name = params.get('layer_name', '')
            layer = doc.nodeByName(layer_name)
            if not layer:
                return {'success': False,
                        'message': f'Layer "{layer_name}" not found'}
            if layer.type() != 'vectorlayer':
                return {'success': False,
                        'message': f'Layer "{layer_name}" is not a vector layer'}

            try:
                shapes = list(layer.shapes())
            except Exception:
                shapes = []

            records = []
            for i, shape in enumerate(shapes):
                if not _is_text_shape(shape):
                    continue
                try:
                    svg = shape.toSvg()
                except Exception:
                    continue

                rec = {'layer_name': layer_name, 'text_index': i}
                rec.update(_parse_text_svg(svg))

                if hasattr(shape, 'transformation'):
                    try:
                        t = shape.transformation()
                        if t is not None:
                            rec['rotation_deg'] = math.degrees(
                                math.atan2(t.m12(), t.m11())
                            )
                            rec['transform'] = [
                                t.m11(), t.m12(), t.m13(),
                                t.m21(), t.m22(), t.m23(),
                                t.m31(), t.m32(), t.m33(),
                            ]
                    except Exception:
                        pass

                records.append(rec)

            return {
                'success': True,
                'message': f'{len(records)} text shape(s) on "{layer_name}"',
                'data': records,
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    # ------------------------------------------------------------------
    # patch_layer_text
    # ------------------------------------------------------------------

    @command(
        category='layer',
        help_text='Patch some fields of one text shape in a layer.  Any '
                  'field omitted from the patch is preserved from the '
                  'shape\'s current state.  `translate_dx` and '
                  '`translate_dy` move the shape by that many document '
                  'pixels after all other field changes are applied.  '
                  'When `character_ranges` is present, the patch is '
                  'handled by layer_text_character.',
        args={
            '--layer_name': {'type': 'str', 'required': True,
                             'help': 'Name of the vector layer'},
            '--text_index': {'type': 'int', 'default': 0,
                             'help': 'Index of the target shape within the '
                                     'layer\'s shapes() list.'},
            '--patch': {'type': 'str', 'required': True,
                        'help': 'JSON object with the fields to change.  '
                                'Recognised keys: text, font_family, '
                                'font_size, color, x, y, alignment, '
                                'rotation_deg, inline_size, translate_dx, '
                                'translate_dy, line_height, letter_spacing, '
                                'font_weight, font_style, stroke_color, '
                                'stroke_width, character_ranges.'},
        }
    )
    def patch_layer_text(self, params):
        try:
            doc = Krita.instance().activeDocument()
            if not doc:
                return {'success': False, 'message': 'No active document'}

            layer_name = params.get('layer_name', '')
            text_index = int(params.get('text_index', 0))
            patch_raw = params.get('patch', '{}')
            if isinstance(patch_raw, str):
                patch = json.loads(patch_raw)
            else:
                patch = patch_raw
            if not isinstance(patch, dict):
                return {'success': False,
                        'message': 'patch must be a JSON object'}

            layer = doc.nodeByName(layer_name)
            if not layer:
                return {'success': False,
                        'message': f'Layer "{layer_name}" not found'}
            if layer.type() != 'vectorlayer':
                return {'success': False,
                        'message': f'Layer "{layer_name}" is not a vector layer'}

            try:
                shapes = list(layer.shapes())
            except Exception:
                shapes = []
            if text_index < 0 or text_index >= len(shapes):
                return {'success': False,
                        'message': f'text_index {text_index} out of range '
                                   f'(layer has {len(shapes)} shape(s))'}
            shape = shapes[text_index]

            if not _is_text_shape(shape):
                return {'success': False,
                        'message': f'shape at index {text_index} is not a '
                                   f'text shape'}

            try:
                svg_current = shape.toSvg()
            except Exception:
                svg_current = ''

            current = _parse_text_svg(svg_current)

            if "character_ranges" in patch:
                return handle_character_patch(
                    doc, layer, shape, patch, current, _apply_transform,
                )

            old_transform = None
            if hasattr(shape, 'transformation'):
                try:
                    old_transform = shape.transformation()
                except Exception:
                    old_transform = None

            # ------------------------------------------------------------------
            # Fast path: translation-only.  Do NOT rebuild the SVG.
            # Rebuilding drops <tspan> positioning metadata.
            # ------------------------------------------------------------------
            only_translate = (
                "translate_dx" in patch or "translate_dy" in patch
            ) and all(
                k in ("translate_dx", "translate_dy")
                for k in patch.keys()
            )
            if only_translate:
                try:
                    dx = float(patch.get('translate_dx', 0) or 0)
                except (TypeError, ValueError):
                    dx = 0.0
                try:
                    dy = float(patch.get('translate_dy', 0) or 0)
                except (TypeError, ValueError):
                    dy = 0.0
                if dx or dy:
                    base = old_transform or QTransform()
                    t2 = QTransform(
                        base.m11(), base.m12(), base.m13(),
                        base.m21(), base.m22(), base.m23(),
                        base.m31() + dx, base.m32() + dy, base.m33(),
                    )
                    _apply_transform(shape, t2)
                    refresh(doc)
                return {
                    'success': True,
                    'message': f'Translated "{layer_name}" text {text_index}',
                    'data': {
                        'layer_name': layer_name,
                        'text_index': text_index,
                        'applied': sorted(patch.keys()),
                        'mode': 'translation-only',
                    },
                }

            def merged(key, default):
                if key in patch:
                    return patch[key]
                return current.get(key, default)

            text        = merged('text', '')
            font_family = merged('font_family', 'sans-serif')
            font_size   = merged('font_size', 12)
            color       = merged('color', '#000000')
            x           = merged('x', 0)
            y           = merged('y', 0)
            alignment   = merged('alignment', 'left')

            inline_size = current.get('inline_size', None)
            if 'inline_size' in patch:
                try:
                    inline_size = float(patch['inline_size'])
                except (TypeError, ValueError):
                    inline_size = None
            if inline_size is not None:
                try:
                    inline_size = float(inline_size)
                except (TypeError, ValueError):
                    inline_size = None
            is_wrapped = inline_size is not None and inline_size > 0

            try:
                translate_dx = float(patch.get('translate_dx', 0))
            except (TypeError, ValueError):
                translate_dx = 0.0
            try:
                translate_dy = float(patch.get('translate_dy', 0))
            except (TypeError, ValueError):
                translate_dy = 0.0

            line_height    = merged('line_height',
                                    current.get('line_height'))
            font_weight    = merged('font_weight',
                                    current.get('font_weight', 'normal'))
            font_style     = merged('font_style',
                                    current.get('font_style', 'normal'))
            stroke_color   = merged('stroke_color',
                                    current.get('stroke_color', ''))
            stroke_width   = merged('stroke_width',
                                    current.get('stroke_width', 0))
            letter_spacing = merged('letter_spacing',
                                    current.get('letter_spacing', 0))

            weight_attr = (
                f' font-weight="{font_weight}"'
                if font_weight and str(font_weight).lower()
                not in ('normal', '400') else ''
            )
            style_attr = (
                f' font-style="{font_style}"'
                if font_style and str(font_style).lower() != 'normal'
                else ''
            )
            stroke_attr = ''
            try:
                if stroke_color and float(stroke_width or 0) > 0:
                    stroke_attr = (
                        f' stroke="{stroke_color}"'
                        f' stroke-width="{stroke_width}"'
                        f' paint-order="stroke fill"'
                    )
            except (TypeError, ValueError):
                stroke_attr = ''

            extra_style = []
            if line_height not in (None, ""):
                extra_style.append(f"line-height: {line_height};")
            if letter_spacing not in (None, "", 0, "0"):
                extra_style.append(f"letter-spacing: {letter_spacing}px;")
            extra_style_str = " ".join(extra_style)

            if isinstance(color, str) and not color.startswith('#'):
                color = '#' + color

            text_align = ''
            if alignment == 'center':
                text_align = ' text-anchor="middle" dominant-baseline="middle"'
            elif alignment == 'left':
                text_align = ' text-anchor="start" dominant-baseline="middle"'
            elif alignment == 'right':
                text_align = ' text-anchor="end" dominant-baseline="middle"'

            if 'rotation_deg' in patch:
                rotation_deg = float(patch['rotation_deg'])
            elif old_transform is not None:
                rotation_deg = math.degrees(
                    math.atan2(old_transform.m12(), old_transform.m11())
                )
            else:
                rotation_deg = 0

            W = doc.width()
            H = doc.height()

            # Preserve all attributes on the original <text> tag that
            # Glyphforge does not manage, and preserve the original
            # body (including <tspan> positioning) unless the visible
            # text itself changed.
            extra_attrs = _extra_text_attrs(svg_current)
            text_changed = ('text' in patch) and (patch['text'] != current.get('text', ''))
            body = _preserved_body(svg_current, text, replace_text=text_changed)

            shape.remove()

            if is_wrapped:
                style = (
                    f'inline-size: {inline_size};'
                    f'font-size: {font_size};'
                    f'white-space: pre-wrap;'
                    + (" " + extra_style_str if extra_style_str else '')
                )
                svg = (
                    f'<svg width="{W}" height="{H}" '
                    f'xmlns="http://www.w3.org/2000/svg">'
                    f'<text font-family="{font_family}" fill="{color}" '
                    f'style="{style}"{text_align}'
                    f'{weight_attr}{style_attr}{stroke_attr}'
                    f'{extra_attrs}>'
                    f'{body}</text>'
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
                    f'{body}</text>'
                    f'</svg>'
                )
            layer.addShapesFromSvg(svg)

            marker = f'>{text}<'
            new_shape = None
            for s in layer.shapes():
                try:
                    if marker in s.toSvg():
                        new_shape = s
                        break
                except Exception:
                    continue
            if new_shape is None:
                all_shapes = list(layer.shapes())
                if all_shapes:
                    new_shape = all_shapes[-1]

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
                    if 'rotation_deg' in patch:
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

                if translate_dx != 0.0 or translate_dy != 0.0:
                    if base_T is None:
                        base_T = QTransform()
                    base_T = QTransform(
                        base_T.m11(), base_T.m12(), base_T.m13(),
                        base_T.m21(), base_T.m22(), base_T.m23(),
                        base_T.m31() + translate_dx,
                        base_T.m32() + translate_dy,
                        base_T.m33(),
                    )

                if not base_T.isIdentity():
                    _apply_transform(new_shape, base_T)

            refresh(doc)

            return {
                'success': True,
                'message': f'Patched "{layer_name}" text {text_index}',
                'data': {
                    'layer_name': layer_name,
                    'text_index': text_index,
                    'applied': sorted(patch.keys()),
                    'mode': 'inline-wrapped' if is_wrapped else 'pre-positioned',
                },
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    # ------------------------------------------------------------------
    # move_text_handle
    # ------------------------------------------------------------------

    @command(
        category='layer',
        help_text='Move one inline-size handle of an inline-wrapped text '
                  'shape to a target position, holding either the other '
                  'handle or the wrapping area\'s centre fixed.',
        args={
            '--layer_name': {'type': 'str', 'required': True,
                             'help': 'Name of the vector layer'},
            '--text_index': {'type': 'int', 'default': 0,
                             'help': 'Index of the target shape within the '
                                     'layer\'s shapes() list.'},
            '--side': {'type': 'str', 'required': True,
                       'choices': ['left', 'right'],
                       'help': 'Which handle to move.'},
            '--target_x': {'type': 'float', 'required': True,
                           'help': 'Target x position in the layer\'s '
                                   'coordinate system.'},
            '--target_y': {'type': 'float', 'required': True,
                           'help': 'Target y position in the layer\'s '
                                   'coordinate system.'},
            '--pivot': {'type': 'str', 'default': 'other',
                        'choices': ['other', 'center'],
                        'help': 'What stays fixed during the move: the '
                                'other handle, or the wrapping area\'s '
                                'centre.'},
        }
    )
    def move_text_handle(self, params):
        try:
            doc = Krita.instance().activeDocument()
            if not doc:
                return {'success': False, 'message': 'No active document'}

            layer_name = params.get('layer_name', '')
            text_index = int(params.get('text_index', 0))
            side = params.get('side', '')
            pivot = params.get('pivot', 'other')
            try:
                target_x = float(params.get('target_x', 0))
                target_y = float(params.get('target_y', 0))
            except (TypeError, ValueError):
                return {'success': False,
                        'message': 'target_x and target_y must be numbers'}

            if side not in ('left', 'right'):
                return {'success': False,
                        'message': f'side must be "left" or "right", got "{side}"'}
            if pivot not in ('other', 'center'):
                return {'success': False,
                        'message': f'pivot must be "other" or "center", got "{pivot}"'}

            layer = doc.nodeByName(layer_name)
            if not layer:
                return {'success': False,
                        'message': f'Layer "{layer_name}" not found'}
            if layer.type() != 'vectorlayer':
                return {'success': False,
                        'message': f'Layer "{layer_name}" is not a vector layer'}

            try:
                shapes = list(layer.shapes())
            except Exception:
                shapes = []
            if text_index < 0 or text_index >= len(shapes):
                return {'success': False,
                        'message': f'text_index {text_index} out of range '
                                   f'(layer has {len(shapes)} shape(s))'}
            old_shape = shapes[text_index]

            I_old = _get_inline_size(old_shape)
            if I_old is None:
                return {'success': False,
                        'message': 'target shape is not inline-wrapped '
                                   '(no inline-size in its style)'}

            mode = _get_anchor_mode(old_shape)
            T = _get_transformation(old_shape)
            alpha = _ALPHA[mode]
            beta  = _BETA[mode]
            gamma = _GAMMA[mode]

            d2 = _linear_sq(T)
            if d2 < 1e-15:
                return {'success': False,
                        'message': 'shape has a degenerate transformation'}

            if pivot == 'other':
                if side == 'right':
                    pin_coeff = alpha
                    pin_local = alpha * I_old
                else:
                    pin_coeff = beta
                    pin_local = beta * I_old
            else:
                pin_coeff = gamma
                pin_local = gamma * I_old

            pin_doc = T.map(QPointF(pin_local, 0.0))
            target_coeff = beta if side == 'right' else alpha

            k = target_coeff - pin_coeff
            if abs(k) < 1e-12:
                return {'success': False,
                        'message': 'pivot would coincide with the moving '
                                   'handle'}

            dx = target_x - pin_doc.x()
            dy = target_y - pin_doc.y()
            new_I = (dx * T.m11() + dy * T.m12()) / (k * d2)

            if new_I <= 0:
                return {'success': False,
                        'message': 'target would place the handles on the '
                                   'wrong side of the pivot'}

            new_m31 = pin_doc.x() - pin_coeff * new_I * T.m11()
            new_m32 = pin_doc.y() - pin_coeff * new_I * T.m12()
            T_new = _make_transform_like(T, new_m31, new_m32)

            new_shape = _rebuild_inline_shape(layer, old_shape, new_I, T_new)
            refresh(doc)

            return {
                'success': True,
                'message': f'Moved {side} handle of "{layer_name}" '
                           f'text {text_index}',
                'data': {
                    'layer_name': layer_name,
                    'text_index': text_index,
                    'side': side,
                    'pivot': pivot,
                    'inline_size_before': I_old,
                    'inline_size_after': new_I,
                    'anchor_before': (T.m31(), T.m32()),
                    'anchor_after': (new_m31, new_m32),
                },
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    # ------------------------------------------------------------------
    # set_text_inline_size
    # ------------------------------------------------------------------

    @command(
        category='layer',
        help_text='Set the inline-size of an inline-wrapped text shape.  '
                  'The shape\'s position and transformation are unchanged; '
                  'both handles move according to the anchor mode.',
        args={
            '--layer_name': {'type': 'str', 'required': True,
                             'help': 'Name of the vector layer'},
            '--text_index': {'type': 'int', 'default': 0,
                             'help': 'Index of the target shape within the '
                                     'layer\'s shapes() list.'},
            '--inline_size': {'type': 'float', 'required': True,
                              'help': 'New inline-size (must be positive).'},
        }
    )
    def set_text_inline_size(self, params):
        try:
            doc = Krita.instance().activeDocument()
            if not doc:
                return {'success': False, 'message': 'No active document'}

            layer_name = params.get('layer_name', '')
            text_index = int(params.get('text_index', 0))
            try:
                new_I = float(params.get('inline_size', 0))
            except (TypeError, ValueError):
                return {'success': False,
                        'message': 'inline_size must be a number'}

            if new_I <= 0:
                return {'success': False,
                        'message': 'inline_size must be positive'}

            layer = doc.nodeByName(layer_name)
            if not layer:
                return {'success': False,
                        'message': f'Layer "{layer_name}" not found'}
            if layer.type() != 'vectorlayer':
                return {'success': False,
                        'message': f'Layer "{layer_name}" is not a vector layer'}

            try:
                shapes = list(layer.shapes())
            except Exception:
                shapes = []
            if text_index < 0 or text_index >= len(shapes):
                return {'success': False,
                        'message': f'text_index {text_index} out of range '
                                   f'(layer has {len(shapes)} shape(s))'}
            old_shape = shapes[text_index]

            I_old = _get_inline_size(old_shape)
            if I_old is None:
                return {'success': False,
                        'message': 'target shape is not inline-wrapped'}

            T = _get_transformation(old_shape)

            new_shape = _rebuild_inline_shape(layer, old_shape, new_I, T)
            refresh(doc)

            return {
                'success': True,
                'message': f'Set inline-size on "{layer_name}" text '
                           f'{text_index}: {I_old} -> {new_I}',
                'data': {
                    'layer_name': layer_name,
                    'text_index': text_index,
                    'inline_size_before': I_old,
                    'inline_size_after': new_I,
                },
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    # ------------------------------------------------------------------
    # dump_all_text_shapes
    # ------------------------------------------------------------------

    @command(
        category='layer',
        help_text='Return every text shape across every open document, '
                  'with full metadata and per-word bounding boxes '
                  'measured from the layer\'s own rendered pixels.',
        args={}
    )
    def dump_all_text_shapes(self, params):
        try:
            app = Krita.instance()

            records = []
            for doc in app.documents():
                doc_path = doc.fileName() or ''
                if not doc_path:
                    doc_path = ("untitled://" + doc.name()
                                + "#" + str(id(doc)))
                doc_name = doc.name()
                doc_w = doc.width()
                doc_h = doc.height()
                scale = _doc_scale(doc)

                for layer in _collect_vector_layers(doc):
                    try:
                        shapes = list(layer.shapes())
                    except Exception:
                        continue

                    # Layer-level bounds (doc pixels) — diagnostic
                    layer_bounds = None
                    try:
                        lb = layer.bounds()
                        layer_bounds = {
                            'x': lb.x(), 'y': lb.y(),
                            'w': lb.width(), 'h': lb.height(),
                        }
                    except Exception:
                        pass

                    for i, shape in enumerate(shapes):
                        if not _is_text_shape(shape):
                            continue
                        try:
                            svg = shape.toSvg()
                        except Exception:
                            continue

                        rec = _parse_text_svg(svg)
                        text = rec.get('text', '')

                        # Save SVG x, y before we overwrite with doc-space
                        svg_x = rec.get('x', 0)
                        svg_y = rec.get('y', 0)

                        t = None
                        if hasattr(shape, 'transformation'):
                            try:
                                t = shape.transformation()
                            except Exception:
                                t = None
                        if t is None:
                            t = QTransform()

                        # Raw boundingBox() — user units per Krita API
                        raw_bbox = None
                        try:
                            rb = shape.boundingBox()
                            raw_bbox = {
                                'x': rb.x(), 'y': rb.y(),
                                'w': rb.width(), 'h': rb.height(),
                            }
                        except Exception:
                            pass

                        # Diagnostic: transform matrix
                        transform_matrix = [
                            t.m11(), t.m12(), t.m13(),
                            t.m21(), t.m22(), t.m23(),
                            t.m31(), t.m32(), t.m33(),
                        ]

                        # Doc-pixel bbox, computed from bbox × (res/72)
                        doc_bbox = _shape_doc_bbox(shape, doc, t)

                        inline_size = rec.get('inline_size')
                        font_size_for_boxes = rec.get('font_size', 12)
                        if inline_size is not None:
                            word_boxes = _words_from_pixels_wrapped(
                                layer, shape, t, text,
                                inline_size=inline_size, doc=doc,
                                font_size=font_size_for_boxes)
                        else:
                            word_boxes = _words_from_pixels(
                                layer, shape, t, text, doc=doc,
                                font_size=font_size_for_boxes)

                        if not word_boxes:
                            word_boxes = _fallback_word_box(
                                shape, t, text, doc=doc)
                        shape_bounds = _bounds_from_words(word_boxes)

                        # Position — use the doc-pixel bbox origin (this is
                        # where the shape's ink begins, matching what
                        # Krita renders).  Falls back to transform.map on
                        # the SVG anchor when the bbox was unavailable.
                        if doc_bbox is not None:
                            pos_x = doc_bbox[0]
                            pos_y = doc_bbox[1]
                        else:
                            ax = rec.get('x', 0)
                            ay = rec.get('y', 0)
                            p = t.map(QPointF(ax, ay))
                            pos_x = p.x() * scale
                            pos_y = p.y() * scale

                        rotation_deg = math.degrees(
                            math.atan2(t.m12(), t.m11()))

                        rec['document_path']   = doc_path
                        rec['document_name']   = doc_name
                        rec['document_width']  = doc_w
                        rec['document_height'] = doc_h
                        rec['document_dpi']    = doc.resolution()
                        rec['layer_name']      = layer.name()
                        rec['text_index']      = i

                        rec['x']            = pos_x
                        rec['y']            = pos_y
                        rec['rotation_deg'] = rotation_deg
                        rec['shape_bounds'] = shape_bounds
                        rec['word_boxes']   = word_boxes

                        # Diagnostic fields for export debugging
                        rec['svg_x']        = svg_x
                        rec['svg_y']        = svg_y
                        rec['raw_bbox']     = raw_bbox
                        rec['layer_bounds'] = layer_bounds
                        rec['transform']    = transform_matrix
                        rec['is_wrapped']   = inline_size is not None

                        records.append(rec)

            return {
                'success': True,
                'message': f'{len(records)} text shape(s) across '
                           f'{len(app.documents())} document(s)',
                'data': {'shapes': records},
            }
        except Exception as e:
            import traceback as _tb
            _tb.print_exc()
            return {'success': False, 'message': str(e)}
