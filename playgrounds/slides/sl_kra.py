"""
sl_kra.py — extract text shapes from .kra files.

Approach: brute-force scan every entry in the .kra zip for SVG content
that contains <text> elements.  Robust against `src` / `filename` /
`nodetype` variations across Krita versions — we still read maindoc.xml
for the document dimensions, but we never trust its layer `src` paths
to enumerate shapes.

TEXT MEASUREMENT — Qt FONT METRICS
==================================
The old version estimated text width as `char-count × font-size × 0.55`
and height as `n_lines × font-size × 1.2`.  Without a font engine,
those are off by 20-50% for wide/narrow fonts — the "dilated" boxes.

We now use PyQt6's `QFontMetrics` / `QTextDocument` — the same font
engine Krita uses for its own text rendering — to compute accurate
widths and heights.  No document is opened in Krita: the .kra is read
with `zipfile` (plain file I/O), and the text is measured offline in
this process.

`QFontMetrics` requires a `QGuiApplication` instance.  We create a
headless one (`QT_QPA_PLATFORM=offscreen`) on first import — it costs
nothing and lets the font machinery work in a server process.

If PyQt6 is not installed, or the QGuiApplication creation fails, we
fall back to the char-count heuristic — the old behavior, so no
regression.

WHY NOT THE DAEMON
==================
The daemon's `dump_all_text_shapes` gives pixel-exact bounds by
reading rendered ink.  But it requires the .kra to be OPEN as a Krita
document — and every `open_document` call risks a leaked tab if the
RPC times out (client gives up while the daemon finishes on its own
end).  The user asked for zero opens.  Qt metrics give near-exact
bounds without touching Krita's document list.
"""

import math
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

# --------------------------------------------------------------------------
#  Qt font-metrics setup — headless, optional
# --------------------------------------------------------------------------

try:
    import os as _os
    _os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from PyQt6.QtGui import (
        QFont, QFontMetrics, QTextDocument, QGuiApplication,
    )

    # QFontMetrics needs a QGuiApplication.  Create one headless if
    # none exists.  The offscreen platform above makes this work in a
    # server process with no display.
    if QGuiApplication.instance() is None:
        _qapp = QGuiApplication([])
    else:
        _qapp = QGuiApplication.instance()

    _QT_AVAILABLE = True
except Exception:
    _QT_AVAILABLE = False


# --------------------------------------------------------------------------
#  Text measurement — Qt first, heuristic fallback
# --------------------------------------------------------------------------

def _measure_text_qt(text, font_family, font_size, inline_size=None):
    """Return (width, height) in document pixels for `text` rendered at
    `font_size` in `font_family`.

    For wrapped text (`inline_size` > 0), uses QTextDocument so wrapping
    happens the same way Krita lays it out.

    Returns None if Qt fails — caller falls back to the heuristic.
    """
    if not _QT_AVAILABLE:
        return None

    try:
        font = QFont(font_family or "sans-serif")
        font.setPixelSize(max(1, int(round(font_size))))

        if inline_size and inline_size > 0:
            # Wrapped text — QTextDocument wraps at inline_size just
            # like Krita's SVG 2 layout engine.
            doc = QTextDocument()
            doc.setDefaultFont(font)
            doc.setPlainText(text)
            doc.setDocumentMargin(0)
            doc.setTextWidth(float(inline_size))
            size = doc.size()
            w = float(size.width())
            h = float(size.height())
            if w > 0 and h > 0:
                return w, h
            # QTextDocument returned degenerate — fall through to
            # single-line measure as a last resort.
            fm = QFontMetrics(font)
            n_lines = text.count("\n") + 1
            return float(inline_size), float(fm.height() * n_lines)

        # Single line, or explicit \n.  horizontalAdvance gives the
        # advance width (includes kerning), which is what Krita's
        # renderer uses for layout.
        lines = text.split("\n") if "\n" in text else [text]
        fm = QFontMetrics(font)
        max_w = max((fm.horizontalAdvance(l) for l in lines), default=0.0)
        if max_w > 0:
            return float(max_w), float(fm.height() * len(lines))
    except Exception:
        pass

    return None


def _measure_text_heuristic(text, font_size, inline_size=None):
    """Char-count estimate — used only when Qt is unavailable."""
    if inline_size and inline_size > 0:
        chars_per_line = max(1, inline_size / max(font_size * 0.55, 1))
        if "\n" in text:
            n_lines = len(text.split("\n"))
        else:
            n_lines = max(1, int(math.ceil(len(text) / chars_per_line)))
        return float(inline_size), float(n_lines * font_size * 1.2)
    lines = text.split("\n") if "\n" in text else [text]
    max_len = max((len(l) for l in lines), default=len(text))
    return (float(max_len * font_size * 0.55),
            float(len(lines) * font_size * 1.2))


def _measure_text(text, font_family, font_size, inline_size=None):
    """Measure text width/height.  Qt first, heuristic fallback."""
    r = _measure_text_qt(text, font_family, font_size, inline_size)
    if r is not None:
        return r
    return _measure_text_heuristic(text, font_size, inline_size)


# --------------------------------------------------------------------------
#  XML / number helpers
# --------------------------------------------------------------------------

def _local_name(tag):
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


_NUM_SUFFIXES = ("px", "pt", "pc", "mm", "cm", "in", "em", "ex", "%")


def _parse_float(val, default=0.0):
    if val is None:
        return default
    s = str(val).strip()
    for suffix in _NUM_SUFFIXES:
        if s.endswith(suffix):
            s = s[:-len(suffix)]
            break
    try:
        return float(s)
    except (ValueError, TypeError):
        return default


def _parse_style(style_str):
    result = {}
    if not style_str:
        return result
    for part in style_str.split(";"):
        if ":" in part:
            key, val = part.split(":", 1)
            key = key.strip().lower()
            val = val.strip()
            if key:
                result[key] = val
    return result


# --------------------------------------------------------------------------
#  2x3 affine helpers
# --------------------------------------------------------------------------

def _mul_mat(m1, m2):
    """Compose: result = m1 ∘ m2 (apply m2 first, then m1)."""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return [
        a1 * a2 + c1 * b2,  b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,  b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    ]


def _apply_mat(m, x, y):
    a, b, c, d, e, f = m
    return (a * x + c * y + e, b * x + d * y + f)


def _parse_transform_attr(transform_str):
    """Parse an SVG `transform="..."` attribute into [a,b,c,d,e,f]."""
    if not transform_str or not transform_str.strip():
        return None

    mat = None
    for m in re.finditer(r'(\w+)\s*\(([^)]*)\)', transform_str):
        name = m.group(1).lower()
        args_str = m.group(2)
        args = []
        for tok in re.split(r'[\s,]+', args_str.strip()):
            if not tok:
                continue
            try:
                args.append(float(tok))
            except ValueError:
                args = []
                break
        if not args:
            continue

        if name == "translate":
            tx = args[0]
            ty = args[1] if len(args) > 1 else 0.0
            t = [1, 0, 0, 1, tx, ty]
        elif name == "scale":
            sx = args[0]
            sy = args[1] if len(args) > 1 else sx
            t = [sx, 0, 0, sy, 0, 0]
        elif name == "rotate":
            angle = math.radians(args[0])
            cx = args[1] if len(args) >= 3 else 0.0
            cy = args[2] if len(args) >= 3 else 0.0
            cos_a = math.cos(angle)
            sin_a = math.sin(angle)
            r = [cos_a, sin_a, -sin_a, cos_a, 0, 0]
            if cx or cy:
                t = _mul_mat(_mul_mat([1, 0, 0, 1, cx, cy], r),
                             [1, 0, 0, 1, -cx, -cy])
            else:
                t = r
        elif name == "matrix":
            if len(args) < 6:
                continue
            t = args[:6]
        elif name == "skewx":
            t = [1, 0, math.tan(math.radians(args[0])), 1, 0, 0]
        elif name == "skewy":
            t = [1, math.tan(math.radians(args[0])), 0, 1, 0, 0]
        else:
            continue

        mat = t if mat is None else _mul_mat(mat, t)

    return mat


# --------------------------------------------------------------------------
#  Text content extraction
# --------------------------------------------------------------------------

def _extract_text_content(elem):
    parts = []
    if elem.text:
        parts.append(elem.text)
    for child in elem:
        parts.append(_extract_text_content(child))
        if child.tail:
            parts.append(child.tail)
    return "".join(parts)


def _first_tspan_attr(text_elem, attr_name):
    for elem in text_elem.iter():
        if _local_name(elem.tag) == "tspan":
            if attr_name in elem.attrib:
                return elem.attrib[attr_name]
    return None


def _read_attr_or_style(elem, style, name, default=""):
    v = elem.attrib.get(name)
    if v:
        return v
    v = style.get(name)
    if v:
        return v
    return default


def _process_text_element(elem, transform, shapes, dpi=300, doc_scale=(1.0, 1.0)):
    """Extract one <text> element as a shape dict and append to `shapes`."""
    style = _parse_style(elem.attrib.get("style", ""))

    font_family = _read_attr_or_style(elem, style, "font-family", "sans-serif")
    font_size_pt = _parse_float(
        _read_attr_or_style(elem, style, "font-size", "12"), 12.0)
    if font_size_pt <= 0:
        font_size_pt = 12.0

    fill = _read_attr_or_style(elem, style, "fill", "#000000")

    text = _extract_text_content(elem)
    if not text.strip():
        return

    x_str = _first_tspan_attr(elem, "x") or elem.attrib.get("x")
    y_str = _first_tspan_attr(elem, "y") or elem.attrib.get("y")
    x_pt = _parse_float(x_str, 0.0)
    y_pt = _parse_float(y_str, 0.0)

    # inline-size — wrapped text
    inline_size_pt = None
    if "inline-size" in style:
        try:
            inline_size_pt = float(style["inline-size"])
        except (TypeError, ValueError):
            inline_size_pt = None

    dpi_scale = float(dpi) / 72.0
    x_px = x_pt * dpi_scale
    y_px = y_pt * dpi_scale
    font_size_px = font_size_pt * dpi_scale
    inline_size_px = inline_size_pt * dpi_scale if inline_size_pt else None

    # ---- Measure with Qt (fallback: heuristic) ----
    est_w, est_h = _measure_text(text, font_family, font_size_px,
                                 inline_size=inline_size_px)
    est_w = max(est_w, font_size_px)
    est_h = max(est_h, font_size_px * 0.6)

    # Horizontal anchor
    anchor = _read_attr_or_style(elem, style, "text-anchor", "start").lower()
    if anchor == "middle":
        left_x_px = x_px - est_w / 2
    elif anchor == "end":
        left_x_px = x_px - est_w
    else:
        left_x_px = x_px

    # Vertical baseline
    baseline = _read_attr_or_style(elem, style, "dominant-baseline",
                                   "auto").lower()
    if baseline in ("middle", "central"):
        top_y_px = y_px - est_h / 2
    elif baseline in ("hanging", "text-before-edge", "text-top"):
        top_y_px = y_px
    elif baseline in ("text-after-edge", "ideographic"):
        top_y_px = y_px - est_h
    else:
        top_y_px = y_px - font_size_px * 0.8

    dx_doc, dy_doc = doc_scale
    inv_dx = 1.0 / dx_doc if dx_doc else 1.0
    inv_dy = 1.0 / dy_doc if dy_doc else 1.0

    # Apply accumulated transform to the 4 corners
    if transform is not None:
        inv_dpi = 1.0 / dpi_scale if dpi_scale > 0 else 1.0
        corners_pt = [
            (left_x_px * inv_dpi,           top_y_px * inv_dpi),
            ((left_x_px + est_w) * inv_dpi, top_y_px * inv_dpi),
            ((left_x_px + est_w) * inv_dpi, (top_y_px + est_h) * inv_dpi),
            (left_x_px * inv_dpi,           (top_y_px + est_h) * inv_dpi),
        ]
        tcorners = [_apply_mat(transform, cx, cy) for cx, cy in corners_pt]
        xs = [p[0] for p in tcorners]
        ys = [p[1] for p in tcorners]
        doc_x = min(xs)
        doc_y = min(ys)
        doc_w = max(xs) - doc_x
        doc_h = max(ys) - doc_y
        m11, m12, m21, m22, _, _ = transform
        linear_transform = [m11 * inv_dx, m12, m21, m22 * inv_dy, 0.0, 0.0]
    else:
        doc_x = left_x_px
        doc_y = top_y_px
        doc_w = est_w
        doc_h = est_h
        linear_transform = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]

    shapes.append({
        "text":            text,
        "x":               doc_x,
        "y":               doc_y,
        "w":               max(doc_w, 1.0),
        "h":               max(doc_h, 1.0),
        "fontSize":        font_size_px,
        "fontFamily":      font_family,
        "color":           fill,
        "inlineSize":      inline_size_px,
        "linearTransform": linear_transform,
    })


# --------------------------------------------------------------------------
#  SVG parsing
# --------------------------------------------------------------------------

def parse_svg_text_shapes(svg_content, doc_width=0, doc_height=0, dpi=300):
    """Parse an SVG string, return every <text> element as a shape in
    DOCUMENT PIXEL coordinates."""
    shapes = []
    try:
        root = ET.fromstring(svg_content)
    except ET.ParseError:
        return shapes

    svg_w = _parse_float(root.attrib.get("width"), 0)
    svg_h = _parse_float(root.attrib.get("height"), 0)

    vb_x = vb_y = vb_w = vb_h = 0.0
    vb = root.attrib.get("viewBox")
    if vb:
        parts = vb.replace(",", " ").split()
        if len(parts) == 4:
            try:
                vb_x, vb_y, vb_w, vb_h = [float(p) for p in parts]
            except ValueError:
                pass

    if svg_w <= 0 and vb_w > 0:
        svg_w, svg_h = vb_w, vb_h
    elif svg_w <= 0 and doc_width > 0:
        svg_w, svg_h = doc_width, doc_height

    root_transform = None
    if vb_w > 0 and vb_h > 0 and svg_w > 0 and svg_h > 0:
        sx = svg_w / vb_w
        sy = svg_h / vb_h
        if (abs(sx - 1.0) > 1e-6 or abs(sy - 1.0) > 1e-6
                or abs(vb_x) > 1e-6 or abs(vb_y) > 1e-6):
            root_transform = [sx, 0, 0, sy, -vb_x * sx, -vb_y * sy]

    doc_scale = (1.0, 1.0)
    if doc_width > 0 and doc_height > 0 and svg_w > 0 and svg_h > 0:
        dx = doc_width / svg_w
        dy = doc_height / svg_h
        doc_scale = (dx, dy)
        if abs(dx - 1.0) > 1e-6 or abs(dy - 1.0) > 1e-6:
            doc_transform = [dx, 0, 0, dy, 0, 0]
            if root_transform is not None:
                root_transform = _mul_mat(doc_transform, root_transform)
            else:
                root_transform = doc_transform

    def visit(elem, inherited):
        own = _parse_transform_attr(elem.attrib.get("transform", ""))
        if own is not None and inherited is not None:
            combined = _mul_mat(inherited, own)
        elif own is not None:
            combined = own
        else:
            combined = inherited

        if _local_name(elem.tag) == "text":
            _process_text_element(
                elem, combined, shapes, dpi=dpi, doc_scale=doc_scale
            )

        for child in elem:
            visit(child, combined)

    visit(root, root_transform)
    return shapes


# --------------------------------------------------------------------------
#  .kra parsing
# --------------------------------------------------------------------------

def parse_kra_text_shapes(kra_path):
    """Parse a .kra file: return document dims and every text shape."""
    result = {"width": 0, "height": 0, "shapes": [], "error": None, "dpi": 300}

    try:
        with zipfile.ZipFile(kra_path) as zf:
            try:
                maindoc_bytes = zf.read("maindoc.xml")
            except KeyError:
                result["error"] = "no maindoc.xml"
                return result

            try:
                maindoc_root = ET.fromstring(maindoc_bytes.decode("utf-8"))
            except (ET.ParseError, UnicodeDecodeError) as e:
                result["error"] = f"maindoc parse error: {e}"
                return result

            for elem in maindoc_root.iter():
                if "width" in elem.attrib and "height" in elem.attrib:
                    try:
                        result["width"] = int(float(elem.attrib["width"]))
                        result["height"] = int(float(elem.attrib["height"]))
                        for attr in ("x-res", "y-res", "resolution", "dpi"):
                            if attr in elem.attrib:
                                try:
                                    result["dpi"] = int(float(elem.attrib[attr]))
                                    break
                                except ValueError:
                                    pass
                        break
                    except ValueError:
                        pass

            if result["width"] <= 0 or result["height"] <= 0:
                result["error"] = "no document dimensions"
                return result

            all_shapes = []
            for entry in zf.namelist():
                low = entry.lower()
                if low in ("mimetype", "maindoc.xml", "documentinfo.xml"):
                    continue
                if low.endswith((".png", ".jpg", ".jpeg", ".xml",
                                 ".icc", ".profile", ".txt")):
                    continue
                if "mergedimage" in low or "preview" in low:
                    continue

                try:
                    content = zf.read(entry)
                except Exception:
                    continue

                if not content or b"<svg" not in content[:512]:
                    continue

                try:
                    svg_content = content.decode("utf-8")
                except UnicodeDecodeError:
                    continue

                if "<text" not in svg_content:
                    continue

                layer_shapes = parse_svg_text_shapes(
                    svg_content,
                    doc_width=result["width"],
                    doc_height=result["height"],
                    dpi=result["dpi"],
                )
                if layer_shapes:
                    all_shapes.extend(layer_shapes)

            result["shapes"] = all_shapes
            return result

    except zipfile.BadZipFile:
        result["error"] = "not a valid zip / .kra"
        return result
    except Exception as e:
        result["error"] = f"parse failed: {e}"
        return result


# --------------------------------------------------------------------------
#  Directory scan
# --------------------------------------------------------------------------

def scan_directory(dir_path, max_files=100):
    p = Path(dir_path).expanduser()
    if not p.exists():
        return {"success": False,
                "message": f"directory not found: {dir_path}"}
    if not p.is_dir():
        return {"success": False,
                "message": f"not a directory: {dir_path}"}

    try:
        p = p.resolve()
    except OSError as e:
        return {"success": False, "message": f"resolve failed: {e}"}

    kra_files = []
    try:
        for entry in sorted(p.iterdir()):
            if entry.is_file() and entry.suffix.lower() in (".kra", ".krz"):
                kra_files.append(entry)
                if len(kra_files) >= max_files:
                    break
    except OSError as e:
        return {"success": False, "message": f"read failed: {e}"}

    slots = []
    for kra in kra_files:
        parsed = parse_kra_text_shapes(str(kra))
        slots.append({
            "tag":    kra.stem,
            "path":   str(kra),
            "width":  parsed["width"],
            "height": parsed["height"],
            "shapes": parsed["shapes"],
            "error":  parsed["error"],
        })

    return {"success": True, "slots": slots}
