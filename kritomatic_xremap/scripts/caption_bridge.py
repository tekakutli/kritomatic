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
CAPTION_SERVER_PATH = _HERE / "caption_server.py"
DEFAULT_CAPTION_LOG_PATH = "/tmp/captions.txt"

# Add or remove prompt labels here to control their front-of-list order in dropdowns.
# Missing labels in caption_server.py are skipped safely; duplicates are avoided.
PREFERRED_PROMPTS: list[str] = [
    "Text Extractor",
    "Questionary",
    "Text Extractor Translate English",
    "Text Extractor Translate Spanish",
    "Explicit Adult (NSFW)",
]


def load_caption_server(server_path: Path = CAPTION_SERVER_PATH):
    resolved = Path(server_path).resolve()
    spec = importlib.util.spec_from_file_location("kritomatic_caption_server", str(resolved))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load caption_server from {resolved}")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


def build_prompt_options(
    available_prompts: list[str],
    preferred: list[str] | None = None,
) -> list[str]:
    pref = PREFERRED_PROMPTS if preferred is None else preferred
    available_set = set(available_prompts)
    ordered: list[str] = []
    seen: set[str] = set()

    for label in pref:
        if label in available_set and label not in seen:
            ordered.append(label)
            seen.add(label)

    for label in available_prompts:
        if label not in seen:
            ordered.append(label)
            seen.add(label)

    return ordered


def resolve_default_prompt(server_mod, prompt_options: list[str], preferred: list[str] | None = None) -> str:
    pref = PREFERRED_PROMPTS if preferred is None else preferred
    if pref and prompt_options and prompt_options[0] == pref[0]:
        return prompt_options[0]
    fallback = getattr(server_mod, "DEFAULT_PROMPT_LABEL", "")
    if fallback in prompt_options:
        return fallback
    return prompt_options[0] if prompt_options else ""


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


def open_captions_in_emacs(items: list[tuple[str, str, str]]) -> bool:
    """Create a buffer per (filepath, prompt_label, caption_text) in running Emacs."""
    if not items or not is_emacs_server_reachable():
        return False

    try:
        for idx, (filepath, prompt_label, caption_text) in enumerate(items, 1):
            buf_name = f"*Caption [{idx}/{len(items)}]: {os.path.basename(filepath)}*"
            header = f"File:   {filepath}\nPrompt: {prompt_label}\n{'-' * 60}\n\n"
            body = f"{header}{caption_text}\n"

            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                prefix="caption_buf_",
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
