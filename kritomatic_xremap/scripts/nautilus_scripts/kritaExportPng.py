#!/usr/bin/env python3
"""
Nautilus right-click: export Krita (.kra) files to sibling PNGs.

For each selected .kra file, extracts the embedded `mergedimage.png`
— the flattened composite that Krita always writes when saving — and
writes it next to the original with the same base name and a .png
extension.

No Krita instance, no ImageMagick, no external tools needed: a .kra
is just a ZIP archive. Runs in milliseconds per file.

Caveat: the extracted image reflects the last *saved* state of the
.kra. Any unsaved edits in an open Krita window are not included.

Place in ~/.local/share/nautilus/scripts/ (or a submenu folder).
"""

import sys
import zipfile
from pathlib import Path

# ===== CONFIGURABLE SETTINGS =====
# True  → overwrite existing sibling .png files
# False → skip any .kra whose sibling .png already exists
OVERWRITE = False
# =================================


def extract_merged_png(kra_path: Path, png_path: Path) -> None:
    """Extract mergedimage.png from kra_path and write it to png_path.

    Raises KeyError if the archive has no mergedimage.png,
    zipfile.BadZipFile if it isn't a valid archive.
    """
    with zipfile.ZipFile(kra_path, "r") as zf:
        data = zf.read("mergedimage.png")
    png_path.write_bytes(data)


def main() -> None:
    if len(sys.argv) < 2:
        print("No files selected.")
        return

    exported = skipped = failed = 0

    for raw in sys.argv[1:]:
        kra_path = Path(raw).expanduser()

        if not kra_path.is_file():
            print(f"⚠️  Not found: {raw}")
            skipped += 1
            continue

        if kra_path.suffix.lower() != ".kra":
            print(f"⚠️  Not a .kra file: {kra_path.name}")
            skipped += 1
            continue

        png_path = kra_path.with_suffix(".png")

        if png_path.exists() and not OVERWRITE:
            print(f"⏭️  Skipping (exists): {png_path.name}")
            skipped += 1
            continue

        try:
            extract_merged_png(kra_path, png_path)
            print(f"✅ {kra_path.name} → {png_path.name}")
            exported += 1
        except KeyError:
            print(f"❌ {kra_path.name}: no mergedimage.png in archive")
            failed += 1
        except zipfile.BadZipFile:
            print(f"❌ {kra_path.name}: not a valid .kra archive")
            failed += 1
        except OSError as e:
            print(f"❌ {kra_path.name}: {e}")
            failed += 1

    print()
    print(f"Exported: {exported}   Skipped: {skipped}   Failed: {failed}")


if __name__ == "__main__":
    main()
