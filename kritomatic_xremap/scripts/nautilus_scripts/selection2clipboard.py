#!/usr/bin/env python3
"""
Nautilus right-click: copy the selected files to the clipboard in a
chosen format. A GTK4 dropdown dialog (the same one caption.py uses)
lets you pick the output format each time.

Formats:
    Paths, one per line      full paths, one per line
    Paths, comma-separated   full paths, ", " separated
    Paths, space-separated   full paths, space-separated, shell-quoted
    Names, comma-separated   basenames, ", " separated
    Names, space-separated   basenames, space-separated, shell-quoted
    Python list (paths)      INPUT_FILES: list[str] = [ ... ]
    Bash array (factored)    INPUT_FILES=( ... ) with shared P<n> prefixes

Place in ~/.local/share/nautilus/scripts/ (or a submenu directory, same
convention as caption.py). Assumes caption_bridge.py and
caption_prompt_ui.py live alongside the caption script.
"""

import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

# ==================== CONFIGURATION ====================
# Name of the variable emitted in "Python list (paths)" and
# "Bash array (factored)" modes.
VAR_NAME = "INPUT_FILES"
VAR_TYPE = "list[str]"

# Default mode pre-selected in the dropdown.
DEFAULT_MODE = "Paths, one per line"

# Shell-quote each item in *space-separated* modes so a paste into a
# shell survives filenames with spaces. Comma-separated modes are
# never quoted (the comma is the delimiter, quoting would break
# consumers such as --flag=a,b,c or JS/Python-ish list text).
SPACE_SEP_SHELL_QUOTE = True
# ======================================================

_HERE = Path(__file__).resolve().parent


def _resolve_resource(filename: str) -> Path:
    """Find caption_bridge.py / caption_prompt_ui.py relative to this script."""
    for candidate in (_HERE / ".." / filename, _HERE / filename):
        resolved = candidate.resolve()
        if resolved.is_file():
            return resolved
    # Fall back to the caption.py convention so the error message is clear.
    return (_HERE / ".." / filename).resolve()


_BRIDGE_PATH = _resolve_resource("caption_bridge.py")
_PROMPT_UI_PATH = _resolve_resource("caption_prompt_ui.py")


def _load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load {name} from {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, mod)
    spec.loader.exec_module(mod)
    return mod


_BRIDGE = _load_mod("caption_bridge_shared", _BRIDGE_PATH)
_PROMPT_UI = _load_mod("caption_prompt_ui_shared", _PROMPT_UI_PATH)

MODE_PATHS_LINES = "Paths, one per line"
MODE_PATHS_COMMA = "Paths, comma-separated"
MODE_PATHS_SPACE = "Paths, space-separated"
MODE_NAMES_COMMA = "Names, comma-separated"
MODE_NAMES_SPACE = "Names, space-separated"
MODE_PYTHON_LIST = "Python list (paths)"
MODE_BASH_ARRAY  = "Bash array (factored)"

MODE_OPTIONS = [
    MODE_PATHS_LINES,
    MODE_PATHS_COMMA,
    MODE_PATHS_SPACE,
    MODE_NAMES_COMMA,
    MODE_NAMES_SPACE,
    MODE_PYTHON_LIST,
    MODE_BASH_ARRAY,
]


def get_clipboard_writer():
    """Return a function that copies text to the system clipboard, or None."""
    # Prefer Wayland native tool when running under Wayland.
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        def wl_copy(text):
            subprocess.run(["wl-copy"], input=text, text=True, check=True)
        return wl_copy

    if shutil.which("xclip"):
        def xclip(text):
            subprocess.run(
                ["xclip", "-selection", "clipboard"],
                input=text, text=True, check=True,
            )
        return xclip

    if shutil.which("xsel"):
        def xsel(text):
            subprocess.run(
                ["xsel", "--clipboard", "--input"],
                input=text, text=True, check=True,
            )
        return xsel

    return None


def get_selected_files() -> list[str]:
    """Return selected paths: prefer Nautilus env var, fall back to argv."""
    raw = os.environ.get("NAUTILUS_SCRIPT_SELECTED_FILE_PATHS", "")
    env_files = [line.strip() for line in raw.splitlines() if line.strip()]
    if env_files:
        return env_files
    return [p for p in sys.argv[1:] if p.strip()]


# ============================================
# SIMPLE FORMATS
# ============================================

def _basenames(paths: list[str]) -> list[str]:
    return [Path(p).name for p in paths]


def _join_space(items: list[str]) -> str:
    if SPACE_SEP_SHELL_QUOTE:
        items = [shlex.quote(it) for it in items]
    return " ".join(items)


def _join_comma(items: list[str]) -> str:
    # No quoting: commas are the delimiter; consumers parse accordingly.
    return ", ".join(items)


# ============================================
# BASH ARRAY WITH PREFIX FACTORIZATION
# ============================================

def _escape_bash_dquote(s: str) -> str:
    """Escape a string for use inside bash double-quotes."""
    return (
        s.replace("\\", "\\\\")
         .replace('"', '\\"')
         .replace("$", "\\$")
         .replace("`", "\\`")
    )


def format_bash_array(abs_paths: list[str]) -> str:
    """Format paths as a bash array with factored common prefixes.

    Emits zero or more P<n> variables for shared directory prefixes
    (only where it saves repetition: a directory gets a variable if it
    has >= 2 file descendants), then INPUT_FILES=( ... ) using the
    deepest prefix variable ancestor for each item.
    """
    if not abs_paths:
        return f"{VAR_NAME}=()"

    if len(abs_paths) == 1:
        return (
            f"{VAR_NAME}=(\n"
            f"    {shlex.quote(abs_paths[0])}\n"
            f")"
        )

    parent_dirs = [os.path.dirname(p) for p in abs_paths]
    common_dir = os.path.commonpath(parent_dirs)

    rels = [os.path.relpath(p, common_dir) for p in abs_paths]
    rel_parts = [r.split(os.sep) for r in rels]

    # Trie: dict for dirs, None for files.
    tree: dict = {}
    for parts in rel_parts:
        node = tree
        for c in parts[:-1]:
            node = node.setdefault(c, {})
        node[parts[-1]] = None

    def count_files(n: dict) -> int:
        total = 0
        for v in n.values():
            total += 1 if v is None else count_files(v)
        return total

    var_map: dict[tuple, str] = {}
    var_order: list[tuple] = []
    counter = [0]

    def assign(rel_path: tuple, node: dict) -> None:
        if count_files(node) >= 2:
            counter[0] += 1
            vn = f"P{counter[0]}"
            var_map[rel_path] = vn
            var_order.append(rel_path)
        for k, v in node.items():
            if v is not None:
                assign(rel_path + (k,), v)

    if common_dir != "/":
        assign((), tree)
    else:
        # "/" is not a useful prefix; factor each top-level subtree
        # independently instead.
        for k, v in tree.items():
            if v is not None:
                assign((k,), v)

    lines: list[str] = []

    # Emit prefix variables, parents before children (DFS order).
    for rel_path in var_order:
        vn = var_map[rel_path]
        if not rel_path:
            lines.append(f"{vn}={shlex.quote(common_dir)}")
        else:
            parent_vn = None
            parent_len = 0
            for i in range(len(rel_path) - 1, -1, -1):
                if rel_path[:i] in var_map:
                    parent_vn = var_map[rel_path[:i]]
                    parent_len = i
                    break
            if parent_vn is not None:
                suffix = os.sep.join(rel_path[parent_len:])
                lines.append(
                    f'{vn}="${{{parent_vn}}}/{_escape_bash_dquote(suffix)}"'
                )
            else:
                full = os.path.join(common_dir, *rel_path)
                lines.append(f"{vn}={shlex.quote(full)}")

    # Emit the array.
    lines.append(f"{VAR_NAME}=(")
    for parts in rel_parts:
        used_var = None
        used_len = 0
        for i in range(len(parts), -1, -1):
            if tuple(parts[:i]) in var_map:
                used_var = var_map[tuple(parts[:i])]
                used_len = i
                break
        if used_var is not None:
            suffix = os.sep.join(parts[used_len:])
            lines.append(
                f'    "${{{used_var}}}/{_escape_bash_dquote(suffix)}"'
            )
        else:
            full = os.path.join(common_dir, *parts)
            lines.append(f"    {shlex.quote(full)}")
    lines.append(")")

    return "\n".join(lines)


# ============================================
# DISPATCH
# ============================================

def format_payload(mode: str, abs_paths: list[str]) -> str | None:
    if mode == MODE_PATHS_LINES:
        return "\n".join(abs_paths)
    if mode == MODE_PATHS_COMMA:
        return _join_comma(abs_paths)
    if mode == MODE_PATHS_SPACE:
        return _join_space(abs_paths)
    if mode == MODE_NAMES_COMMA:
        return _join_comma(_basenames(abs_paths))
    if mode == MODE_NAMES_SPACE:
        return _join_space(_basenames(abs_paths))
    if mode == MODE_PYTHON_LIST:
        body = json.dumps(abs_paths, indent=4, ensure_ascii=False)
        return f"{VAR_NAME}: {VAR_TYPE} = {body}"
    if mode == MODE_BASH_ARRAY:
        return format_bash_array(abs_paths)
    return None


def main():
    files = get_selected_files()
    if not files:
        print("No files selected.")
        return

    abs_paths = [str(Path(p).absolute()) for p in files]

    mode, _ = _PROMPT_UI.run_prompt_dialog(
        application_id="local.kritomatic.nautilus.selection2clipboard",
        title_text=f"Copy {len(abs_paths)} selection(s)",
        prompt_options=MODE_OPTIONS,
        question_prompts=set(),   # no question box for this script
        default_prompt=DEFAULT_MODE,
        prompt_label_text="Output format",
        question_placeholder="",
        sway_guard_start=_BRIDGE.start_sway_focus_guard,
        sway_guard_stop=_BRIDGE.stop_sway_focus_guard,
    )
    if not mode:
        # User cancelled.
        return

    payload = format_payload(mode, abs_paths)
    if payload is None:
        print(f"Unknown mode: {mode}", file=sys.stderr)
        sys.exit(1)

    writer = get_clipboard_writer()
    if writer is None:
        print(
            "No clipboard tool found. Install one of: "
            "wl-clipboard (Wayland), xclip or xsel (X11).",
            file=sys.stderr,
        )
        sys.exit(1)

    try:
        writer(payload)
    except subprocess.CalledProcessError as exc:
        print(f"Failed to copy to clipboard: {exc}", file=sys.stderr)
        sys.exit(1)

    print(f"Copied {len(abs_paths)} selection(s) to clipboard ({mode}).")


if __name__ == "__main__":
    main()
