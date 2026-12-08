#!/usr/bin/env python3
"""
clone_kra_canvas.py — Create a new, empty .kra whose canvas matches the
dimensions (and DPI) of an existing .kra.

Every interaction with Krita goes through the Kritomatic daemon.  The
script's only local work is reading the source .kra's `maindoc.xml` to
learn its width, height, and DPI before the daemon call.

The output document has exactly one layer — the empty background paint
layer Krita creates with any new document.  Nothing is imported from
the source; only its canvas size (and DPI) is carried over.

USAGE
=====
    clone_kra_canvas.py path/to/source.kra
    clone_kra_canvas.py path/to/source.kra -o /tmp/blank.kra
    clone_kra_canvas.py path/to/source.kra --name "Blank Canvas"

By default the output is written next to the input as
`<source>_empty.kra`.

BATCH SEQUENCE
==============
    create_new_with_dimensions
    save_document
    get_document_thumbnail --max_size 1
    close_document

The final `get_document_thumbnail` forces a synchronous whole-stack
composite before `save_document`... actually it's placed *after* the
save here purely so the daemon's internal state is left consistent;
the composite is a no-op on an empty document but costs nothing.
`close_document` reaps the doc so it doesn't linger in Krita.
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

# Suffix appended to the source stem when --output is not given.
OUTPUT_SUFFIX = "_empty"

# Fallback DPI, used only if the source .kra's maindoc.xml lacks an
# x-res attribute.  Krita always writes x-res/y-res in practice.
DEFAULT_RESOLUTION = 300

# ==========================================================================


# --------------------------------------------------------------------------
#  Reading the source (local, no Krita)
# --------------------------------------------------------------------------

def get_kra_info(path):
    """Return (width, height, resolution) from a .kra's maindoc.xml.

    .kra is a zip archive.  maindoc.xml sits at the archive root on
    every Krita version I've seen, but some layouts wrap it in a
    directory, so both forms are tried.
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
                w = int(elem.attrib["width"])
                h = int(elem.attrib["height"])
                res = int(elem.attrib.get("x-res", DEFAULT_RESOLUTION))
                return w, h, res
    raise ValueError(f"Could not locate width/height in {path}")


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
#  CLI
# --------------------------------------------------------------------------

def parse_args():
    p = argparse.ArgumentParser(
        prog="clone_kra_canvas.py",
        description=(
            "Create a new, empty .kra whose canvas size and DPI match "
            "an existing .kra.  No content is copied — only the "
            "dimensions."
        ),
    )
    p.add_argument(
        "input",
        help="Path to the source .kra whose dimensions will be cloned.",
    )
    p.add_argument(
        "-o", "--output", default=None,
        help=(
            "Output .kra path (default: <input-stem>" + OUTPUT_SUFFIX
            + ".kra, next to the input)."
        ),
    )
    p.add_argument(
        "--name", default=None,
        help=(
            "Document name inside Krita (default: the output stem)."
        ),
    )
    return p.parse_args()


def resolve_paths(args):
    in_path = Path(args.input).expanduser().resolve()
    if not in_path.is_file():
        print(f"Error: input not found: {in_path}")
        sys.exit(1)
    if in_path.suffix.lower() != ".kra":
        print(f"Error: input must be a .kra file: {in_path}")
        sys.exit(1)

    if args.output:
        out_path = Path(args.output).expanduser().resolve()
    else:
        out_path = in_path.with_name(
            f"{in_path.stem}{OUTPUT_SUFFIX}.kra"
        )
    if out_path.suffix.lower() != ".kra":
        out_path = out_path.with_suffix(".kra")

    if out_path == in_path:
        print("Error: output path would overwrite the input.")
        sys.exit(1)
    return in_path, out_path


# --------------------------------------------------------------------------
#  Main
# --------------------------------------------------------------------------

def main():
    args = parse_args()
    in_path, out_path = resolve_paths(args)

    # ---- Read source dimensions locally, before any daemon work.
    try:
        width, height, resolution = get_kra_info(in_path)
    except Exception as e:
        print(f"Error: could not read dimensions from {in_path.name}: {e}")
        sys.exit(1)

    doc_name = args.name if args.name else out_path.stem

    print(f"Source:    {in_path.name}  ({width} x {height} @ {resolution} dpi)")
    print(f"Output:    {out_path}")
    print(f"Doc name:  {doc_name}")

    # ---- Reach the daemon ---------------------------------------------
    probe = KritaClient()
    if not probe.connect():
        print(f"Error: cannot reach the Kritomatic daemon at "
              f"{probe.host}:{probe.port}.")
        print("Make sure Krita is running and the Kritomatic Daemon plugin "
              "is enabled.")
        sys.exit(1)
    probe.close()

    # ---- Build and send the batch -------------------------------------
    bundle = {
        "id": "clone_canvas",
        "commands": [
            {
                "type": "create_new_with_dimensions",
                "name": doc_name,
                "width": width,
                "height": height,
                "resolution": resolution,
            },
            {
                "type": "save_document",
                "file_path": str(out_path),
            },
            {
                # Force a synchronous whole-stack composite so Krita's
                # internal state is consistent before the doc is closed.
                "type": "get_document_thumbnail",
                "max_size": 1,
            },
            {
                "type": "close_document",
            },
        ],
    }

    try:
        run_batch(bundle, "clone canvas")
    except RuntimeError as e:
        print(f"\n✗ {e}")
        sys.exit(1)

    # ---- Report -------------------------------------------------------
    print()
    print("=" * 60)
    print("Empty .kra created")
    print("=" * 60)
    print(f"  Source:   {in_path}  ({width} x {height} @ {resolution} dpi)")
    print(f"  Output:   {out_path}")
    print(f"  Canvas:   {width} x {height}")
    print(f"  DPI:      {resolution}")
    print("=" * 60)


if __name__ == "__main__":
    main()