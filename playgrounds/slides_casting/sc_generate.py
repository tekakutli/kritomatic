"""
sc_generate.py — generate a .kra from a slide's transformed text shapes.
"""

import base64
import shutil
import sys
import tempfile
from pathlib import Path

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
        here, here / "src", here.parent / "src",
        here.parent.parent, here.parent.parent / "src",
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
    raise RuntimeError("kritomatic.batch.BatchExecutor is not importable.")


def run_batch(bundle, label="generate"):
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


def generate_kra(shapes, canvas_w, canvas_h, output_path,
                 source_kind="", source_b64="",
                 layer_name="text"):
    if not shapes:
        return False, "no shapes provided"
    if canvas_w <= 0 or canvas_h <= 0:
        return False, "invalid canvas dimensions"

    out_path = Path(output_path).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmpdir = Path(tempfile.mkdtemp(prefix="slides_casting_"))
    try:
        commands = [
            {
                "type": "create_new_with_dimensions",
                "name": f"Slides Casting {out_path.stem}",
                "width": int(canvas_w),
                "height": int(canvas_h),
                "resolution": 300,
            }
        ]

        if source_kind == "image" and source_b64:
            src_path = tmpdir / "source.png"
            src_path.write_bytes(base64.b64decode(source_b64))
            commands.append({
                "type": "embed_image_as_layer",
                "name": "source",
                "file_path": str(src_path),
                "width": int(canvas_w),
                "height": int(canvas_h),
                "x": 0,
                "y": 0,
            })
        elif source_kind == "kra" and source_b64:
            src_path = tmpdir / "source.kra"
            src_path.write_bytes(base64.b64decode(source_b64))
            commands.append({
                "type": "import_kra_as_group",
                "name": "source",
                "file_path": str(src_path),
            })

        commands.append({
            "type": "create_layer",
            "name": layer_name,
            "layer_type": "vectorlayer",
        })

        for shape in shapes:
            cmd = {
                "type": "add_vector_text",
                "layer_name": layer_name,
                "text":       str(shape.get("text", "")),
                "font_family": str(shape.get("fontFamily", "sans-serif")),
                "font_size":  int(round(float(shape.get("fontSize", 12)))),
                "x":          float(shape.get("x", 0)),
                "y":          float(shape.get("y", 0)),
                "color":      str(shape.get("color", "#000000")),
                "alignment":  "left",
            }
            inline_size = shape.get("inlineSize")
            if inline_size is not None and float(inline_size) > 0:
                cmd["inline_size"] = float(inline_size)
            transform = shape.get("transform")
            if isinstance(transform, (list, tuple)) and len(transform) == 6:
                cmd["transform"] = [float(v) for v in transform]
            commands.append(cmd)

        commands.append({
            "type": "save_document",
            "file_path": str(out_path),
            "force_refresh": True,
        })

        bundle = {"id": "slides_casting_generate", "commands": commands}
        try:
            run_batch(bundle, label="generate_kra")
            return True, f"saved to {out_path}"
        except RuntimeError as e:
            return False, str(e)
        except Exception as e:
            return False, f"batch failed: {e}"
    finally:
        try:
            shutil.rmtree(tmpdir)
        except Exception:
            pass
