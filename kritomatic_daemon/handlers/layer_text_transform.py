"""
layer_text_transform.py — apply a QTransform to a shape and make the
canvas actually show it.

STABLE, but THE PLACE TO LOOK if a shape "moves in the data but not on
screen".  Both `_apply_transform` and `_force_canvas_redraw` live here
together so the full "transform → data → projection → canvas tiles"
chain is visible in one file.

THE CANVAS REDRAW GAP
=====================
`shape.setTransformation(t)` from a plugin/daemon context updates the
shape's internal state (which is what `dump_all_text_shapes` reports
via `boundingBox()` and `transformation()`) and updates the projection
— but does NOT fire the same signal chain as an interactive drag.  The
canvas widget keeps painting from its stale tile cache.  The user has
to drag the shape manually to force a repaint.

`_force_canvas_redraw()` closes that gap:

  · setModified(True)  — fires the document-changed signal that an
                         interactive drag triggers implicitly; that
                         signal is what actually invalidates canvas
                         tiles.
  · canvas.update()    — direct widget repaint, dispatched onto the
                         GUI thread via QTimer.singleShot(0, …).
                         QWidget.update() from a non-GUI thread is a
                         no-op or worse, and the daemon handler may
                         not be on the GUI thread.

Both calls are wrapped in try/except — a redraw failure must not
propagate up and turn a successful transform into a failed command.

DO NOT ADD setShapeChanged(True) TO _apply_transform
====================================================
`setShapeChanged(True)` triggers a shape re-read from its internal SVG
on some Krita builds.  That SVG still carries the original x/y (or
`<tspan>` positioning), so the shape re-renders at its *original*
position in addition to the new transform — the "duplicate on push"
bug.  `update()` alone is enough for cache invalidation.

Imported by:
  · layer_text.py              — uses _apply_transform, _is_text_shape,
                                 _find_text_shape, _collect_vector_layers
  · layer_text_character.py    — receives _apply_transform as a callback
                                 (apply_transform_fn argument)
"""

from krita import Krita


def _force_canvas_redraw():
    """Force Krita's canvas to repaint after a plugin-side shape move.

    See the module docstring, THE CANVAS REDRAW GAP.
    """
    try:
        doc = Krita.instance().activeDocument()
        if doc is not None:
            doc.setModified(True)
    except Exception:
        pass

    def _do():
        try:
            win = Krita.instance().activeWindow()
            if win is not None:
                view = win.activeView()
                if view is not None:
                    canvas = view.canvas()
                    if canvas is not None and hasattr(canvas, 'update'):
                        canvas.update()
        except Exception:
            pass

    try:
        from PyQt6.QtCore import QTimer
        QTimer.singleShot(0, _do)
    except Exception:
        _do()


def _apply_transform(shape, qtransform):
    """Set the shape's transformation and force the canvas to repaint.

    `setShapeChanged(True)` is deliberately NOT called — see the module
    docstring, DO NOT ADD setShapeChanged(True) TO _apply_transform.
    """
    if not hasattr(shape, 'setTransformation'):
        return
    shape.setTransformation(qtransform)

    for method_name, args in (
        ('update', ()),
        ('updateAbsoluteGeometry', ()),
    ):
        if hasattr(shape, method_name):
            try:
                getattr(shape, method_name)(*args)
            except Exception:
                continue

    _force_canvas_redraw()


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