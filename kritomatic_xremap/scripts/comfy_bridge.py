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
COMFY_HANDLES_PATH = _HERE / "comfy_handles.py"
DEFAULT_COMFY_LOG_PATH = "/tmp/comfy_img2img.txt"

ERROR_SENTINEL = "__ERROR__:"

# Add or remove workflow stems here to control their front-of-list order in
# dropdowns. Missing labels are skipped safely; duplicates are avoided.
PREFERRED_WORKFLOWS: list[str] = [
    "comfy_workflow_rmbg",
    "comfy_workflow_rmbg_prompted",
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


def discover_workflows(workflows_dir: Path = WORKFLOWS_DIR) -> dict[str, Path]:
    """Scan a directory for *.json workflows; return {stem: path}."""
    d = Path(workflows_dir)
    if not d.is_dir():
        return {}
    result: dict[str, Path] = {}
    for p in sorted(d.glob("*.json")):
        if p.is_file():
            result[p.stem] = p
    return result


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