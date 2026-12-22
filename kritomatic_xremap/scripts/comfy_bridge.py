from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

_HERE = Path(__file__).resolve().parent
WORKFLOWS_DIR = _HERE / "comfy_workflow_to_api_converted"
UI_WORKFLOWS_DIR = _HERE / "comfy_workflow_ui"
COMFY_HANDLES_PATH = _HERE / "comfy_handles.py"
CONVERTER_PATH = _HERE / "comfy_workflow_to_api_converter.py"
DEFAULT_COMFY_LOG_PATH = "/tmp/comfy_img2img.txt"

ERROR_SENTINEL = "__ERROR__:"

# Add or remove workflow stems here to control their front-of-list order in
# dropdowns. Missing labels are skipped safely; duplicates are avoided.
PREFERRED_WORKFLOWS: list[str] = [
    "anima_input_turbo",
    "anima_input_turbo_lineart",
    "QWEN-Manga",
    "RMBG",
    "qwen_image_edit",
]


def load_comfy_handles(handles_path: Path = COMFY_HANDLES_PATH):
    resolved = Path(handles_path).resolve()
    spec = importlib.util.spec_from_file_location("kritomatic_comfy_handles", str(resolved))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load comfy_handles from {resolved}")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


def load_converter(converter_path: Path = CONVERTER_PATH):
    """Load the standalone workflow converter module.

    Dynamically loaded (rather than imported) so this bridge works
    whether it's reached via sys.path (comfy_server.py, comfy_img2img.py)
    or via a name-mangled exec (the nautilus script, which loads this
    file under 'comfy_bridge_shared').
    """
    resolved = Path(converter_path).resolve()
    spec = importlib.util.spec_from_file_location(
        "comfy_workflow_to_api_converter_shared", str(resolved)
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(
            f"Unable to load converter from {resolved}"
        )
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


def is_ui_format(workflow: object) -> bool:
    """True iff `workflow` looks like a ComfyUI UI-format workflow.

    Mirrors `is_ui_format` in comfy_workflow_to_api_converter.py so
    callers can decide format without loading the converter.
    """
    if not isinstance(workflow, dict):
        return False
    return "nodes" in workflow or "links" in workflow


def ui_workflow_handle_types(ui_workflow: dict) -> set[str]:
    """Discover handle *types* (not ids) from a UI-format workflow
    without converting it.

    Reads `HANDLE_FIELDS` / `HANDLE_TYPES` from the converter module
    and scans the workflow's top-level `nodes` array. Pseudo-ids are
    not produced; only types matter, since callers use this to decide
    whether a workflow needs a text prompt.
    """
    try:
        conv = load_converter()
    except Exception:
        return set()
    types: set[str] = set()
    for node in ui_workflow.get("nodes", []) or []:
        if not isinstance(node, dict):
            continue
        cls = node.get("type")
        if not isinstance(cls, str) or cls not in conv.HANDLE_FIELDS:
            continue
        for field in conv.HANDLE_FIELDS[cls]:
            types.add(conv.HANDLE_TYPES.get((cls, field), "string"))
    return types


def discover_workflows(
    workflows_dir: Path = WORKFLOWS_DIR,
    ui_workflows_dir: Path = UI_WORKFLOWS_DIR,
) -> dict[str, Path]:
    """Scan both the UI-source dir and the converted-API dir.

    Returns {stem: path}. If a stem exists in both dirs, the API path
    wins (it is what a direct load can use without conversion). The
    returned path may still be UI format for stems that only exist in
    the UI dir — callers that need API format should call
    `ensure_api_workflow(stem)` rather than loading the path directly.

    Sidecar `.meta.json` files (cache metadata) are excluded from
    discovery.
    """
    result: dict[str, Path] = {}

    ui_dir = Path(ui_workflows_dir) if ui_workflows_dir else None
    if ui_dir and ui_dir.is_dir():
        for p in sorted(ui_dir.glob("*.json")):
            if not p.is_file():
                continue
            if p.name.endswith(".meta.json"):
                continue
            result[p.stem] = p

    api_dir = Path(workflows_dir) if workflows_dir else None
    if api_dir and api_dir.is_dir():
        for p in sorted(api_dir.glob("*.json")):
            if not p.is_file():
                continue
            if p.name.endswith(".meta.json"):
                continue
            result[p.stem] = p

    return result


def ensure_api_workflow(stem: str, *, url: str | None = None) -> Path:
    """Return the API-format workflow path for `stem`, converting if needed.

    Resolution:
      * If `comfy_workflow_ui/<stem>.json` exists, convert it (cached)
        to `comfy_workflow_to_api_converted/<stem>.json` and return
        that path. The converter's sidecar cache makes repeated calls
        cheap once the workflow has been converted and the source is
        unchanged.
      * Otherwise, if `comfy_workflow_to_api_converted/<stem>.json`
        exists, return it directly.
      * If neither exists, raise FileNotFoundError.

    `url` is passed to the converter's schema-validation pass; None
    means "use the converter's default". Passing `""` disables schema
    validation explicitly.

    Raises ConversionError (from the converter) if conversion fails
    and no fallback API file exists.
    """
    api_path = WORKFLOWS_DIR / f"{stem}.json"
    ui_path = UI_WORKFLOWS_DIR / f"{stem}.json"

    if ui_path.is_file():
        conv = load_converter()
        try:
            converted_path, _records, _was_ui = conv.convert_if_ui(
                ui_path,
                url=url if url is not None else conv.DEFAULT_COMFY_URL,
            )
            return converted_path
        except conv.ConversionError:
            if api_path.is_file():
                return api_path
            raise

    if api_path.is_file():
        return api_path

    raise FileNotFoundError(f"No workflow found for stem: {stem}")


def build_workflow_options(
    available_workflows: list[str],
    preferred: list[str] | None = None,
) -> list[str]:
    pref = PREFERRED_WORKFLOWS if preferred is None else preferred
    available_set = set(available_workflows)
    ordered: list[str] = []
    seen: set[str] = set()

    for label in pref:
        if label in available_set and label not in seen:
            ordered.append(label)
            seen.add(label)

    for label in available_workflows:
        if label not in seen:
            ordered.append(label)
            seen.add(label)

    return ordered


def resolve_default_workflow(workflow_options: list[str], default_label: str = "") -> str:
    if default_label in workflow_options:
        return default_label
    return workflow_options[0] if workflow_options else ""


def elisp_quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def is_emacs_server_reachable() -> bool:
    if shutil.which("emacsclient") is None:
        return False
    try:
        res = subprocess.run(
            ["emacsclient", "--eval", "t"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


def open_results_in_emacs(items: list[tuple[str, str, str]]) -> bool:
    """Create a buffer per (input_path, workflow_label, output_info) in running Emacs."""
    if not items or not is_emacs_server_reachable():
        return False

    try:
        for idx, (input_path, workflow_label, output_info) in enumerate(items, 1):
            buf_name = f"*Comfy [{idx}/{len(items)}]: {os.path.basename(input_path)}*"
            lines = [
                f"Input:    {os.path.abspath(input_path)}",
                f"Workflow: {workflow_label}",
                "-" * 60,
            ]
            if output_info.startswith(ERROR_SENTINEL):
                err = output_info[len(ERROR_SENTINEL):].strip()
                lines.append(f"ERROR:    {err}")
            else:
                lines.append(f"Output:   {os.path.abspath(output_info)}")
            body = "\n".join(lines) + "\n\n"

            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                prefix="comfy_buf_",
                suffix=".txt",
                delete=False,
            ) as tmp:
                tmp.write(body)
                tmp_path = tmp.name

            q_buf = elisp_quote(buf_name)
            q_tmp = elisp_quote(tmp_path)
            elisp = (
                f"(let ((buf (generate-new-buffer {q_buf}))) "
                f"(with-current-buffer buf "
                f"(insert-file-contents {q_tmp}) "
                f"(goto-char (point-min))) "
                f"(delete-file {q_tmp}) "
                f"(switch-to-buffer buf) "
                f"(when-let ((win (get-buffer-window buf t))) "
                f"(with-selected-window win "
                f"(call-interactively #'toggle-truncate-lines))) "
                f"t)"
            )
            res = subprocess.run(
                ["emacsclient", "-n", "--eval", elisp],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                timeout=3,
                check=False,
            )
            if res.returncode != 0:
                if res.stderr:
                    print(f"emacsclient error: {res.stderr.strip()}", file=sys.stderr)
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
                return False
        return True
    except Exception:
        return False


# ============================================
# SWAY-SPECIFIC FOCUS RESTORATION (OPTIONAL)
# ============================================

def is_sway_available() -> bool:
    return bool(os.environ.get("SWAYSOCK")) and shutil.which("swaymsg") is not None


def _get_focused_sway_con_id() -> int | None:
    try:
        out = subprocess.check_output(["swaymsg", "-t", "get_tree"], text=True, timeout=2)
        root = json.loads(out)

        def walk(node):
            if node.get("focused"):
                return node.get("id")
            for child in node.get("nodes", []) + node.get("floating_nodes", []):
                found = walk(child)
                if found is not None:
                    return found
            return None

        return walk(root)
    except Exception:
        return None


def _focus_sway_con_id(con_id: int | None) -> None:
    if con_id is None:
        return
    try:
        subprocess.run(
            ["swaymsg", f"[con_id={con_id}]", "focus"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2,
            check=False,
        )
    except Exception:
        pass


def _restore_focus_on_window_event(prev_con_id: int | None, stop_event: threading.Event) -> None:
    if prev_con_id is None:
        return
    proc = None
    try:
        proc = subprocess.Popen(
            ["swaymsg", "-t", "subscribe", "-m", '["window"]'],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            if stop_event.is_set():
                break
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("change") in ("new", "focus"):
                _focus_sway_con_id(prev_con_id)
                break
    except Exception:
        pass
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=1)
            except Exception:
                proc.kill()


def start_sway_focus_guard() -> tuple[threading.Event | None, threading.Thread | None]:
    """Start Sway window-event focus restoration if running under Sway; no-op elsewhere."""
    if not is_sway_available():
        return None, None
    prev_con_id = _get_focused_sway_con_id()
    if prev_con_id is None:
        return None, None
    stop_event = threading.Event()
    listener = threading.Thread(
        target=_restore_focus_on_window_event,
        args=(prev_con_id, stop_event),
        daemon=True,
    )
    listener.start()
    return stop_event, listener


def stop_sway_focus_guard(stop_event: threading.Event | None) -> None:
    if stop_event is not None:
        stop_event.set()
