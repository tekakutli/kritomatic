"""
layer_text.py — the LayerTextHandler command surface.

EDITED OFTEN — new @command methods are added here.  All of the
per-command helpers live in sibling modules:

  · layer_text_svg.py          SVG parse + preservation (stable)
  · layer_text_transform.py    setTransformation + canvas redraw
  · layer_text_inline.py       inline-size handle math
  · layer_text_words.py        pixel/word-box measurement (edited often)
  · layer_text_character.py    character-range patches

Auto-discovery (`AutoDispatchHandler` scanning) finds this module
because it defines `LayerTextHandler`.  The sibling helper modules
have no handler subclass so they are ignored by discovery.

TRANSLATE-ONLY FAST PATH
========================
`patch_layer_text` has a fast path for patches that only set
`translate_dx` / `translate_dy`: it does NOT rebuild the SVG.  Rebuild
drops `<tspan>` positioning metadata; translation is common (every
push) so it must be cheap.

UNITS — DOC PIXELS → USER UNITS
===============================
The client works in document pixels (`translate_dx`/`translate_dy`
are doc pixels, derived from board coordinates via `board.scale`).
`QTransform.m31`/`m32` are 72-DPI user units.  At 300 DPI one user
unit = 4.17 doc pixels, so adding doc-pixel deltas directly moved the
shape 4.17× too far.  Both translate branches (fast path + the
`translate_dx/dy` block in the general rebuild path) divide by
`doc.resolution() / 72` before adding to the transform.
"""

import json
import math
import re
from krita import Krita
from PyQt6.QtGui import QTransform
from PyQt6.QtCore import QPointF

from ..decorators import command, AutoDispatchHandler
from ..utils.refresh import refresh

from .layer_text_character import handle_character_patch
from .layer_text_svg import (
    _parse_text_svg,
    _extra_text_attrs,
    _preserved_body,
)
from .layer_text_transform import (
    _apply_transform,
    _is_text_shape,
    _find_text_shape,
    _collect_vector_layers,
)
from .layer_text_inline import (
    _ALPHA,
    _BETA,
    _GAMMA,
    _get_inline_size,
    _get_anchor_mode,
    _get_transformation,
    _linear_sq,
    _make_transform_like,
    _rebuild_inline_shape,
)
from .layer_text_words import (
    _doc_scale,
    _shape_doc_bbox,
    _words_from_pixels_wrapped,
    _words_from_pixels,
    _fallback_word_box,
    _bounds_from_words,
)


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
            '--rotation': {'type': 'float', 'default': 0, 'help': 'Rotation in degrees around (x, y)'},
            '--transform': {'type': 'str', 'required': False, 'help': '6-element affine list [m11, m12, m21, m22, dx, dy]'},
            '--inline_size': {'type': 'float', 'required': False, 'help': 'Optional wrap width'},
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
            font_size = int(round(float(params.get('font_size', 12) or 12)))
            x = float(params.get('x', 0) or 0)
            y = float(params.get('y', 0) or 0)
            color = params.get('color', '#000000')
            alignment = params.get('alignment', 'left')
            rotation = float(params.get('rotation', 0) or 0)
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

            shapes_before = list(target_layer.shapes())
            added_shapes = target_layer.addShapesFromSvg(svg)
            new_shape = None

            if added_shapes:
                new_shape = added_shapes[-1]
            else:
                before_set = set(shapes_before)
                all_shapes = list(target_layer.shapes())
                for s in reversed(all_shapes):
                    if s not in before_set:
                        new_shape = s
                        break
                if new_shape is None and all_shapes:
                    new_shape = all_shapes[-1]

            transform_warning = None
            if new_shape is not None:
                vals = None
                if transform_raw:
                    try:
                        raw_vals = json.loads(transform_raw) if isinstance(transform_raw, str) else transform_raw
                        vals = [float(v) for v in raw_vals]
                        if len(vals) != 6:
                            vals = None
                    except Exception as exc:
                        transform_warning = f"transform parse failed: {exc}"
                        vals = None

                if is_wrapped:
                    if vals is not None:
                        m11, m12, m21, m22, dx, dy = vals
                        t = QTransform(m11, m12, m21, m22, x + dx, y + dy)
                        _apply_transform(new_shape, t)
                    else:
                        t = QTransform()
                        if rotation:
                            t.rotate(rotation)
                        t.translate(x, y)
                        _apply_transform(new_shape, t)
                else:
                    if vals is not None:
                        m11, m12, m21, m22, dx, dy = vals
                        t = QTransform(m11, m12, m21, m22, dx, dy)
                        _apply_transform(new_shape, t)
                    elif rotation:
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
                    'transform_warning': transform_warning,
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
            #
            # UNITS: translate_dx / translate_dy arrive in DOCUMENT
            # PIXELS (the client works in document-pixel space via
            # `board.scale`).  QTransform.m31 / m32 are in USER UNITS
            # (72 DPI).  At 300 DPI one user unit = 4.17 doc pixels,
            # so adding doc-pixel deltas directly moved the shape
            # ~4.17× too far.  Divide by (resolution / 72) before
            # adding to the transform.
            # ------------------------------------------------------------------
            only_translate = (
                "translate_dx" in patch or "translate_dy" in patch
            ) and all(
                k in ("translate_dx", "translate_dy")
                for k in patch.keys()
            )
            if only_translate:
                try:
                    dx_doc = float(patch.get('translate_dx', 0) or 0)
                except (TypeError, ValueError):
                    dx_doc = 0.0
                try:
                    dy_doc = float(patch.get('translate_dy', 0) or 0)
                except (TypeError, ValueError):
                    dy_doc = 0.0
                if dx_doc or dy_doc:
                    # Document pixels → user units (72 DPI).
                    try:
                        doc_scale = float(doc.resolution()) / 72.0
                    except Exception:
                        doc_scale = 1.0
                    if not doc_scale or doc_scale <= 0:
                        doc_scale = 1.0
                    dx = dx_doc / doc_scale
                    dy = dy_doc / doc_scale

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
            # Iterate REVERSED — layer.shapes() returns bottom-to-top,
            # so the shape we just added is the LAST one.  Checking
            # newest-first avoids selecting an older shape that shares
            # the same text (duplicated slides are common).
            for s in reversed(list(layer.shapes())):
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
                    # Same doc-pixel → user-unit conversion as the
                    # translate-only fast path above.
                    try:
                        doc_scale = float(doc.resolution()) / 72.0
                    except Exception:
                        doc_scale = 1.0
                    if not doc_scale or doc_scale <= 0:
                        doc_scale = 1.0
                    tdx = translate_dx / doc_scale
                    tdy = translate_dy / doc_scale

                    if base_T is None:
                        base_T = QTransform()
                    base_T = QTransform(
                        base_T.m11(), base_T.m12(), base_T.m13(),
                        base_T.m21(), base_T.m22(), base_T.m23(),
                        base_T.m31() + tdx,
                        base_T.m32() + tdy,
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
