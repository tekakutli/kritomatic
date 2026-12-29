"""
Scripter test: ink lines for Vector Layer 1 idx 1 (the broken shape).
Prints per-line heights and any line > 1.5× median, so you can see
whether line 4+5 is merged before the fix and split after.
"""
from krita import Krita
import math, re, html

app = Krita.instance()
doc = app.activeDocument()

TARGET_LAYER = "Vector Layer 1"
TARGET_INDEX = 1

def find_layer(node, name):
    if node.name() == name:
        return node
    for c in node.childNodes():
        r = find_layer(c, name)
        if r: return r
    return None

layer = find_layer(doc.rootNode(), TARGET_LAYER)
shape = list(layer.shapes())[TARGET_INDEX]
b = shape.boundingBox()
scale = doc.resolution() / 72.0

bx, by = b.x()*scale, b.y()*scale
bw, bh = b.width()*scale, b.height()*scale

PAD = 2
rx = max(0, int(math.floor(bx)) - PAD)
ry = max(0, int(math.floor(by)) - PAD)
rx2 = min(doc.width(), int(math.ceil(bx + bw)) + PAD)
ry2 = min(doc.height(), int(math.ceil(by + bh)) + PAD)
r_w, r_h = rx2 - rx, ry2 - ry

raw = layer.projectionPixelData(rx, ry, r_w, r_h)
pixels = bytes(raw) if raw else b""

ink = []
for yy in range(r_h):
    base = yy * r_w
    for xx in range(r_w):
        if pixels[(base + xx) * 4 + 3] > 0:
            ink.append((rx + xx + 0.5, ry + yy + 0.5))

print(f"shape bounds (doc px): x={bx:.1f}..{bx+bw:.1f}  y={by:.1f}..{by+bh:.1f}")
print(f"ink pixels: {len(ink)}")

# --- current _split_ink_into_lines behavior ---
ink_by_y = sorted(ink, key=lambda p: p[1])
ys = [p[1] for p in ink_by_y]
gaps = [ys[i + 1] - ys[i] for i in range(len(ys) - 1)]
largest = max(gaps) if gaps else 0
threshold = max(2.0, largest * 0.5)
print(f"\nlargest y-gap: {largest:.1f}   current threshold: {threshold:.1f}")

lines = []
cur = [ink_by_y[0]]
prev_y = ink_by_y[0][1]
for p in ink_by_y[1:]:
    if p[1] - prev_y > threshold:
        lines.append(cur); cur = [p]
    else:
        cur.append(p)
    prev_y = p[1]
lines.append(cur)

print(f"\nink lines after CURRENT split: {len(lines)}")
for i, ln in enumerate(lines):
    h = max(p[1] for p in ln) - min(p[1] for p in ln)
    y0 = min(p[1] for p in ln)
    y1 = max(p[1] for p in ln)
    x0 = min(p[0] for p in ln)
    x1 = max(p[0] for p in ln)
    flag = "  <-- TALL (>1.8x median)" if h > 70 else ""
    print(f"  line[{i}]: y={y0:.1f}..{y1:.1f}  h={h:.1f}  "
          f"x={x0:.1f}..{x1:.1f}{flag}")

heights = [max(p[1] for p in ln) - min(p[1] for p in ln) for ln in lines if ln]
if heights:
    hs = sorted(heights)
    median = hs[len(hs) // 2]
    print(f"\nmedian line height: {median:.1f}  "
          f"1.8x threshold: {median*1.8:.1f}")

# --- what the FIXED split would produce ---
print("\n--- Simulated fixed split ---")
def split_tall(line):
    if len(line) < 2:
        return [line]
    lby = sorted(line, key=lambda p: p[1])
    ysl = [p[1] for p in lby]
    best_g, best_i = 0.0, -1
    for i in range(len(ysl) - 1):
        g = ysl[i + 1] - ysl[i]
        if g > best_g:
            best_g, best_i = g, i
    if best_i < 0 or best_g < 3.0:
        return [line]
    sy = (ysl[best_i] + ysl[best_i + 1]) / 2
    top = [p for p in line if p[1] < sy]
    bot = [p for p in line if p[1] >= sy]
    if not top or not bot:
        return [line]
    return [top, bot]

fixed_lines = []
stack = list(lines)
med_thr = median * 1.8
while stack:
    cur = stack.pop(0)
    if not cur:
        continue
    h = max(p[1] for p in cur) - min(p[1] for p in cur)
    if h > med_thr:
        sub = split_tall(cur)
        if len(sub) == 1 and sub[0] is cur:
            fixed_lines.append(cur)
        else:
            stack = sub + stack
    else:
        fixed_lines.append(cur)

print(f"ink lines after FIXED split: {len(fixed_lines)}")
for i, ln in enumerate(fixed_lines):
    h = max(p[1] for p in ln) - min(p[1] for p in ln)
    print(f"  line[{i}]: h={h:.1f}")
