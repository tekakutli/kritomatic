"""
layer_text_words.py — per-word bounding-box extraction.

MOST LIKELY TO BE EDITED.  All of the pixel/ink/rendering heuristics
that produce the word boxes the playgrounds draw live here.  This is
where you'll iterate on accuracy, DPI handling, wrapped-text detection
etc.

TWO PIPELINES
=============
Wrapped text (inline-size + pre-wrap):
    Rendered in isolation with QTextDocument at pixelSize — completely
    ink-contained, no cross-shape contamination.  Ink count matches
    Krita's own render to ~0.2% on test data.  `_words_from_pixels_common`
    prefers QD's own visual-line texts (block.text() sliced with
    line.textStart/textLength) so word→box mapping survives a QD wrap
    that `text.split('\\n')` doesn't know about.

Pre-positioned text (no inline-size):
    Read from `layer.projectionPixelData` inside the shape's bbox
    region, then line-split, x-cluster, prune external ink, and fit
    runs per line to the target word count.

UNITS — WHY WE MULTIPLY BY resolution/72
========================================
Krita's `shape.boundingBox()` returns 72-DPI user units.  At 300 DPI
(most docs) every reported coordinate is 4.17× smaller than where the
ink actually lands in the document pixels.  `_doc_scale(doc)` gives
the multiplier: `doc.resolution() / 72.0`.  At 72 DPI it is 1.0 —
72-DPI docs are unaffected.

The shape's transform matrix is NOT applied to bbox corners: its
translation (m31, m32) *equals* the bbox origin already reported by
`boundingBox()`, so `transform.map(bbox_corners)` would just hand back
the same numbers in user units (still not pixels).  The whole
"4.16× too small" bug traced to applying the transform instead of
multiplying by res/72.

DIAGNOSTIC FIELDS
=================
`dump_all_text_shapes` (in layer_text.py) writes `raw_bbox`,
`svg_x`/`svg_y`, `layer_bounds`, `transform`, `is_wrapped` alongside
the final doc-pixel `x`/`y`/`shape_bounds` so an export can be
compared field-by-field against what Krita reports.

Imported by:
  · layer_text.py  — uses _doc_scale, _shape_doc_bbox,
                     _words_from_pixels_wrapped, _words_from_pixels,
                     _fallback_word_box, _bounds_from_words
"""

import html
import math
import re

from krita import Krita


# ==========================================================================
#  Small helpers
# ==========================================================================

def _source_words(text):
    """Whitespace-split into word tokens, dropping empty ones."""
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
    future fix for rotated shapes has a place to hook in.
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


# ==========================================================================
#  Ink line-splitting (y-clustering)
# ==========================================================================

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


# ==========================================================================
#  X-clustering (word segmentation within a line)
# ==========================================================================

def _cluster_line_by_x(line_pixels):
    """Split a line's ink into horizontal runs at gaps > threshold."""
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


# ==========================================================================
#  QTextDocument rendering for wrapped text
# ==========================================================================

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


# ==========================================================================
#  Public entry points
# ==========================================================================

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