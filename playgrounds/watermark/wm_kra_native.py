"""
wm_kra_native.py — self-contained .kra manipulation for the watermark
playground.

Reimplements the pieces of the old watermark_kra.py script that the
playground needs, so the playground doesn't have to import that script.

WHAT IT PROVIDES
================
    get_kra_dimensions(path)                read width/height from maindoc.xml
    normalize_rotation(rot)                  snap to 0/90/180/270
    compute_wm_size(img_w, img_h, canvas_w, canvas_h, cfg)
                                            final watermark dims
    prepare_watermark(src, out_png, cw, ch, cfg)
                                            flip+rotate+opacity+resize
    compute_position(canvas_w, canvas_h, wm_w, wm_h, cfg)
                                            top-left from anchor+margins
    build_kra_commands(...)                 batch that embeds a .kra source
    build_empty_commands(...)               batch for an image source
    run_batch(bundle, label)                send batch via BatchExecutor

DIFFERENCES FROM watermark_kra.py
=================================
    · Rotation is limited to 0/90/180/270.
    · Size reference is computed from PRE-rotation dims.
    · Placement uses anchor + margins with margin unit selected by
      cfg.marginMode:

          "absolute"  — pixels from the anchor's edge
          "percent"   — fraction (0..1) of AVAILABLE TRAVEL along the
                        axis.  Travel = (W - wmW) for horizontal,
                        (H - wmH) for vertical.  0 = flush at anchor,
                        0.5 = centered, 1 = flush at opposite edge.
                        The watermark is always fully contained.
                        Industry-standard semantics (CSS
                        background-position, object-position, Figma
                        constraints).

      `compute_position` interprets accordingly.  The result matches
      the JS-side `computePosition` in wm_core.js — preview and
      generated .kra agree.
    · Config is passed as a dict (`cfg`), not via module globals.

COMPOSITE ORDERING — WHY save_document CARRIES force_refresh=True
=================================================================
`embed_image_as_layer` adds the watermark layer and writes its pixels
via `setPixelData`.  Inside a batch the daemon's `refresh()` helper is
deferred (FLUSH_ON_END=False in kritomatic_daemon/utils/refresh.py),
so no synchronous composite runs between the layer creation and
`save_document`.

`save_document` calls `doc.saveAs(file_path)`.  Krita's .kra writer
serializes each layer's pixel data **and** writes a `mergedimage.png`
— a cached whole-stack composite — into the archive.  That composite
is written from the document's projection cache.  If the cache is
stale, the saved .kra has correct layer data but a stale mergedimage,
and on reopen Krita shows the layer as invisible until toggled.

The fix is `save_document --force_refresh` in the daemon's document
handler — mirrors the working pattern from
`paste_document_transform_as_layer`: batchmode off briefly,
refreshProjection() twice with a 50ms sleep, restore batchmode.
After that the projection cache is fresh, and saveAs writes a
mergedimage.png that reflects the full layer stack.

`embed_image_as_layer` was also updated to explicitly call
`setVisible(True)` — belt-and-suspenders against a Krita build that
returns a hidden node from createNode.

KRITOMATIC IMPORT
=================
`BatchExecutor` from `kritomatic.batch` is required to reach the daemon.
The import is lazy — attempted on first `run_batch` call, with a
fallback that appends common repo locations to `sys.path`.
"""

import math
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path


# --------------------------------------------------------------------------
#  BatchExecutor lazy import
# --------------------------------------------------------------------------

_batch_executor_cls = None


def _get_batch_executor():
    global _batch_executor_cls
    if _batch_executor_cls is not None:
        return _batch_executor_cls

    try:
        from kritomatic.batch import BatchExecutor
        _batch_executor_cls = BatchExecutor
        return _batch_executor_cls
    except ImportError:
        pass

    here = Path(__file__).resolve().parent
    candidates = [
        here,
        here / "src",
        here.parent / "src",
        here.parent.parent,
        here.parent.parent / "src",
    ]
    for cand in candidates:
        if (cand / "kritomatic").is_dir():
            if str(cand) not in sys.path:
                sys.path.insert(0, str(cand))
            try:
                from kritomatic.batch import BatchExecutor
                _batch_executor_cls = BatchExecutor
                return _batch_executor_cls
            except ImportError:
                continue

    raise RuntimeError(
        "kritomatic.batch.BatchExecutor is not importable.  The daemon "
        "client library must be on sys.path for the playground to talk to "
        "Krita."
    )


# --------------------------------------------------------------------------
#  KRA inspection
# --------------------------------------------------------------------------

def get_kra_dimensions(path):
    """Read width and height from a .kra's maindoc.xml."""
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


# --------------------------------------------------------------------------
#  Rotation + size helpers
# --------------------------------------------------------------------------

def normalize_rotation(rot):
    """Snap any angle to the nearest cardinal (0/90/180/270)."""
    try:
        r = float(rot)
    except (TypeError, ValueError):
        return 0
    if not math.isfinite(r):
        return 0
    r = r % 360
    idx = int(round(r / 90)) % 4
    return idx * 90


def _isfinite(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return False
    return math.isfinite(f)


def compute_wm_size(img_w, img_h, canvas_w, canvas_h, cfg):
    """Compute final watermark dims (post-rotation, post-scale).

    `img_w, img_h` are the ORIGINAL (pre-rotation) image dims.  Size
    reference is taken from these so a 90° rotation swaps width↔height
    without changing the effective scale factor.
    """
    rot = normalize_rotation(cfg.get("rotation", 0))

    ref = str(cfg.get("sizeReference", "width"))
    if ref == "width":
        img_ref, canvas_ref = img_w, canvas_w
    elif ref == "height":
        img_ref, canvas_ref = img_h, canvas_h
    elif ref == "longest":
        img_ref = max(img_w, img_h)
        canvas_ref = max(canvas_w, canvas_h)
    else:
        img_ref = min(img_w, img_h)
        canvas_ref = min(canvas_w, canvas_h)

    if img_ref <= 0 or canvas_ref <= 0:
        return None, None

    mode = str(cfg.get("sizeMode", "relative"))
    try:
        val = float(cfg.get("sizeValue", 0.15))
    except (TypeError, ValueError):
        val = 0.15
    if not math.isfinite(val) or val <= 0:
        return None, None

    target = val if mode == "absolute" else canvas_ref * val
    scale = target / img_ref
    if not _isfinite(scale) or scale <= 0:
        return None, None

    if rot in (90, 270):
        rw, rh = img_h, img_w
    else:
        rw, rh = img_w, img_h

    wm_w = max(1, int(round(rw * scale)))
    wm_h = max(1, int(round(rh * scale)))
    return wm_w, wm_h


# --------------------------------------------------------------------------
#  Watermark image preparation (Pillow)
# --------------------------------------------------------------------------

def prepare_watermark(src_path, out_png_path, canvas_w, canvas_h, cfg):
    """Load, transform, size, save the watermark as a PNG.

    Returns (wm_w, wm_h).
    """
    from PIL import Image

    try:
        im = Image.open(src_path).convert("RGBA")
    except Exception as e:
        raise ValueError(f"could not open watermark image {src_path}: {e}")

    orig_w, orig_h = im.size

    if cfg.get("flipH"):
        im = im.transpose(Image.FLIP_LEFT_RIGHT)
    if cfg.get("flipV"):
        im = im.transpose(Image.FLIP_TOP_BOTTOM)

    rot = normalize_rotation(cfg.get("rotation", 0))
    if rot == 90:
        im = im.transpose(Image.ROTATE_270)
    elif rot == 180:
        im = im.transpose(Image.ROTATE_180)
    elif rot == 270:
        im = im.transpose(Image.ROTATE_90)

    try:
        opacity_pct = float(cfg.get("opacity", 100))
    except (TypeError, ValueError):
        opacity_pct = 100.0
    opacity = max(0.0, min(100.0, opacity_pct)) / 100.0
    if opacity < 1.0:
        r, g, b, a = im.split()
        a = a.point(lambda p: int(round(p * opacity)))
        im = Image.merge("RGBA", (r, g, b, a))

    wm_w, wm_h = compute_wm_size(orig_w, orig_h, canvas_w, canvas_h, cfg)
    if wm_w is None or wm_h is None:
        raise ValueError("compute_wm_size failed (bad sizeValue?)")

    if (wm_w, wm_h) != im.size:
        im = im.resize((wm_w, wm_h), Image.LANCZOS)

    im.save(out_png_path, "PNG")
    return wm_w, wm_h


def compute_position(canvas_w, canvas_h, wm_w, wm_h, cfg):
    """Top-left (x, y) of the watermark given cfg.anchor + margins.

    Mirrors the JS-side `computePosition` in wm_core.js exactly.
    Margins are interpreted per `cfg.marginMode`:

        "absolute" — mx, my are pixel distances from the anchor
        "percent"  — mx, my are fractions (0..1) of AVAILABLE TRAVEL
                     along the axis.  Travel = (W - wmW) for marginX,
                     (H - wmH) for marginY.  0 = flush at anchor,
                     0.5 = centered, 1 = flush at opposite edge.
                     The watermark is always fully contained.

    Anchor placement semantics:

        anchor = "top_left"     → x = mx,                y = my
        anchor = "top_right"    → x = W - wmW - mx,      y = my
        anchor = "bottom_right" → x = W - wmW - mx,      y = H - wmH - my
        anchor = "center"       → margins ignored (auto-center)

    Returns integer (x, y).  Out-of-range anchors default to
    "bottom_right".
    """
    anchor = str(cfg.get("anchor", "bottom_right"))
    margin_mode = str(cfg.get("marginMode", "absolute"))

    try:
        mx = float(cfg.get("marginX", 40))
    except (TypeError, ValueError):
        mx = 40.0
    try:
        my = float(cfg.get("marginY", 40))
    except (TypeError, ValueError):
        my = 40.0

    # Interpret margins per mode.  Percent is a fraction of available
    # travel (canvas minus watermark), industry-standard semantics for
    # percentage-based positioning.  0..1 stays fully contained.
    if margin_mode == "percent":
        travel_x = max(0.0, canvas_w - wm_w)
        travel_y = max(0.0, canvas_h - wm_h)
        mx = mx * travel_x
        my = my * travel_y

    if anchor == "top_left":
        return int(round(mx)), int(round(my))
    if anchor == "top_center":
        return int(round((canvas_w - wm_w) / 2)), int(round(my))
    if anchor == "top_right":
        return int(round(canvas_w - wm_w - mx)), int(round(my))
    if anchor == "left_center":
        return int(round(mx)), int(round((canvas_h - wm_h) / 2))
    if anchor == "center":
        return (
            int(round((canvas_w - wm_w) / 2)),
            int(round((canvas_h - wm_h) / 2)),
        )
    if anchor == "right_center":
        return (
            int(round(canvas_w - wm_w - mx)),
            int(round((canvas_h - wm_h) / 2)),
        )
    if anchor == "bottom_left":
        return int(round(mx)), int(round(canvas_h - wm_h - my))
    if anchor == "bottom_center":
        return (
            int(round((canvas_w - wm_w) / 2)),
            int(round(canvas_h - wm_h - my)),
        )
    # default: bottom_right
    return (
        int(round(canvas_w - wm_w - mx)),
        int(round(canvas_h - wm_h - my)),
    )


# --------------------------------------------------------------------------
#  Command builders
# --------------------------------------------------------------------------

DEFAULT_RESOLUTION = 300
VALID_EMBED_MODES = ("kra_group", "file_layer", "baked_png")


def _create_canvas_cmd(name, width, height):
    return {
        "type": "create_new_with_dimensions",
        "name": name,
        "width": int(width),
        "height": int(height),
        "resolution": DEFAULT_RESOLUTION,
    }


def _embed_watermark_cmd(wm_png, wm_x, wm_y, wm_w, wm_h):
    return {
        "type": "embed_image_as_layer",
        "name": "watermark",
        "file_path": str(wm_png),
        "width": int(wm_w),
        "height": int(wm_h),
        "x": int(wm_x),
        "y": int(wm_y),
    }


def _save_and_composite_cmds(out_path):
    """Save + post-save composite, with forced projection refresh.

    `save_document --force_refresh` is what fixes the invisible-
    watermark bug: it forces a synchronous whole-stack composite
    immediately before saveAs so the mergedimage.png written into the
    .kra reflects the current layer stack.

    A `get_document_thumbnail` after save keeps in-memory document
    state consistent for any subsequent batch operation.
    """
    return [
        {
            "type": "save_document",
            "file_path": str(out_path),
            "force_refresh": True,
        },
        {
            "type": "get_document_thumbnail",
            "max_size": 1,
        },
    ]


def build_kra_commands(src_w, src_h, src_kra_path, wm_png,
                       wm_x, wm_y, wm_w, wm_h, out_path, cfg):
    """Assemble the batch for a .kra source.

    Pipeline: create clone canvas → embed source (per sourceEmbedMode)
    → embed watermark on top → save (force_refresh) → post-save
    composite.
    """
    embed_mode = str(cfg.get("sourceEmbedMode", "kra_group"))
    if embed_mode not in VALID_EMBED_MODES:
        embed_mode = "kra_group"

    doc_name = f"Watermarked {Path(out_path).stem}"
    cmds = [_create_canvas_cmd(doc_name, src_w, src_h)]

    if embed_mode == "kra_group":
        cmds.append({
            "type": "import_kra_as_group",
            "name": "source",
            "file_path": str(src_kra_path),
        })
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
        src_png = (Path(src_kra_path).parent
                   / (Path(src_kra_path).stem + "_flat.png"))
        cmds.append({
            "type": "export_file_to_image",
            "input_path": str(src_kra_path),
            "output_path": str(src_png),
        })
        if embed_mode == "baked_png":
            cmds.append({
                "type": "embed_image_as_layer",
                "name": "source",
                "file_path": str(src_png),
                "width": int(src_w),
                "height": int(src_h),
                "x": 0,
                "y": 0,
            })
        else:  # file_layer
            cmds.append({
                "type": "create_file_layer",
                "name": "source",
                "file_path": str(src_png),
                "width": int(src_w),
                "height": int(src_h),
                "x": 0,
                "y": 0,
            })

    cmds.append(_embed_watermark_cmd(wm_png, wm_x, wm_y, wm_w, wm_h))
    cmds.extend(_save_and_composite_cmds(out_path))
    return cmds


def build_empty_commands(src_w, src_h, wm_png,
                         wm_x, wm_y, wm_w, wm_h, out_path):
    """Assemble the batch for an image source: empty .kra + watermark."""
    doc_name = f"Watermarked {Path(out_path).stem}"
    cmds = [_create_canvas_cmd(doc_name, src_w, src_h)]
    cmds.append(_embed_watermark_cmd(wm_png, wm_x, wm_y, wm_w, wm_h))
    cmds.extend(_save_and_composite_cmds(out_path))
    return cmds


# --------------------------------------------------------------------------
#  Batch execution
# --------------------------------------------------------------------------

def run_batch(bundle, label="watermark"):
    """Send the batch to the daemon via BatchExecutor and return results."""
    BatchExecutor = _get_batch_executor()

    print(f"\n── {label} ──────────────────────────────────────", flush=True)
    print(f"   {len(bundle['commands'])} command(s) in one batch", flush=True)
    executor = BatchExecutor()
    try:
        results = executor.execute(bundle)
    finally:
        executor.close()

    failed = [r for r in results if r["status"] == "error"]
    for r in results:
        icon = "✓" if r["status"] == "success" else "✗"
        print(f"  {icon} {r['command']}: {r['message']}", flush=True)
    if failed:
        raise RuntimeError(
            f"{len(failed)} command(s) failed: "
            + "; ".join(f"{r['command']} -> {r['message']}" for r in failed)
        )
    return results