"""
layer_text_inline.py — inline-size handle math.

STABLE.  The math for moving an inline-size handle of a wrapped text
shape while holding the other handle (or the wrapping area's centre)
fixed.  This is the geometry behind `move_text_handle` and
`set_text_inline_size` in layer_text.py — it has been iterated on
several times and is now well-tested.

THE MATH
========
A wrapped text shape has an `inline-size` (call it I) and an
`anchor-mode` (`start` / `middle` / `end`, from `text-anchor`).  The
two handles sit at fixed fractions of I relative to the shape's
anchor point (in local coordinates):

    alpha = {start: 0.0,  middle: -0.5, end: -1.0}  ← left handle
    beta  = {start: 1.0,  middle:  0.5, end:  0.0}  ← right handle
    gamma = {start: 0.5,  middle:  0.0, end: -0.5}  ← centre (derived)

Given the shape's transformation T, a handle's document position is:

    P_local = coeff * I
    P_doc   = T.map(P_local, 0)

`move_text_handle` solves for the new I that puts the moving handle at
(target_x, target_y) while keeping the pivot handle (or centre) fixed.
`set_text_inline_size` sets I directly and leaves the transform alone.

`_rebuild_inline_shape` does the actual work: it rewrites the shape's
SVG with the new `inline-size: <val>` and re-adds the shape.  It
searches for the new shape by matching the `inline-size` in its SVG —
safer than taking `layer.shapes()[-1]` because it survives a layer
that already has other shapes at that inline-size.

Imported by:
  · layer_text.py  — uses _ALPHA, _BETA, _GAMMA, _get_inline_size,
                     _get_anchor_mode, _get_transformation, _linear_sq,
                     _make_transform_like, _rebuild_inline_shape
"""

import re

from PyQt6.QtGui import QTransform
from krita import Krita

from ..utils.refresh import refresh


# inline-size / text-anchor extraction
_INLINE_SIZE_RE = re.compile(r'inline-size:\s*([0-9.]+)')
_TEXT_ANCHOR_RE = re.compile(r'text-anchor="([^"]*)"')

# Anchor-mode fractions.  See THE MATH, above.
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
    """|m11, m12|² — the squared length of the linear part's first
    column.  Appears in the `move_text_handle` solve; extracted so the
    formula in that function stays readable."""
    return T.m11() * T.m11() + T.m12() * T.m12()


def _make_transform_like(T, new_m31, new_m32):
    """Return a copy of T with only its translation replaced."""
    return QTransform(
        T.m11(), T.m12(), T.m13(),
        T.m21(), T.m22(), T.m23(),
        new_m31, new_m32, T.m33(),
    )


def _get_inline_size_from_svg(svg):
    """Extract inline-size from a raw SVG string.  Same regex as
    `_get_inline_size` but without the shape wrapper — used inside
    `_rebuild_inline_shape` while searching for the new shape."""
    m = _INLINE_SIZE_RE.search(svg)
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def _rebuild_inline_shape(layer, old_shape, new_I, new_T):
    """Rewrite `old_shape`'s `inline-size` to `new_I` and re-add it.

    Returns the freshly-created shape.  Removes `old_shape`.

    The new shape is located by matching `inline-size` in its SVG — a
    layer can already contain shapes at the same inline-size, so we
    want the shape whose inline-size matches `new_I` exactly (within
    float tolerance), not just "the last shape in the layer".
    """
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