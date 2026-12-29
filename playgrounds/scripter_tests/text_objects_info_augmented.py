"""
Scripter test — inspect all text shapes in the active Krita document.

Run in Krita's Scripter (Tools > Scripts > Scripter).

Designed for diffing ORIGINAL vs CASTED .kra files.  Output is plain
text — copy-paste it into a message.

What it shows, per text shape:
  · declared params from the SVG — font-size, inline-size, x, y,
    text-anchor, dominant-baseline, white-space, line-height, fill
  · transform matrix + anchor mapped through it (user units and doc px)
  · shape.boundingBox() in user units and in doc pixels (× res/72)
  · actual rendered ink — pixel count, per-line height/y/x extents,
    largest y-gap, ink bbox
  · full SVG body (truncated if > MAX_SVG_CHARS)

How to read the diff (original vs casted):
  · inline-size too big in casted   → wrapping shifted later
  · font-size   too big in casted   → glyphs too tall, boxes too tall
  · ink line-count differs          → wrapping differs
  · ink bbox ≫ bbox, or displaced   → shape declared bounds are wrong

CONFIG below lets you restrict to one layer or one shape.  Default
scans every text shape on every vector layer of the active document.

(Note: the previous failure `'NoneType' object has no attribute
'shapes'` was because the casted .kra's vector layer is named "text",
not "Vector Layer 1" — see sc_generate.py's `layer_name="text"`.  This
version lists layers first and never hard-fails on a missing name.)
"""
from krita import Krita
from PyQt6.QtCore import QPointF
import math, re, html

# ------------------------------------------------------------------
#  CONFIG
# ------------------------------------------------------------------

TARGET_LAYER     = ""     # "" = all vector layers; else exact name
TARGET_INDEX     = None   # None = every shape in the layer
INCLUDE_FULL_SVG = True   # include the shape's raw SVG
MAX_SVG_CHARS    = 4000   # truncate SVG body if longer


# ------------------------------------------------------------------
#  Helpers
# ------------------------------------------------------------------

def find_layer(node, name):
    if node.name() == name:
        return node
    for c in node.childNodes():
        r = find_layer(c, name)
        if r:
            return r
    return None


def collect_vector_layers(node):
    out = []
    if node.type() == 'vectorlayer':
        out.append(node)
    for c in node.childNodes():
        out.extend(collect_vector_layers(c))
    return out


def parse_svg_attrs(svg):
    """Extract debug-relevant attributes from a text SVG."""
    info = {}
    m_open = re.search(r'<text\b([^>]*)>', svg)
    if not m_open:
        return info
    attrs_blob = m_open.group(1)

    attrs = dict(re.findall(r'\b([a-zA-Z:_-]+)="([^"]*)"', attrs_blob))
    for k in ('x', 'y', 'font-size', 'font-family', 'fill',
              'text-anchor', 'dominant-baseline', 'font-weight',
              'font-style', 'letter-spacing', 'line-height',
              'stroke', 'stroke-width'):
        if k in attrs:
            info[k] = attrs[k]

    sm = re.search(r'style="([^"]*)"', attrs_blob)
    if sm:
        for part in sm.group(1).split(';'):
            if ':' in part:
                k, v = part.split(':', 1)
                info['style.' + k.strip()] = v.strip()

    body_m = re.search(r'<text[^>]*>(.*?)</text>', svg, re.DOTALL)
    if body_m:
        body = body_m.group(1)
        body_plain = html.unescape(re.sub(r'<[^>]+>', '', body))
        info['text'] = body_plain
        info['text_len'] = len(body_plain)
        info['text_lines'] = body_plain.count('\n') + 1
        info['tspan_count'] = len(re.findall(r'<tspan', body))
    return info


def ink_stats(layer, shape, doc):
    """Per-line ink stats for the shape, in doc-pixel space."""
    b = shape.boundingBox()
    scale = doc.resolution() / 72.0

    bx, by = b.x() * scale, b.y() * scale
    bw, bh = b.width() * scale, b.height() * scale

    PAD = 2
    rx  = max(0, int(math.floor(bx)) - PAD)
    ry  = max(0, int(math.floor(by)) - PAD)
    rx2 = min(doc.width(),  int(math.ceil(bx + bw)) + PAD)
    ry2 = min(doc.height(), int(math.ceil(by + bh)) + PAD)
    r_w, r_h = rx2 - rx, ry2 - ry
    if r_w <= 0 or r_h <= 0:
        return None

    raw = layer.projectionPixelData(rx, ry, r_w, r_h)
    pixels = bytes(raw) if raw else b""
    if len(pixels) < r_w * r_h * 4:
        return None

    ink = []
    for yy in range(r_h):
        base = yy * r_w
        for xx in range(r_w):
            if pixels[(base + xx) * 4 + 3] > 0:
                ink.append((rx + xx + 0.5, ry + yy + 0.5))

    if not ink:
        return {'ink_count': 0, 'lines': [], 'ink_bbox': None}

    ink_bbox = (
        min(p[0] for p in ink),
        min(p[1] for p in ink),
        max(p[0] for p in ink) - min(p[0] for p in ink),
        max(p[1] for p in ink) - min(p[1] for p in ink),
    )

    # Same line-split heuristic the daemon uses (pre-tall-line-fix)
    ink_by_y = sorted(ink, key=lambda p: p[1])
    ys = [p[1] for p in ink_by_y]
    gaps = [ys[i + 1] - ys[i] for i in range(len(ys) - 1)]
    largest = max(gaps) if gaps else 0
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

    line_info = []
    for ln in lines:
        if not ln:
            continue
        y0 = min(p[1] for p in ln)
        y1 = max(p[1] for p in ln)
        x0 = min(p[0] for p in ln)
        x1 = max(p[0] for p in ln)
        line_info.append({
            'y0': y0, 'y1': y1, 'h': y1 - y0,
            'x0': x0, 'x1': x1, 'w': x1 - x0,
            'n':  len(ln),
        })

    return {
        'ink_count':     len(ink),
        'lines':         line_info,
        'largest_y_gap': largest,
        'threshold':     threshold,
        'ink_bbox':      ink_bbox,
    }


def dump_shape(layer, idx, shape, doc):
    try:
        svg = shape.toSvg()
    except Exception as e:
        print(f"  [idx {idx}] SVG read failed: {e}")
        return

    info = parse_svg_attrs(svg)
    scale = doc.resolution() / 72.0

    print(f"\n  ── shape idx {idx}  text={info.get('text','')[:60]!r}")
    print(f"     text_len={info.get('text_len')}  "
          f"text_lines={info.get('text_lines')}  "
          f"tspan_count={info.get('tspan_count')}")

    is_wrapped = 'style.inline-size' in info
    print(f"     wrapped={is_wrapped}  "
          f"inline-size={info.get('style.inline-size', '—')}  "
          f"white-space={info.get('style.white-space', '—')}")
    print(f"     font-family={info.get('font-family', '—')}  "
          f"font-size={info.get('font-size') or info.get('style.font-size', '—')}")
    print(f"     text-anchor={info.get('text-anchor', '—')}  "
          f"dominant-baseline={info.get('dominant-baseline', '—')}")
    print(f"     x={info.get('x', '—')}  y={info.get('y', '—')}  "
          f"fill={info.get('fill', '—')}")
    if 'style.line-height' in info:
        print(f"     line-height={info['style.line-height']}")
    if 'style.letter-spacing' in info:
        print(f"     letter-spacing={info['style.letter-spacing']}")

    # Transform
    t = None
    if hasattr(shape, 'transformation'):
        try:
            t = shape.transformation()
        except Exception:
            t = None
    if t is not None:
        print(f"     transform: m11={t.m11():.4f} m12={t.m12():.4f} "
              f"m21={t.m21():.4f} m22={t.m22():.4f} "
              f"m31={t.m31():.4f} m32={t.m32():.4f}")
    else:
        print(f"     transform: None")

    # Anchor mapped through transform
    if t is not None:
        try:
            ax = float(info.get('x') or 0)
            ay = float(info.get('y') or 0)
            p = t.map(QPointF(ax, ay))
            print(f"     anchor (SVG x,y) = ({ax}, {ay}) user units")
            print(f"     anchor × transform = "
                  f"({p.x():.4f}, {p.y():.4f}) user units")
            print(f"     anchor × transform × res/72 = "
                  f"({p.x()*scale:.2f}, {p.y()*scale:.2f}) doc pixels")
        except Exception as e:
            print(f"     anchor map failed: {e}")

    # Bounding box
    b = shape.boundingBox()
    print(f"     bbox (user units): x={b.x():.2f}  y={b.y():.2f}  "
          f"w={b.width():.2f}  h={b.height():.2f}")
    print(f"     bbox (doc pixels): x={b.x()*scale:.2f}  y={b.y()*scale:.2f}  "
          f"w={b.width()*scale:.2f}  h={b.height()*scale:.2f}  "
          f"(res/72={scale:.4f})")

    # Ink
    stats = ink_stats(layer, shape, doc)
    if stats is None:
        print(f"     ink: <could not read>")
    elif stats['ink_count'] == 0:
        print(f"     ink: 0 pixels")
    else:
        ib = stats['ink_bbox']
        print(f"     ink: {stats['ink_count']} px, "
              f"{len(stats['lines'])} line(s), "
              f"largest_y_gap={stats['largest_y_gap']:.1f}, "
              f"threshold={stats['threshold']:.1f}")
        print(f"     ink bbox (doc px): x={ib[0]:.1f}  y={ib[1]:.1f}  "
              f"w={ib[2]:.1f}  h={ib[3]:.1f}")
        for li, ln in enumerate(stats['lines']):
            print(f"       line[{li}]: y={ln['y0']:.1f}..{ln['y1']:.1f} "
                  f"(h={ln['h']:.1f})  x={ln['x0']:.1f}..{ln['x1']:.1f} "
                  f"(w={ln['w']:.1f})  n={ln['n']}")

    if INCLUDE_FULL_SVG:
        print(f"\n     ── SVG ({len(svg)} chars) ──")
        if len(svg) <= MAX_SVG_CHARS:
            print(svg)
        else:
            print(svg[:MAX_SVG_CHARS])
            print(f"     ... [{len(svg) - MAX_SVG_CHARS} more chars]")
        print(f"     ── end SVG ──")


def main():
    app = Krita.instance()
    doc = app.activeDocument()
    if doc is None:
        print("NO ACTIVE DOCUMENT")
        return

    print("=" * 72)
    print(f"DOCUMENT: {doc.fileName() or '(untitled)'}")
    print(f"  size: {doc.width()} × {doc.height()}  "
          f"resolution: {doc.resolution()}  "
          f"(res/72 = {doc.resolution()/72.0:.4f})")
    print("=" * 72)

    all_layers = collect_vector_layers(doc.rootNode())
    print(f"\nVECTOR LAYERS: {len(all_layers)}")
    for i, ln in enumerate(all_layers):
        try:
            n_shapes = len(list(ln.shapes()))
        except Exception:
            n_shapes = -1
        print(f"  [{i}] name={ln.name()!r}  shapes={n_shapes}")

    if TARGET_LAYER:
        layer = find_layer(doc.rootNode(), TARGET_LAYER)
        if layer is None:
            print(f"\n!! TARGET_LAYER {TARGET_LAYER!r} NOT FOUND")
            print("   Layers present are listed above.  Aborting.")
            return
        target_layers = [layer]
    else:
        target_layers = all_layers
        if not target_layers:
            print("\nNo vector layers to inspect.")
            return

    for layer in target_layers:
        print(f"\n" + "=" * 72)
        print(f"LAYER: {layer.name()!r}")
        print("=" * 72)

        shapes = list(layer.shapes())
        print(f"total shapes: {len(shapes)}")

        printed = 0
        for i, sh in enumerate(shapes):
            if TARGET_INDEX is not None and i != TARGET_INDEX:
                continue
            try:
                svg = sh.toSvg()
            except Exception:
                svg = None
            is_text = svg is not None and '<text' in svg
            if not is_text:
                print(f"\n  [idx {i}] non-text shape")
                continue
            dump_shape(layer, i, sh, doc)
            printed += 1

        print(f"\nprinted {printed} text shape(s) out of {len(shapes)} "
              f"in this layer")

    print("\n" + "=" * 72)
    print("DONE")
    print("=" * 72)


main()
