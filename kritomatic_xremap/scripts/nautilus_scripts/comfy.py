#!/usr/bin/env python3
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk

# ============================================
# PROJECT VENV BOOTSTRAP
# ============================================
#
# `comfy_workflow_to_api_converter.py` shells out to `comfy`, the
# console script from comfy-cli. That tool lives in the project's
# venv, at the root of the file tree, several directories above this
# nautilus script. Nautilus invokes us with the *system* python, so
# the venv is not on PATH by default — comfy-cli would be invisible to
# the converter's `shutil.which("comfy")` fallback.
#
# We locate the venv by walking up from __file__ and prepend its
# bin/ to PATH. We do NOT add its site-packages to sys.path: this
# script uses system gi and system requests, and letting a venv
# shadow those would be surprising. The venv only needs to provide
# the `comfy` executable; its own deps resolve via its own shebang.

_VENV_DIR_NAMES = (".venv", "venv", "env")


def _find_project_venv() -> Path | None:
    """Walk up from this script looking for a venv that provides `comfy`."""
    here = Path(__file__).resolve().parent
    for parent in (here, *here.parents):
        for name in _VENV_DIR_NAMES:
            candidate = parent / name
            bin_dir = candidate / "bin"
            if not bin_dir.is_dir():
                continue
            exe = bin_dir / "comfy"
            if exe.is_file() and os.access(str(exe), os.X_OK):
                return candidate
    return None


def _activate_venv(venv: Path) -> None:
    """Prepend `venv/bin` to PATH and set VIRTUAL_ENV. Idempotent."""
    bin_dir = venv / "bin"
    bin_str = str(bin_dir)
    path_parts = os.environ.get("PATH", "").split(os.pathsep)
    if bin_str not in path_parts:
        os.environ["PATH"] = bin_str + os.pathsep + os.environ.get("PATH", "")
    os.environ.setdefault("VIRTUAL_ENV", str(venv))


_venv = _find_project_venv()
if _venv is not None:
    _activate_venv(_venv)


# ============================================
# MODULE LOADING
# ============================================

_HERE = Path(__file__).resolve().parent
_BRIDGE_PATH = (_HERE / ".." / "comfy_bridge.py").resolve()
_PROMPT_UI_PATH = (_HERE / ".." / "comfy_prompt_ui.py").resolve()
_SERVER_PATH = (_HERE / ".." / "comfy_server.py").resolve()


def _load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load {name} from {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault(spec.name, mod)
    spec.loader.exec_module(mod)
    return mod


_BRIDGE = _load_mod("comfy_bridge_shared", _BRIDGE_PATH)
_PROMPT_UI = _load_mod("comfy_prompt_ui_shared", _PROMPT_UI_PATH)
_SERVER = _load_mod("comfy_server_shared", _SERVER_PATH)


# ============================================
# WORKFLOW OPTIONS (SERVER-PROVIDED, UI-RESTRICTED)
# ============================================
#
# `get_workflow_metadata()` on the server returns the catalog view:
# options, text-requiring labels, and default — all restricted to
# workflows with a UI-format source in comfy_workflow_ui/. Every
# client shares this contract, so no client-side filtering is needed.
#
# Execution accepts any stem the server can resolve; UI-only stems
# are converted on first run via ensure_api_workflow (cached sidecar).

_SERVER_META = _SERVER.get_workflow_metadata()
WORKFLOW_OPTIONS: list[str] = list(_SERVER_META["options"])
TEXT_WORKFLOWS: set[str] = set(_SERVER_META["text_workflows"])
DEFAULT_WORKFLOW: str = _SERVER_META["default"]
LOG_PATH: str = getattr(_SERVER, "RESULT_LOG_PATH", _BRIDGE.DEFAULT_COMFY_LOG_PATH)
ERROR_SENTINEL: str = _BRIDGE.ERROR_SENTINEL

# False = only log; True = open popup or Emacs buffer after processing
SHOW_POPUP_MODE = True

# True = if Emacs is reachable, show output info in a buffer instead of GTK popup
OPEN_IN_EMACS_IF_RUNNING = True


def is_emacs_running() -> bool:
    return OPEN_IN_EMACS_IF_RUNNING and _BRIDGE.is_emacs_server_reachable()


def open_results_in_emacs(items: list[tuple[str, str, str]]) -> bool:
    return _BRIDGE.open_results_in_emacs(items)


# ============================================
# RESULT POPUP
# ============================================

class ComfyResultWindow(Gtk.Window):
    def __init__(self, items: list[tuple[str, str, str]]):
        """items: list of (input_path, workflow_label, output_info)"""
        super().__init__(title="ComfyUI Result")
        self.set_default_size(620, 400)
        self.items = items
        self.index = 0
        self.closed = False
        self.connect("close-request", self.on_close_request)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for margin_fn in (
            root.set_margin_top,
            root.set_margin_bottom,
            root.set_margin_start,
            root.set_margin_end,
        ):
            margin_fn(14)
        self.set_child(root)

        self.meta_label = Gtk.Label(xalign=0, wrap=True)
        root.append(self.meta_label)

        scroller = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        self.text_view = Gtk.TextView(
            editable=False,
            cursor_visible=True,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
        )
        for pad_fn in (
            self.text_view.set_top_margin,
            self.text_view.set_bottom_margin,
            self.text_view.set_left_margin,
            self.text_view.set_right_margin,
        ):
            pad_fn(8)
        scroller.set_child(self.text_view)
        root.append(scroller)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        copy_btn = Gtk.Button(label="Copy Path")
        copy_btn.connect("clicked", self.on_copy)

        self.open_btn = Gtk.Button(label="Open")
        self.open_btn.connect("clicked", self.on_open)

        self.next_btn = Gtk.Button(css_classes=["suggested-action"])
        self.next_btn.connect("clicked", self.on_next)

        btn_box.append(copy_btn)
        btn_box.append(self.open_btn)
        btn_box.append(self.next_btn)
        root.append(btn_box)

        self.render_item()

    def on_close_request(self, *_):
        self.closed = True
        self.destroy()
        return True

    def render_item(self):
        input_path, workflow_label, output_info = self.items[self.index]
        counter = f" [{self.index + 1}/{len(self.items)}]" if len(self.items) > 1 else ""
        self.set_title(f"Comfy{counter} — {os.path.basename(input_path)}")
        self.meta_label.set_text(f"Workflow: {workflow_label}   |   Input: {input_path}")
        self.text_view.get_buffer().set_text(output_info)

        is_valid_output = (
            not output_info.startswith(ERROR_SENTINEL)
            and os.path.isfile(output_info)
        )
        self.open_btn.set_sensitive(is_valid_output)
        self.next_btn.set_label("Next" if self.index + 1 < len(self.items) else "Close")

    def on_copy(self, *_):
        buf = self.text_view.get_buffer()
        if buf.get_has_selection():
            start, end = buf.get_selection_bounds()
            text = buf.get_text(start, end, False)
        else:
            start, end = buf.get_bounds()
            text = buf.get_text(start, end, False)
        clipboard = Gdk.Display.get_default().get_clipboard()
        clipboard.set(text)

    def on_open(self, *_):
        _, _, output_info = self.items[self.index]
        if output_info.startswith(ERROR_SENTINEL):
            return
        if not os.path.isfile(output_info):
            return
        try:
            subprocess.Popen(
                ["xdg-open", output_info],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass

    def on_next(self, *_):
        if self.index + 1 < len(self.items):
            self.index += 1
            self.render_item()
        else:
            self.closed = True
            self.destroy()


def run_result_popup_without_app(items: list[tuple[str, str, str]]):
    os.environ.pop("DESKTOP_STARTUP_ID", None)
    os.environ.pop("XDG_ACTIVATION_TOKEN", None)
    stop_event, _ = _BRIDGE.start_sway_focus_guard()

    Gtk.init()
    win = ComfyResultWindow(items)
    win.set_visible(True)
    ctx = GLib.MainContext.default()
    try:
        while not win.closed:
            ctx.iteration(True)
    finally:
        _BRIDGE.stop_sway_focus_guard(stop_event)


def get_selected_files() -> list[str]:
    raw = os.environ.get("NAUTILUS_SCRIPT_SELECTED_FILE_PATHS", "")
    return [line.strip() for line in raw.splitlines() if line.strip()]


def main():
    if not WORKFLOW_OPTIONS:
        ui_dir = getattr(_BRIDGE, "UI_WORKFLOWS_DIR", "(unknown)")
        print(
            f"ERROR: No UI-format workflows found in {ui_dir}/. "
            f"The catalog is restricted to workflows with a UI source; "
            f"add a .json there and retry.",
            file=sys.stderr,
        )
        sys.exit(1)

    raw_files = get_selected_files()
    files = [f for f in raw_files if os.path.isfile(f) and _SERVER.is_image_file(f)]
    if not files:
        sys.exit(0)

    file_count = len(files)
    workflow, text_raw = _PROMPT_UI.run_workflow_dialog(
        application_id="local.kritomatic.nautilus.comfy",
        title_text=f"Comfy ({file_count} file{'s' if file_count != 1 else ''})",
        workflow_options=WORKFLOW_OPTIONS,
        text_workflows=TEXT_WORKFLOWS,
        default_workflow=DEFAULT_WORKFLOW,
        workflow_label_text="Workflow",
        text_placeholder="Text prompt for this workflow...",
        sway_guard_start=_BRIDGE.start_sway_focus_guard,
        sway_guard_stop=_BRIDGE.stop_sway_focus_guard,
    )
    if not workflow:
        sys.exit(0)

    text_prompt = text_raw if workflow in TEXT_WORKFLOWS else None

    results: list[tuple[str, str, str]] = []
    for filepath in files:
        try:
            output_path = _SERVER.run_workflow_for_image(
                filepath, workflow, text_prompt=text_prompt,
            )
            _SERVER.append_result_log(
                output_path, filepath, workflow,
                text_prompt=text_prompt, log_path=LOG_PATH,
            )
            results.append((filepath, workflow, output_path))
        except Exception as e:
            err = f"{ERROR_SENTINEL} {e}"
            _SERVER.append_result_log(
                err, filepath, workflow,
                text_prompt=text_prompt, log_path=LOG_PATH,
            )
            results.append((filepath, workflow, err))

    if SHOW_POPUP_MODE and results:
        if is_emacs_running() and open_results_in_emacs(results):
            return
        run_result_popup_without_app(results)


if __name__ == "__main__":
    main()