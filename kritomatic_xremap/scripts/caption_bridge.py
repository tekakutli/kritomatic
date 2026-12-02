from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CAPTION_SERVER_PATH = Path(
    "/home/tekakutli/files/org/dotfiles/input_controller/krita_plugin/"
    "kritomatic/kritomatic_xremap/scripts/caption_server.py"
)
DEFAULT_CAPTION_LOG_PATH = "/tmp/captions.txt"


def load_caption_server(server_path: Path = CAPTION_SERVER_PATH):
    resolved = Path(server_path).resolve()
    spec = importlib.util.spec_from_file_location("kritomatic_caption_server", str(resolved))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load caption_server from {resolved}")
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, module)
    spec.loader.exec_module(module)
    return module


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
