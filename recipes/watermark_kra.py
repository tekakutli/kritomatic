#!/usr/bin/env python3
"""
watermark_kra.py — Watermark an input .kra by creating a sibling
"clone" .kra and placing a watermark image on top.

The input .kra is never modified.  Instead:

    1. The input's canvas dimensions are read locally.
    2. A new, empty canvas of the same dimensions is created inside
       Krita (the "clone").
    3. The input's content is embedded into the clone (as a preserved
       group, or flattened to a layer — see SOURCE_EMBED_MODE).
    4. A watermark image is placed on top at a configurable anchor,
       size, and rotation.
    5. The clone is saved as a sibling .kra alongside the input.
    6. A whole-stack composite is forced so the saved state is
       visually current.

WATERMARK CONFIGURATION — SEE THE VARIABLES BLOCK
=================================================
The watermark's geometry is driven by the CONFIGURATION variables at
the top of this module.  The main knobs:

    WATERMARK_ROTATION         Rotation in degrees CW (0/90/180/270)
    WATERMARK_FLIP_HORIZONTAL  Mirror the watermark left↔right
    WATERMARK_FLIP_VERTICAL    Mirror the watermark top↔bottom

    WATERMARK_SIZE_MODE        "absolute" | "relative"
    WATERMARK_SIZE_REFERENCE   "width" | "height" | "longest" | "shortest"
    WATERMARK_SIZE_VALUE       pixels (absolute) or fraction (relative)

    WATERMARK_ANCHOR           one of nine anchor points
    WATERMARK_MARGIN_X/Y       pixels from the anchor's edges
    WATERMARK_OPACITY          0.0 (transparent) → 1.0 (opaque)

    SOURCE_EMBED_MODE          "kra_group" | "file_layer" | "baked_png"

The watermark is pre-processed locally with Pillow (rotate, flip,
opacity, resize) BEFORE it reaches Krita.  This keeps the daemon-side
pipeline simple and avoids relying on Krita's transform-mask behaviour
for rotations.  Pillow's transpose operations are exact for the 90°
multiples this script uses, so pixels are preserved.

WHY THE WATERMARK IS PRE-ROTATED LOCALLY
========================================
Krita's transform masks rotate in the mask's own coordinate system,
which makes the position of a rotated layer unintuitive to compute
from outside Krita (see captionize_krita.py's module docstring).  For
the source, we can accept that complexity because it lands at (0,0)
with no rotation — the identity transform is trivial.  For the
watermark, whose position depends on the anchor + margins + rotated
dimensions, doing the rotation locally is both simpler and more
reliable.

UNIT NOTE — POINTS vs PIXELS
============================
Unlike captionize_krita.py's vector-text labels (whose coordinates
are in SVG POINTS and need DPI scaling), the commands this script
issues — create_file_layer, embed_image_as_layer — take PIXEL
coordinates.  No DPI scaling is needed for the watermark's geometry.
DEFAULT_RESOLUTION is still passed to create_new_with_dimensions so
the clone matches the input's physical size at the usual 300 DPI.

PIPELINE — ONE BATCH
====================
Like the other scripts, the entire daemon-side pipeline is a single
batch:

    create the empty clone canvas
    embed the source (as group / file layer / baked layer)
    add the watermark layer
    save the clone
    force a fresh composite

The final `get_document_thumbnail` call performs a synchronous
whole-stack composite (doc.projection()), without going through the
daemon's deferred `refresh()` helper that drops its queue at
end-of-batch (FLUSH_ON_END=False in kritomatic_daemon/utils/refresh.py).
See captionize_krita.py's module docstring for the full explanation.
"""

import argparse
import shutil
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path


# --------------------------------------------------------------------------
#  Import bootstrap (mirrors captionize_krita.py / combine_kra_folder.py)
# --------------------------------------------------------------------------

_HERE = Path(__file__).resolve().parent
for _cand in (_HERE, _HERE / "src", _HERE.parent / "src"):
    if (_cand / "kritomatic").is_dir() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

try:
    from kritomatic.batch import BatchExecutor
    from kritomatic.client import KritaClient
except ImportError:
    print("Error: the 'kritomatic' Python package is not importable.")
    print("Install it with:  pipx install -e .    (from the repo root)")
    sys.exit(1)


# ==========================================================================
#  CONFIGURATION — edit these to change defaults.  CLI flags override
#  the path-related ones and the common geometry knobs; the remaining
#  values are pure script-level constants (edit here).
# ==========================================================================

# Input .kra.  CLI positional argument overrides.
INPUT_KRA = None

# Watermark image (PNG, JPG, etc. — a bitmap, not a .kra).  CLI
# positional argument overrides.
WATERMARK_IMAGE = None

# Suffix appended to the input stem for the output sibling file.
OUTPUT_SUFFIX = "_watermarked"

# ------------------------------------------------------------------ Watermark

# Rotation in degrees CLOCKWISE.  Common values: 0, 90, 180, 270.
# Non-multiples of 90 use Pillow's interpolated rotate (slightly
# lossy); multiples of 90 use exact transposes.
WATERMARK_ROTATION = 0

# Mirror the watermark before rotation.  Applied to the loaded image
# in that order: flip first, then rotate.
WATERMARK_FLIP_HORIZONTAL = False
WATERMARK_FLIP_VERTICAL = False

# Size mode:
#   "absolute"  — WATERMARK_SIZE_VALUE is in pixels
#   "relative"  — WATERMARK_SIZE_VALUE is a fraction of the canvas's
#                 reference dimension (see WATERMARK_SIZE_REFERENCE)
WATERMARK_SIZE_MODE = "relative"

# Reference dimension — determines both WHICH dimension of the
# watermark gets sized AND WHICH canvas dimension acts as the
# fraction reference in relative mode:
#   "width"    — watermark's width; reference is canvas width
#   "height"   — watermark's height; reference is canvas height
#   "longest"  — watermark's longer side; reference is max(canvas)
#   "shortest" — watermark's shorter side; reference is min(canvas)
WATERMARK_SIZE_REFERENCE = "width"

# Size value.  Units depend on WATERMARK_SIZE_MODE:
#   absolute → pixels (e.g. 200 = 200 px)
#   relative → fraction (e.g. 0.15 = 15% of reference dimension)
WATERMARK_SIZE_VALUE = 0.15

# Where the watermark sits on the canvas.  One of nine anchors:
#   "top_left",    "top_center",    "top_right"
#   "left_center", "center",        "right_center"
#   "bottom_left", "bottom_center", "bottom_right"
WATERMARK_ANCHOR = "bottom_right"

# Pixel margin from the anchor's edges.  For "top_*" the margin is
# from the top; for "bottom_*" it's from the bottom; for "*_left"
# from the left; for "*_right" from the right.  "center" ignores both.
WATERMARK_MARGIN_X = 40
WATERMARK_MARGIN_Y = 40

# 0.0 = invisible, 1.0 = opaque.  Values below 1.0 are baked into the
# watermark PNG's alpha channel BEFORE embedding, so the transparency
# is real and doesn't depend on Krita layer-blending semantics.
WATERMARK_OPACITY = 1.0

# ------------------------------------------------------------------ Source

# How the input .kra's content is embedded into the clone:
#   "kra_group"  — imported as a Krita group, preserving the input's
#                  layer structure.  Self-contained.  Default.
#   "file_layer" — flattened to PNG and referenced externally.  Small
#                  output but depends on the PNG staying alongside it.
#   "baked_png"  — flattened to PNG and baked into a paint layer.
#                  Self-contained but loses layer structure.
SOURCE_EMBED_MODE = "kra_group"

# DPI for the clone.  Pixel content is unaffected; relevant only if
# the .kra is later reopened at a physical size.
DEFAULT_RESOLUTION = 300

# ==========================================================================
#  /CONFIGURATION
# ==========================================================================


VALID_SIZE_MODES = ("absolute", "relative")
VALID_SIZE_REFERENCES = ("width", "height", "longest", "shortest")
VALID_ANCHORS = (
    "top_left", "top_center", "top_right",
    "left_center", "center", "right_center",
    "bottom_left", "bottom_center", "bottom_right",
)
VALID_SOURCE_MODES = ("kra_group", "file_layer", "baked_png")


# --------------------------------------------------------------------------
#  Local inspection (no daemon)
# --------------------------------------------------------------------------

def get_kra_dimensions(path):
    """Read width and height from a .kra's maindoc.xml.

    Mirrors the helper used in captionize_krita.py and
    combine_kra_folder.py.  Tolerant of both flat (root maindoc.xml)
    and single-directory-prefixed archive layouts.
    """
    with zipfile.ZipFile(path) as zf:
        main = next(
            (n for n in zf.namelist()
             if n.endswith("maindoc.xml") and "/" not in n),
            None,
        )
        if main is None:
            main = next(
                (n for n in zf.namelist() if n.endswith("maindoc.xml")),
                None,
            )
        if main is None:
            raise ValueError(f"No maindoc.xml found in {path}")
        with zf.open(main) as f:
            tree = ET.parse(f)
        for elem in tree.getroot().iter():
            if "width" in elem.attrib and "height" in elem.attrib:
                return int(elem.attrib["width"]), int(elem.attrib["height"])
    raise ValueError(f"Could not locate width/height in {path}")


def is_kra(path):
    return path.suffix.lower() == ".kra"


# --------------------------------------------------------------------------
#  Watermark geometry
# --------------------------------------------------------------------------

def validate_config():
    """Sanity-check the configuration before any work is done."""
    if WATERMARK_SIZE_MODE not in VALID_SIZE_MODES:
        print(f"Error: WATERMARK_SIZE_MODE = {WATERMARK_SIZE_MODE!r}, "
              f"must be one of {VALID_SIZE_MODES}.")
        sys.exit(1)
    if WATERMARK_SIZE_REFERENCE not in VALID_SIZE_REFERENCES:
        print(f"Error: WATERMARK_SIZE_REFERENCE = "
              f"{WATERMARK_SIZE_REFERENCE!r}, must be one of "
              f"{VALID_SIZE_REFERENCES}.")
        sys.exit(1)
    if WATERMARK_ANCHOR not in VALID_ANCHORS:
        print(f"Error: WATERMARK_ANCHOR = {WATERMARK_ANCHOR!r}, "
              f"must be one of {VALID_ANCHORS}.")
        sys.exit(1)
    if SOURCE_EMBED_MODE not in VALID_SOURCE_MODES:
        print(f"Error: SOURCE_EMBED_MODE = {SOURCE_EMBED_MODE!r}, "
              f"must be one of {VALID_SOURCE_MODES}.")
        sys.exit(1)
    if not (0.0 <= WATERMARK_OPACITY <= 1.0):
        print(f"Error: WATERMARK_OPACITY = {WATERMARK_OPACITY}, "
              f"must be between 0.0 and 1.0.")
        sys.exit(1)
    if WATERMARK_SIZE_VALUE <= 0:
        print(f"Error: WATERMARK_SIZE_VALUE = {WATERMARK_SIZE_VALUE}, "
              f"must be positive.")
        sys.exit(1)


def _scale_factor(img_w, img_h, canvas_w, canvas_h):
    """Uniform scale factor to apply to the watermark, per the config.

    WATERMARK_SIZE_REFERENCE determines both WHICH dimension of the
    image is sized and WHICH canvas dimension supplies the "relative"
    base.  WATERMARK_SIZE_MODE determines whether the value is pixels
    or a fraction.  The returned factor is uniform, so the watermark
    keeps its aspect ratio.
    """
    if WATERMARK_SIZE_REFERENCE == "width":
        img_ref, canvas_ref = img_w, canvas_w
    elif WATERMARK_SIZE_REFERENCE == "height":
        img_ref, canvas_ref = img_h, canvas_h
    elif WATERMARK_SIZE_REFERENCE == "longest":
        img_ref, canvas_ref = max(img_w, img_h), max(canvas_w, canvas_h)
    else:  # "shortest"
        img_ref, canvas_ref = min(img_w, img_h), min(canvas_w, canvas_h)

    if img_ref <= 0:
        return 1.0

    if WATERMARK_SIZE_MODE == "absolute":
        target = float(WATERMARK_SIZE_VALUE)
    else:
        target = canvas_ref * float(WATERMARK_SIZE_VALUE)

    return target / img_ref


def _compute_position(canvas_w, canvas_h, wm_w, wm_h):
    """Top-left position of the watermark given anchor + margins."""
    a = WATERMARK_ANCHOR
    mx, my = WATERMARK_MARGIN_X, WATERMARK_MARGIN_Y
    if a == "top_left":
        return mx, my
    if a == "top_center":
        return (canvas_w - wm_w) // 2, my
    if a == "top_right":
        return canvas_w - wm_w - mx, my
    if a == "left_center":
        return mx, (canvas_h - wm_h) // 2
    if a == "center":
        return (canvas_w - wm_w) // 2, (canvas_h - wm_h) // 2
    if a == "right_center":
        return canvas_w - wm_w - mx, (canvas_h - wm_h) // 2
    if a == "bottom_left":
        return mx, canvas_h - wm_h - my
    if a == "bottom_center":
        return (canvas_w - wm_w) // 2, canvas_h - wm_h - my
    if a == "bottom_right":
        return canvas_w - wm_w - mx, canvas_h - wm_h - my
    raise ValueError(f"Unknown anchor: {a!r}")


def prepare_watermark(src_path, out_png_path, canvas_w, canvas_h):
    """Load, transform, size, and save the watermark as a PNG.

    Applies, in order: flip (horizontal then vertical), rotate, alpha
    opacity, resize.  Returns (x, y, w, h) — the watermark's final
    position and size in canvas coordinates.
    """
    from PIL import Image

    try:
        im = Image.open(src_path).convert("RGBA")
    except Exception as e:
        print(f"Error: could not open watermark image {src_path}: {e}")
        sys.exit(1)

    if WATERMARK_FLIP_HORIZONTAL:
        im = im.transpose(Image.FLIP_LEFT_RIGHT)
    if WATERMARK_FLIP_VERTICAL:
        im = im.transpose(Image.FLIP_TOP_BOTTOM)

    # Rotation.  Use exact transposes for the 90° multiples so pixels
    # are preserved; fall back to Pillow's interpolated rotate for
    # arbitrary angles.  WATERMARK_ROTATION is CW; Pillow's ROTATE_*
    # constants are CCW.
    rot = WATERMARK_ROTATION % 360
    if rot == 0:
        pass
    elif rot == 90.0:
        im = im.transpose(Image.ROTATE_270)   # PIL ROTATE_270 = CW 90
    elif rot == 180.0:
        im = im.transpose(Image.ROTATE_180)
    elif rot == 270.0:
        im = im.transpose(Image.ROTATE_90)    # PIL ROTATE_90  = CW 270
    else:
        im = im.rotate(-rot, expand=True)

    # Bake opacity into the alpha channel.
    if WATERMARK_OPACITY < 1.0:
        r, g, b, a = im.split()
        a = a.point(lambda p: round(p * WATERMARK_OPACITY))
        im = Image.merge("RGBA", (r, g, b, a))

    # Size.
    iw, ih = im.size
    scale = _scale_factor(iw, ih, canvas_w, canvas_h)
    wm_w = max(1, int(round(iw * scale)))
    wm_h = max(1, int(round(ih * scale)))
    if (wm_w, wm_h) != (iw, ih):
        im = im.resize((wm_w, wm_h), Image.LANCZOS)

    im.save(out_png_path, "PNG")

    x, y = _compute_position(canvas_w, canvas_h, wm_w, wm_h)
    return x, y, wm_w, wm_h


# --------------------------------------------------------------------------
#  Batch execution (identical pattern to the reference scripts)
# --------------------------------------------------------------------------

def run_batch(bundle, label):
    print(f"\n── {label} ──────────────────────────────────────")
    print(f"   {len(bundle['commands'])} command(s) in one batch")
    executor = BatchExecutor()
    try:
        results = executor.execute(bundle)
    finally:
        executor.close()

    failed = [r for r in results if r["status"] == "error"]
    for r in results:
        icon = "✓" if r["status"] == "success" else "✗"
        print(f"  {icon} {r['command']}: {r['message']}")
    if failed:
        raise RuntimeError(
            f"{len(failed)} command(s) failed in {label}: "
            + "; ".join(f"{r['command']} -> {r['message']}" for r in failed)
        )
    return results


# --------------------------------------------------------------------------
#  Command builder — the whole pipeline as one batch
# --------------------------------------------------------------------------

def build_commands(src_w, src_h, src_kra_path, watermark_png,
                   wm_x, wm_y, wm_w, wm_h, out_path):
    """Assemble the single-batch pipeline.

    Pipeline (in order):
        create_new_with_dimensions   -- the empty clone canvas
        [source embed]               -- group / file layer / baked layer
        embed_image_as_layer         -- the watermark on top
        save_document                -- the sibling output
        get_document_thumbnail       -- force whole-stack composite

    Krita's layer-add commands append to the top of the stack, so
    creating the source first and the watermark second leaves the
    watermark above the source — which is what a watermark is for.
    """
    doc_name = f"Watermarked {out_path.stem}"
    cmds = [{
        "type": "create_new_with_dimensions",
        "name": doc_name,
        "width": src_w,
        "height": src_h,
        "resolution": DEFAULT_RESOLUTION,
    }]

    # ---- Source
    if SOURCE_EMBED_MODE == "kra_group":
        cmds.append({
            "type": "import_kra_as_group",
            "name": "source",
            "file_path": str(src_kra_path),
        })
        # Identity transform, explicitly applied.  The source's canvas
        # matches the clone's, so no scale or translate is needed —
        # the mask is a safeguard against any daemon-side import
        # offset, and mirrors the pattern in captionize_krita.py's
        # kra_group mode.
        cmds.append({
            "type": "create_transform_mask",
            "layer_name": "source",
            "mask_name": "source_transform",
        })
        cmds.append({
            "type": "transform_mask",
            "mask_name": "source_transform",
            "scale_x": 1.0,
            "scale_y": 1.0,
            "translate_x": 0,
            "translate_y": 0,
        })
    else:
        src_png = src_kra_path.parent / (src_kra_path.stem + "_flat.png")
        cmds.append({
            "type": "export_file_to_image",
            "input_path": str(src_kra_path),
            "output_path": str(src_png),
        })
        if SOURCE_EMBED_MODE == "baked_png":
            cmds.append({
                "type": "embed_image_as_layer",
                "name": "source",
                "file_path": str(src_png),
                "width": src_w,
                "height": src_h,
                "x": 0,
                "y": 0,
            })
        else:  # file_layer
            cmds.append({
                "type": "create_file_layer",
                "name": "source",
                "file_path": str(src_png),
                "width": src_w,
                "height": src_h,
                "x": 0,
                "y": 0,
            })

    # ---- Watermark
    # The watermark PNG is pre-sized locally, so the embed is a 1:1
    # placement.  embed_image_as_layer bakes the pixels into the
    # document, keeping the output .kra self-contained.
    cmds.append({
        "type": "embed_image_as_layer",
        "name": "watermark",
        "file_path": str(watermark_png),
        "width": wm_w,
        "height": wm_h,
        "x": wm_x,
        "y": wm_y,
    })

    cmds.append({
        "type": "save_document",
        "file_path": str(out_path),
    })

    # Force composite — see module docstring, PIPELINE — ONE BATCH.
    cmds.append({
        "type": "get_document_thumbnail",
        "max_size": 1,
    })

    return cmds


# --------------------------------------------------------------------------
#  CLI
# --------------------------------------------------------------------------

def parse_args():
    p = argparse.ArgumentParser(
        prog="watermark_kra.py",
        description=(
            "Watermark an input .kra by creating a sibling clone .kra "
            "with the same canvas and a watermark image placed on top. "
            "Watermark geometry is controlled by script-level variables "
            "(see the CONFIGURATION block in the source)."
        ),
    )
    p.add_argument("input", nargs="?", default=None,
                   help="Input .kra file.  Falls back to INPUT_KRA.")
    p.add_argument("watermark", nargs="?", default=None,
                   help="Watermark image (PNG/JPG).  Falls back to "
                        "WATERMARK_IMAGE.")
    p.add_argument("-o", "--output", default=None,
                   help=f"Output .kra path "
                        f"(default: <input>{OUTPUT_SUFFIX}.kra).")
    # Convenience CLI overrides for the most common geometry knobs.
    # The script-level variables remain authoritative when these are
    # not passed.
    p.add_argument("--rotation", type=float, default=None,
                   help="Override WATERMARK_ROTATION (degrees CW).")
    p.add_argument("--anchor", default=None,
                   help="Override WATERMARK_ANCHOR.")
    p.add_argument("--size-mode", default=None,
                   choices=VALID_SIZE_MODES,
                   help="Override WATERMARK_SIZE_MODE.")
    p.add_argument("--size-reference", default=None,
                   choices=VALID_SIZE_REFERENCES,
                   help="Override WATERMARK_SIZE_REFERENCE.")
    p.add_argument("--size-value", type=float, default=None,
                   help="Override WATERMARK_SIZE_VALUE.")
    p.add_argument("--margin-x", type=int, default=None,
                   help="Override WATERMARK_MARGIN_X (px).")
    p.add_argument("--margin-y", type=int, default=None,
                   help="Override WATERMARK_MARGIN_Y (px).")
    p.add_argument("--opacity", type=float, default=None,
                   help="Override WATERMARK_OPACITY (0.0–1.0).")
    return p.parse_args()


def apply_cli_overrides(args):
    """Apply CLI overrides to the module-level config variables."""
    global WATERMARK_ROTATION, WATERMARK_ANCHOR, WATERMARK_SIZE_MODE
    global WATERMARK_SIZE_REFERENCE, WATERMARK_SIZE_VALUE
    global WATERMARK_MARGIN_X, WATERMARK_MARGIN_Y, WATERMARK_OPACITY

    if args.rotation is not None:
        WATERMARK_ROTATION = args.rotation
    if args.anchor is not None:
        WATERMARK_ANCHOR = args.anchor
    if args.size_mode is not None:
        WATERMARK_SIZE_MODE = args.size_mode
    if args.size_reference is not None:
        WATERMARK_SIZE_REFERENCE = args.size_reference
    if args.size_value is not None:
        WATERMARK_SIZE_VALUE = args.size_value
    if args.margin_x is not None:
        WATERMARK_MARGIN_X = args.margin_x
    if args.margin_y is not None:
        WATERMARK_MARGIN_Y = args.margin_y
    if args.opacity is not None:
        WATERMARK_OPACITY = args.opacity


def resolve_paths(args):
    in_str = args.input if args.input is not None else INPUT_KRA
    if in_str is None:
        print("Error: no input .kra given.")
        print("  Pass one on the command line, or set INPUT_KRA.")
        sys.exit(1)

    in_path = Path(in_str).expanduser().resolve()
    if not in_path.is_file():
        print(f"Error: input not found: {in_path}")
        sys.exit(1)
    if not is_kra(in_path):
        print(f"Error: input must be a .kra file: {in_path}")
        sys.exit(1)

    wm_str = args.watermark if args.watermark is not None else WATERMARK_IMAGE
    if wm_str is None:
        print("Error: no watermark image given.")
        print("  Pass one on the command line, or set WATERMARK_IMAGE.")
        sys.exit(1)

    wm_path = Path(wm_str).expanduser().resolve()
    if not wm_path.is_file():
        print(f"Error: watermark image not found: {wm_path}")
        sys.exit(1)
    if is_kra(wm_path):
        print(f"Error: watermark must be a bitmap (PNG/JPG), not a .kra: "
              f"{wm_path}")
        sys.exit(1)

    if args.output:
        out_path = Path(args.output).expanduser().resolve()
    else:
        out_path = in_path.with_name(f"{in_path.stem}{OUTPUT_SUFFIX}.kra")
    if out_path.suffix.lower() != ".kra":
        out_path = out_path.with_suffix(".kra")

    if out_path == in_path:
        print("Error: output path would overwrite the input. "
              "Choose a different -o/--output.")
        sys.exit(1)

    return in_path, wm_path, out_path


def main():
    args = parse_args()
    apply_cli_overrides(args)
    validate_config()

    in_path, wm_path, out_path = resolve_paths(args)

    # ---- Local work: dimensions, watermark prep -----------------------
    src_w, src_h = get_kra_dimensions(in_path)
    print(f"Input:  {in_path.name}  ({src_w} x {src_h})")

    assets_dir = out_path.parent / f".{out_path.stem}_assets"
    assets_dir.mkdir(exist_ok=True)

    # Work on a copy so the user's input file is never touched.  The
    # daemon reads from the copy (in the batch below) — or, if
    # SOURCE_EMBED_MODE needs it flattened, from the copy's PNG.
    src_kra_copy = assets_dir / "source.kra"
    shutil.copyfile(in_path, src_kra_copy)

    watermark_png = assets_dir / "watermark.png"
    wm_x, wm_y, wm_w, wm_h = prepare_watermark(
        wm_path, watermark_png, src_w, src_h,
    )
    print(f"Watermark: {wm_path.name}  "
          f"-> {wm_w} x {wm_h} at ({wm_x}, {wm_y})")
    print(f"  rotation={WATERMARK_ROTATION}°  "
          f"anchor={WATERMARK_ANCHOR}  "
          f"mode={WATERMARK_SIZE_MODE} "
          f"({WATERMARK_SIZE_REFERENCE}={WATERMARK_SIZE_VALUE})")
    print(f"  opacity={WATERMARK_OPACITY}  "
          f"margins=({WATERMARK_MARGIN_X},{WATERMARK_MARGIN_Y})")

    # Sanity: warn if the watermark extends beyond the canvas.
    if wm_x < 0 or wm_y < 0 or wm_x + wm_w > src_w or wm_y + wm_h > src_h:
        print(f"  ⚠ Watermark extends outside the canvas "
              f"({wm_x}..{wm_x + wm_w} × {wm_y}..{wm_y + wm_h} "
              f"vs. 0..{src_w} × 0..{src_h})")

    # ---- Reach the daemon --------------------------------------------
    probe = KritaClient()
    if not probe.connect():
        print(f"Error: cannot reach the Kritomatic daemon at "
              f"{probe.host}:{probe.port}.")
        print("Make sure Krita is running and the Kritomatic Daemon plugin "
              "is enabled.")
        sys.exit(1)
    probe.close()

    # ---- Build and run the single-batch pipeline ---------------------
    commands = build_commands(
        src_w, src_h, src_kra_copy, watermark_png,
        wm_x, wm_y, wm_w, wm_h, out_path,
    )
    bundle = {"id": "watermark", "commands": commands}
    try:
        run_batch(bundle, "watermark (single batch)")
    except RuntimeError as e:
        print(f"\n✗ {e}")
        sys.exit(1)

    # ---- Report -----------------------------------------------------
    print()
    print("=" * 60)
    print("Watermarked clone saved")
    print("=" * 60)
    print(f"  Input:     {in_path}")
    print(f"  Output:    {out_path}  ({src_w} x {src_h})")
    print(f"  Watermark: {wm_path.name}")
    print(f"    placement: {wm_w} x {wm_h} at ({wm_x}, {wm_y})")
    print(f"    rotation:  {WATERMARK_ROTATION}° CW")
    print(f"    anchor:    {WATERMARK_ANCHOR}  "
          f"margins=({WATERMARK_MARGIN_X},{WATERMARK_MARGIN_Y}) px")
    print(f"    size:      {WATERMARK_SIZE_MODE} "
          f"({WATERMARK_SIZE_REFERENCE}={WATERMARK_SIZE_VALUE})")
    print(f"    opacity:   {WATERMARK_OPACITY}")
    print(f"  Source embed: {SOURCE_EMBED_MODE}")
    if SOURCE_EMBED_MODE == "file_layer":
        print(f"  Assets:    {assets_dir}/  "
              f"(external reference — keep alongside the .kra)")
    else:
        print(f"  Assets:    {assets_dir}/  "
              f"(can be deleted after this run)")
    print("=" * 60)


if __name__ == "__main__":
    main()
