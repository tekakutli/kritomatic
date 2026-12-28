#!/usr/bin/env python3
"""
combine_kra_dir.py — Combine every .kra sitting directly in a directory
into a single new .kra, each source as a file-layer.

Differences from combine_kra_folder.py
======================================
- No EMPTY_KRA_FILES: sources are exactly the .kra files found in the
  directory (non-recursive).  Nothing is created or overwritten in the
  input directory.
- Always file_layer embed mode.  Paint layers are not an option here.
- No --embed / --empty-files flags.  The only knobs are --input and
  --output.

Pipeline
========
    Phase 1  export_file_to_image × N
             -> one PNG per source, into .<output-stem>_assets/

    Phase 2  create_new_with_dimensions
             create_file_layer × N
             save_document
             get_document_thumbnail --max_size 1

The final `get_document_thumbnail` forces a synchronous composite; the
daemon defers composite work during a batch and drops it at end-of-batch
(FLUSH_ON_END = False in kritomatic_daemon/utils/refresh.py), so without
it the saved canvas can show stale regions.
"""

import argparse
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path


# --------------------------------------------------------------------------
#  Import bootstrap (mirrors combine_kra_folder.py)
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
#  CONFIGURATION
# ==========================================================================

INPUT_DIR_NAME = "input_kras"   # anchored to this script's directory
OUTPUT_PATH = None              # None -> <input-dir>_combined.kra
DOC_NAME = "Combined"
DEFAULT_RESOLUTION = 300

# ==========================================================================
#  /CONFIGURATION
# ==========================================================================


# --------------------------------------------------------------------------
#  Local helpers
# --------------------------------------------------------------------------

def get_kra_dimensions(path):
    """Read width/height out of a .kra's maindoc.xml."""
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
    """Sorted .kra files directly in `input_dir` (non-recursive)."""
    if not input_dir.is_dir():
        raise RuntimeError(f"Input directory not found: {input_dir}")
    return sorted(p for p in input_dir.glob("*.kra") if p.is_file())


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
#  Batch builders
# --------------------------------------------------------------------------

def build_export_commands(sources, assets_dir):
    """One export_file_to_image per source -> PNGs in assets_dir."""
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


def build_combine_commands(sources, out_path, doc_name, max_w, max_h):
    """Create the combined doc, add a file layer per source, save, and
    force a composite via a 1px thumbnail.

    Sources arrive in sorted-filename order.  Krita's
    addChildNode(new, None) appends to the top, so the alphabetically
    last file ends up on top of the stack.
    """
    commands = [{
        "type": "create_new_with_dimensions",
        "name": doc_name,
        "width": max_w,
        "height": max_h,
        "resolution": DEFAULT_RESOLUTION,
    }]

    for src in sources:
        commands.append({
            "type": "create_file_layer",
            "name": src["stem"],
            "file_path": str(src["png_path"]),
        })

    commands.append({
        "type": "save_document",
        "file_path": str(out_path),
    })
    commands.append({
        "type": "get_document_thumbnail",
        "max_size": 1,
    })
    return commands


# --------------------------------------------------------------------------
#  CLI
# --------------------------------------------------------------------------

def parse_args():
    p = argparse.ArgumentParser(
        prog="combine_kra_dir.py",
        description="Combine every .kra directly in a directory into one "
                    "new .kra, each source as a file-layer.  "
                    "Non-recursive; file_layer only.",
    )
    p.add_argument(
        "-i", "--input", default=INPUT_DIR_NAME,
        help=(
            "Directory containing the input .kra files "
            f"(default: {INPUT_DIR_NAME!r}, resolved relative to this "
            "script)."
        ),
    )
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
    return p.parse_args()


def resolve_config(args):
    if Path(args.input).is_absolute():
        input_dir = Path(args.input).expanduser().resolve()
    else:
        input_dir = (_HERE / args.input).expanduser().resolve()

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

    return input_dir, out_path, args.name


# --------------------------------------------------------------------------
#  Main
# --------------------------------------------------------------------------

def main():
    args = parse_args()
    input_dir, out_path, doc_name = resolve_config(args)

    # ---- 1. Enumerate sources ----------------------------------------
    try:
        kras = scan_inputs(input_dir)
    except RuntimeError as e:
        print(f"Error: {e}")
        sys.exit(1)

    if not kras:
        print(f"Error: no .kra files directly in {input_dir}.  "
              f"Nothing to combine.")
        sys.exit(1)

    print(f"Input directory: {input_dir}")
    print(f"Output file:     {out_path}")
    print(f"Embed mode:      file_layer (fixed)")
    print(f"\nFound .kra files ({len(kras)}):")

    sources = []
    for kp in kras:
        try:
            w, h = get_kra_dimensions(kp)
        except Exception as e:
            print(f"  ✗ {kp.name}: could not read dimensions: {e}")
            sys.exit(1)
        sources.append({
            "path":   kp,
            "stem":   kp.stem,
            "width":  w,
            "height": h,
        })
        print(f"  ✓ {kp.name}  ({w} x {h})")

    max_w = max(s["width"] for s in sources)
    max_h = max(s["height"] for s in sources)
    print(f"\nCombined canvas: {max_w} x {max_h}  "
          f"(MAX across all sources)")

    # ---- 2. Reach the daemon -----------------------------------------
    probe = KritaClient()
    if not probe.connect():
        print(f"Error: cannot reach the Kritomatic daemon at "
              f"{probe.host}:{probe.port}.")
        print("Make sure Krita is running and the Kritomatic Daemon plugin "
              "is enabled.")
        sys.exit(1)
    probe.close()

    # ---- 3. Phase 1 — export .kra -> PNG -----------------------------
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

    # ---- 4. Phase 2 — build the combined document --------------------
    combine_bundle = {
        "id": "combine",
        "commands": build_combine_commands(
            sources, out_path, doc_name, max_w, max_h,
        ),
    }
    try:
        run_batch(combine_bundle, "phase 2 — build combined .kra")
    except RuntimeError as e:
        print(f"\n✗ {e}")
        sys.exit(1)

    # ---- 5. Report ---------------------------------------------------
    print()
    print("=" * 60)
    print("Combined document saved")
    print("=" * 60)
    print(f"  Output:   {out_path}  ({max_w} x {max_h})")
    print(f"  Sources:  {len(sources)}")
    print(f"  Stack (bottom -> top):")
    for src in sources:
        print(f"    - {src['stem']}")
    print(f"  Assets:   {assets_dir}/")
    print(f"            (external PNGs — keep this folder alongside the .kra)")
    print("=" * 60)


if __name__ == "__main__":
    main()
