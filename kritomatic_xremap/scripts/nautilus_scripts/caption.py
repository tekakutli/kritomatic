#!/usr/bin/env python3
import importlib.util
import os
from pathlib import Path
import sys
import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk

_HERE = Path(__file__).resolve().parent
_BRIDGE_PATH = (_HERE / ".." / "caption_bridge.py").resolve()
_PROMPT_UI_PATH = (_HERE / ".." / "caption_prompt_ui.py").resolve()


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
_SERVER_MOD = _BRIDGE.load_caption_server()

CAPTION_LOG_PATH = getattr(_SERVER_MOD, "CAPTION_LOG_PATH", _BRIDGE.DEFAULT_CAPTION_LOG_PATH)

# False = append to /tmp/captions.txt only (no popup/flash); True = open popup or Emacs buffer
SHOW_POPUP_MODE = True

# True = if Emacs is running/reachable via emacsclient, open a new buffer instead of GTK popup
OPEN_IN_EMACS_IF_RUNNING = True

_RAW_PROMPTS: list[str] = list(getattr(_SERVER_MOD, "PROMPTS", {}).keys())
PROMPT_OPTIONS: list[str] = _BRIDGE.build_prompt_options(_RAW_PROMPTS)
QUESTION_PROMPTS: set[str] = set(getattr(_SERVER_MOD, "QUESTION_PROMPTS", set()))
DEFAULT_PROMPT: str = _BRIDGE.resolve_default_prompt(_SERVER_MOD, PROMPT_OPTIONS)


def is_emacs_running() -> bool:
    return OPEN_IN_EMACS_IF_RUNNING and _BRIDGE.is_emacs_server_reachable()


def open_captions_in_emacs(items: list[tuple[str, str, str]]) -> bool:
    return _BRIDGE.open_captions_in_emacs(items)


# ============================================
# RESULT POPUP
# ============================================

class CaptionResultWindow(Gtk.Window):
    def __init__(self, items: list[tuple[str, str, str]]):
        """items: list of (filepath, prompt_label, caption_text)"""
        super().__init__(title="Caption Result")
        self.set_default_size(540, 340)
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
        copy_btn = Gtk.Button(label="Copy")
        copy_btn.connect("clicked", self.on_copy)

        self.next_btn = Gtk.Button(css_classes=["suggested-action"])
        self.next_btn.connect("clicked", self.on_next)

        btn_box.append(copy_btn)
        btn_box.append(self.next_btn)
        root.append(btn_box)

        self.render_item()

    def on_close_request(self, *_):
        self.closed = True
        self.destroy()
        return True

    def render_item(self):
        filepath, prompt_label, caption_text = self.items[self.index]
        counter = f" [{self.index + 1}/{len(self.items)}]" if len(self.items) > 1 else ""
        self.set_title(f"Caption{counter} — {os.path.basename(filepath)}")
        self.meta_label.set_text(f"Prompt: {prompt_label}   |   File: {filepath}")
        self.text_view.get_buffer().set_text(caption_text)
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
    win = CaptionResultWindow(items)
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
    if not PROMPT_OPTIONS:
        print("ERROR: No prompts found in caption_server.py", file=sys.stderr)
        sys.exit(1)

    files = get_selected_files()
    if not files:
        sys.exit(0)

    file_count = len(files)
    prompt, question_raw = _PROMPT_UI.run_prompt_dialog(
        application_id="local.kritomatic.nautilus.caption",
        title_text=f"Caption ({file_count} file{'s' if file_count != 1 else ''})",
        prompt_options=PROMPT_OPTIONS,
        question_prompts=QUESTION_PROMPTS,
        default_prompt=DEFAULT_PROMPT,
        prompt_label_text="Prompt mode",
        question_placeholder="How many people on the picture?",
        sway_guard_start=_BRIDGE.start_sway_focus_guard,
        sway_guard_stop=_BRIDGE.stop_sway_focus_guard,
    )
    if not prompt:
        sys.exit(0)

    question = question_raw if prompt in QUESTION_PROMPTS else None
    prompt_text = _SERVER_MOD.get_prompt_text(prompt, question=question)
    if prompt_text is None:
        sys.exit(1)

    results: list[tuple[str, str, str]] = []
    for filepath in files:
        caption = _SERVER_MOD.caption_image_via_server(filepath, prompt_text)
        _SERVER_MOD.append_caption_log(
            caption,
            filepath,
            prompt,
            question=question,
            log_path=CAPTION_LOG_PATH,
        )
        results.append((filepath, prompt, caption))

    if SHOW_POPUP_MODE and results:
        if is_emacs_running() and open_captions_in_emacs(results):
            return
        run_result_popup_without_app(results)


if __name__ == "__main__":
    main()
