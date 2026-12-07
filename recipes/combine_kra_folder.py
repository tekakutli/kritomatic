#!/usr/bin/env python3
"""
combine_kra_folder.py — Combine every .kra in a subdirectory into a
single new .kra, each source as a layer.

Every interaction with Krita goes through the Kritomatic daemon.  The
script's local work is: enumerate the .kra inputs, read each one's
dimensions out of its maindoc.xml (so the combined canvas can be sized
before any daemon call), write intermediates to a sibling assets
folder, and hand the daemon batches that build the combined document.

INPUT DIRECTORY
===============
All `.kra` files in `--input` (default: `./input_kras/` next to this
script) are combined, in alphabetical order by filename.  Files that
are not `.kra` are ignored.

CANVAS SIZE
===========
The user-facing convention is that every input shares one canvas size.
For safety, the combined canvas is the MAX width × MAX height across
all sources — a too-small source is placed at the origin and padded by
the combined canvas; nothing is clipped.  All source layers are
placed at (0, 0).

STACK ORDER
===========
Sources are added in **sorted-filename order**, so the *last* file
alphabetically ends up at the top of the combined stack:

    a_background.kra   -> bottom
    b_midground.kra    -> middle
    c_foreground.kra   -> top

That matches how a user reads a numbered list — sort ascending,
expect the highest-numbered file on top.

EMPTY KRA FILES
===============
`EMPTY_KRA_FILES` (default: `[]`, overridable with `--empty-files`)
is a list of stems.  For each stem, an empty `.kra` is created in the
input directory at the combined canvas size, then goes through the
same pipeline as any other source.  Empty list = no extra files.

Naming: `.kra` extensions and any path components in a stem are
stripped before use, so both `"blank"` and `"blank.kra"` yield
`<input_dir>/blank.kra`.  A file that already exists under the target
name is overwritten — the user named it, they presumably want it
reset.

The empty `.kra`s are created *at the combined canvas size*, computed
from the existing sources.  If the input dir is empty and
`EMPTY_KRA_FILES` is the only source of content, `DEFAULT_EMPTY_SIZE`
is used.  This means new empties never inflate the combined canvas.

EMBED_MODE
==========
    "file_layer"  (default)
        Each source becomes a Krita *file layer* referencing a PNG in
        a sibling `.<stem>_assets/` folder next to the output .kra.
        Smallest combined .kra; the PNGs must stay alongside the .kra.

    "paint_layer"
        Each source's pixels are baked into a paint layer.  Output .kra
        is self-contained; no external assets.  The intermediate PNGs
        are still written (they're the transport), but can be deleted
        once the run completes.

BATCH SEQUENCE
==============
    Phase 0  create_new_with_dimensions × N      (only if EMPTY_KRA_FILES)
             save_document × N
             close_document × N
             -> produces the empty .kra files in the input dir

    Phase 1  export_file_to_image × N
             -> produces a PNG per source (including the empties)

    Phase 2  create_new_with_dimensions
             create_file_layer × N           (or create_paint_layer_from_image_b64)
             save_document
             get_document_thumbnail --max_size 1

The final `get_document_thumbnail` forces a synchronous whole-stack
composite.  The batch's `save_document` writes the in-memory node
tree correctly, but the daemon's `refresh()` helper defers composite
work during a batch and drops it at end-of-batch (`FLUSH_ON_END =
False` in `kritomatic_daemon/utils/refresh.py`), so without this last
command the canvas can show stale regions until the next incremental
repaint fires.  Same pattern captionize_krita.py uses.
"""

import argparse
import base64
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path


# --------------------------------------------------------------------------
#  Import bootstrap (mirrors captionize_krita.py)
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
#  CONFIGURATION — edit these to change defaults.  CLI flags override.
# ==========================================================================

# Input subdirectory (relative to this script) that holds the .kra
# files to combine.  A relative path is anchored to the script's
# directory; an absolute path is used verbatim.
INPUT_DIR_NAME = "input_kras"

# Output .kra path.  None = derive from the input dir:
# `<input-dir>_combined.kra` next to the input dir.
OUTPUT_PATH = None

# Name of the combined document inside Krita.
DOC_NAME = "Combined"

# "file_layer" | "paint_layer".  See the module docstring, EMBED_MODE.
EMBED_MODE = "file_layer"
VALID_EMBED_MODES = ("file_layer", "paint_layer")

# Stems of empty .kra files to create in the input dir before
# combining.  Empty list = no extra files.
EMPTY_KRA_FILES = [
    "texto",
]

# DPI of the combined document.  Pixel content is unaffected;
# relevant only when the .kra is later reopened at a physical size.
DEFAULT_RESOLUTION = 300

# Size used for empty .kra files when there are no existing inputs to
# derive a size from.
DEFAULT_EMPTY_SIZE = (1920, 1080)

# ==========================================================================
#  /CONFIGURATION
# ==========================================================================


# --------------------------------------------------------------------------
#  Local inspection (no daemon involved)
# --------------------------------------------------------------------------

def get_kra_dimensions(path):
    """Parse width and height out of a .kra's maindoc.xml.

    Same helper captionize_krita.py uses.  .kra is a zip; maindoc.xml
    sits at the archive root (or under a single directory prefix on
    some Krita versions).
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


def scan_inputs(input_dir):
    """Return the sorted list of .kra files under `input_dir`.

    Sorting is by filename (stem included) so a directory named
    `00_background.kra … 99_text.kra` produces the intuitive stack.
    """
    if not input_dir.is_dir():
        raise RuntimeError(f"Input directory not found: {input_dir}")
    kras = sorted(p for p in input_dir.glob("*.kra") if p.is_file())
    return kras


def sanitize_stem(stem):
    """Return a bare filename stem from a user-supplied string.

    `"foo"`          -> `"foo"`
    `"foo.kra"`      -> `"foo"`
    `"sub/foo.kra"`  -> `"foo"`   (input-dir confinement)
    `""` or `".kra"` -> fallback
    """
    p = Path(str(stem or "").strip())
    # Path.stem strips directories and the last extension.
    name = p.stem
    return name or "empty"


# --------------------------------------------------------------------------
#  Batch execution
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
#  Phase 0 — create empty .kra files (only if EMPTY_KRA_FILES)
# --------------------------------------------------------------------------

def build_empty_create_commands(stems, input_dir, width, height):
    """One create+save+close triple per empty file, all in one batch.

    `create_new_with_dimensions` leaves the doc open in Krita;
    `close_document` reaps it so the following export phase can
    re-open the same path fresh from disk.
    """
    commands = []
    for stem in stems:
        target = input_dir / f"{stem}.kra"
        commands.extend([
            {
                "type": "create_new_with_dimensions",
                "name": stem,
                "width": width,
                "height": height,
                "resolution": DEFAULT_RESOLUTION,
            },
            {
                "type": "save_document",
                "file_path": str(target),
            },
            {
                "type": "close_document",
            },
        ])
    return commands


# --------------------------------------------------------------------------
#  Phase 1 — export every .kra to an intermediate PNG
# --------------------------------------------------------------------------

def build_export_commands(sources, assets_dir):
    """One `export_file_to_image` per source, writing PNGs to
    `assets_dir`.  Filenames are the source stem; collisions are
    impossible because the input dir is flat and stems are unique
    within a directory."""
    commands = []
    for src in sources:
        png_path = assets_dir / f"{src['stem']}.png"
        src["png_path"] = png_path
        commands.append({
            "type": "export_file_to_image",
            "input_path": str(src["path"]),
            "output_path": str(png_path),
        })
    return commands


# --------------------------------------------------------------------------
#  Phase 2 — build the combined document
# --------------------------------------------------------------------------

def build_combine_commands(sources, out_path, doc_name, embed_mode):
    """Compose the batch that creates the combined document.

    Sources are added in **sorted-filename order** (the order they
    arrive in `sources`).  Krita's `addChildNode(new, None)` appends to
    the top of the stack, so the last-added source ends up at the top.
    """
    max_w = max((s["width"] for s in sources), default=DEFAULT_EMPTY_SIZE[0])
    max_h = max((s["height"] for s in sources), default=DEFAULT_EMPTY_SIZE[1])

    commands = [{
        "type": "create_new_with_dimensions",
        "name": doc_name,
        "width": max_w,
        "height": max_h,
        "resolution": DEFAULT_RESOLUTION,
    }]

    for src in sources:
        if embed_mode == "file_layer":
            commands.append({
                "type": "create_file_layer",
                "name": src["stem"],
                "file_path": str(src["png_path"]),
            })
        else:  # paint_layer
            try:
                img_b64 = base64.b64encode(
                    src["png_path"].read_bytes()
                ).decode("ascii")
            except OSError as e:
                raise RuntimeError(
                    f"Could not read intermediate PNG for "
                    f"{src['stem']!r}: {e}"
                )
            commands.append({
                "type": "create_paint_layer_from_image_b64",
                "name": src["stem"],
                "image_b64": img_b64,
            })

    commands.append({
        "type": "save_document",
        "file_path": str(out_path),
    })
    commands.append({
        "type": "get_document_thumbnail",
        "max_size": 1,
    })
    return commands, max_w, max_h


# --------------------------------------------------------------------------
#  CLI
# --------------------------------------------------------------------------

def parse_args():
    p = argparse.ArgumentParser(
        prog="combine_kra_folder.py",
        description="Combine every .kra in a subdirectory into one new "
                    ".kra, each source as a layer.  Optionally creates "
                    "empty .kra files in the same subdirectory first.",
    )
    p.add_argument(
        "-i", "--input", default=INPUT_DIR_NAME,
        help=(
            "Directory containing the input .kra files "
            f"(default: {INPUT_DIR_NAME!r}, resolved relative to this "
            "script)."
        ),
    )

    # Pre-compute the output help text outside the f-string: f-strings
    # must not span lines when part of the split is literal text
    # (Python 3.12+ treats the continued line as an f-expression, and
    # the closing '}' of the expression is then misread as a literal
    # brace — "f-string: single '}' is not allowed").
    output_default_desc = (
        OUTPUT_PATH
        if OUTPUT_PATH is not None
        else "derived from --input as <input-dir>_combined.kra"
    )
    p.add_argument(
        "-o", "--output", default=OUTPUT_PATH,
        help=f"Output .kra path.  Default: {output_default_desc}",
    )
    p.add_argument(
        "--name", default=DOC_NAME,
        help=(
            "Name for the combined document inside Krita "
            f"(default: {DOC_NAME!r})."
        ),
    )
    p.add_argument(
        "--embed", default=EMBED_MODE, choices=VALID_EMBED_MODES,
        help=(
            f"Layer type for embedded sources (default: {EMBED_MODE!r}). "
            "'file_layer' keeps PNGs as external references.  "
            "'paint_layer' bakes pixels in, producing a self-contained "
            ".kra."
        ),
    )
    p.add_argument(
        "--empty-files", default=None, dest="empty_files",
        help=(
            "Comma-separated stems of empty .kra files to create in "
            "the input directory before combining "
            f"(default: {EMPTY_KRA_FILES or 'none'}).  "
            "Example: --empty-files 'blank,sketch,trace'"
        ),
    )
    return p.parse_args()


def resolve_config(args):
    # Input dir: relative paths anchor to the script's directory so the
    # default `input_kras` works regardless of cwd.
    if Path(args.input).is_absolute():
        input_dir = Path(args.input).expanduser().resolve()
    else:
        input_dir = (_HERE / args.input).expanduser().resolve()

    # Output: relative paths anchor to the input dir's parent, which is
    # the natural home for the combined .kra next to its sources' folder.
    if args.output:
        out_path = Path(args.output).expanduser()
        if not out_path.is_absolute():
            out_path = (input_dir.parent / out_path).resolve()
        else:
            out_path = out_path.resolve()
    else:
        out_path = input_dir.with_name(f"{input_dir.name}_combined.kra")
    if out_path.suffix.lower() != ".kra":
        out_path = out_path.with_suffix(".kra")

    # Empty files: CLI overrides the constant when the flag is given.
    if args.empty_files is None:
        raw_stems = list(EMPTY_KRA_FILES)
    else:
        raw_stems = [s.strip() for s in args.empty_files.split(",")
                     if s.strip()]
    empty_stems = [sanitize_stem(s) for s in raw_stems]
    # Deduplicate while preserving order — two stems that sanitize to
    # the same value would otherwise silently overwrite each other.
    seen = set()
    deduped = []
    for s in empty_stems:
        if s not in seen:
            seen.add(s)
            deduped.append(s)
    empty_stems = deduped

    embed_mode = args.embed
    if embed_mode not in VALID_EMBED_MODES:
        print(f"Error: embed mode {embed_mode!r} invalid; "
              f"choose one of {VALID_EMBED_MODES}.")
        sys.exit(1)

    return input_dir, out_path, args.name, embed_mode, empty_stems


# --------------------------------------------------------------------------
#  Main
# --------------------------------------------------------------------------

def main():
    args = parse_args()
    input_dir, out_path, doc_name, embed_mode, empty_stems = \
        resolve_config(args)

    # ---- 1. Enumerate existing sources and read dimensions locally -----
    try:
        existing_kras = scan_inputs(input_dir)
    except RuntimeError as e:
        print(f"Error: {e}")
        sys.exit(1)

    if not existing_kras and not empty_stems:
        print(f"Error: no .kra files in {input_dir} and no "
              f"EMPTY_KRA_FILES / --empty-files specified.  "
              f"Nothing to combine.")
        sys.exit(1)

    print(f"Input directory: {input_dir}")
    print(f"Output file:     {out_path}")
    print(f"Embed mode:      {embed_mode}")
    if empty_stems:
        print(f"Empty .kra stems: {empty_stems}")
    else:
        print(f"Empty .kra stems: (none)")

    # Read the existing sources' dimensions before touching the daemon.
    # Their max is what sizes the new empty .kra files (so empties
    # never inflate the combined canvas).
    existing = []
    print(f"\nExisting .kra files ({len(existing_kras)}):")
    for kp in existing_kras:
        try:
            w, h = get_kra_dimensions(kp)
        except Exception as e:
            print(f"  ✗ {kp.name}: could not read dimensions: {e}")
            sys.exit(1)
        existing.append({
            "path":   kp,
            "stem":   kp.stem,
            "width":  w,
            "height": h,
        })
        print(f"  ✓ {kp.name}  ({w} x {h})")

    # Empty-file size: max of existing sources, or the fallback default
    # when the input dir was empty.
    if existing:
        empty_w = max(s["width"] for s in existing)
        empty_h = max(s["height"] for s in existing)
    else:
        empty_w, empty_h = DEFAULT_EMPTY_SIZE
    if existing:
        size_note = "(max of existing sources)"
    else:
        size_note = "(DEFAULT_EMPTY_SIZE; no existing inputs)"
    print(f"\nEmpty-file canvas: {empty_w} x {empty_h}  {size_note}")

    # ---- 2. Reach the daemon ------------------------------------------
    probe = KritaClient()
    if not probe.connect():
        print(f"Error: cannot reach the Kritomatic daemon at "
              f"{probe.host}:{probe.port}.")
        print("Make sure Krita is running and the Kritomatic Daemon plugin "
              "is enabled.")
        sys.exit(1)
    probe.close()

    # ---- 3. Phase 0 — create empty .kra files -------------------------
    if empty_stems:
        # Warn on overwrites before they happen.
        for stem in empty_stems:
            target = input_dir / f"{stem}.kra"
            if target.exists():
                print(f"  ⚠ Overwriting existing {target.name}")
        empty_bundle = {
            "id": "combine_prepare_empties",
            "commands": build_empty_create_commands(
                empty_stems, input_dir, empty_w, empty_h,
            ),
        }
        try:
            run_batch(empty_bundle, "phase 0 — create empty .kra files")
        except RuntimeError as e:
            print(f"\n✗ {e}")
            sys.exit(1)

        # Re-scan so the freshly written empties enter as normal sources.
        try:
            all_kras = scan_inputs(input_dir)
        except RuntimeError as e:
            print(f"Error after creating empties: {e}")
            sys.exit(1)
    else:
        all_kras = existing_kras

    # ---- 4. Collect the full source list ------------------------------
    sources = []
    for kp in all_kras:
        # Reuse the dimensions we already read for existing files; only
        # re-parse the freshly created empties (which we know are
        # empty_w × empty_h without reopening).
        prior = next((e for e in existing if e["path"] == kp), None)
        if prior is not None:
            sources.append(prior)
        else:
            # Freshly created empty — its dims are known from phase 0.
            sources.append({
                "path":   kp,
                "stem":   kp.stem,
                "width":  empty_w,
                "height": empty_h,
            })

    max_w = max(s["width"] for s in sources)
    max_h = max(s["height"] for s in sources)
    print(f"\nCombined canvas: {max_w} x {max_h}  "
          f"(MAX across all sources)")

    # ---- 5. Phase 1 — export .kra → PNG ------------------------------
    assets_dir = out_path.parent / f".{out_path.stem}_assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    print(f"Intermediates:   {assets_dir}/")

    export_bundle = {
        "id": "combine_export",
        "commands": build_export_commands(sources, assets_dir),
    }
    try:
        run_batch(export_bundle, "phase 1 — export .kra -> PNG")
    except RuntimeError as e:
        print(f"\n✗ {e}")
        sys.exit(1)

    # ---- 6. Phase 2 — build the combined document --------------------
    try:
        combine_commands, actual_w, actual_h = build_combine_commands(
            sources, out_path, doc_name, embed_mode,
        )
    except RuntimeError as e:
        print(f"\n✗ {e}")
        sys.exit(1)

    combine_bundle = {"id": "combine", "commands": combine_commands}
    try:
        run_batch(combine_bundle, "phase 2 — build combined .kra")
    except RuntimeError as e:
        print(f"\n✗ {e}")
        sys.exit(1)

    # ---- 7. Report ---------------------------------------------------
    print()
    print("=" * 60)
    print("Combined document saved")
    print("=" * 60)
    print(f"  Output:   {out_path}  ({actual_w} x {actual_h})")
    print(f"  Sources:  {len(sources)}")
    print(f"  Stack (bottom -> top):")
    empty_set = set(empty_stems)
    for src in sources:
        marker = "  (new empty)" if src["stem"] in empty_set else ""
        print(f"    - {src['stem']}{marker}")
    if embed_mode == "file_layer":
        print(f"  Assets:   {assets_dir}/")
        print(f"            (external PNGs — keep this folder alongside the .kra)")
    else:
        print(f"  Assets:   none — output .kra is self-contained")
        print(f"            (intermediate PNGs in {assets_dir}/ can be deleted)")
    print("=" * 60)


if __name__ == "__main__":
    main()
