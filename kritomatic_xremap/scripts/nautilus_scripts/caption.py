#!/usr/bin/env python3
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk

CAPTION_SERVER = (Path(__file__).resolve().parent / ".." / "caption_server.py").resolve()
CAPTION_LOG_PATH = "/tmp/captions.txt"

# False = append to /tmp/captions.txt only (no popup/flash); True = open popup or Emacs buffer
SHOW_POPUP_MODE = True

# True = if Emacs is running/reachable via emacsclient, open a new buffer instead of GTK popup
OPEN_IN_EMACS_IF_RUNNING = True

# Add or remove prompt labels here to control their front-of-list order in the dropdown.
# Missing labels in caption_server.py are skipped safely; duplicates are avoided.
PREFERRED_PROMPTS: list[str] = [
    "Questionary",
    "Text Extractor",
]


def load_caption_server_module():
    spec = importlib.util.spec_from_file_location("caption_server_mod", str(CAPTION_SERVER))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load caption_server from {CAPTION_SERVER}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build_prompt_options(available_prompts: list[str], preferred: list[str]) -> list[str]:
    available_set = set(available_prompts)
    ordered: list[str] = []
    seen: set[str] = set()

    for label in preferred:
        if label in available_set and label not in seen:
            ordered.append(label)
            seen.add(label)

    for label in available_prompts:
        if label not in seen:
            ordered.append(label)
            seen.add(label)

    return ordered


_SERVER_MOD = load_caption_server_module()
_RAW_PROMPTS: list[str] = list(getattr(_SERVER_MOD, "PROMPTS", {}).keys())
PROMPT_OPTIONS: list[str] = build_prompt_options(_RAW_PROMPTS, PREFERRED_PROMPTS)
QUESTION_PROMPTS: set[str] = set(getattr(_SERVER_MOD, "QUESTION_PROMPTS", set()))
DEFAULT_PROMPT: str = (
    PROMPT_OPTIONS[0]
    if PREFERRED_PROMPTS and PROMPT_OPTIONS and PROMPT_OPTIONS[0] == PREFERRED_PROMPTS[0]
    else getattr(_SERVER_MOD, "DEFAULT_PROMPT_LABEL", "")
)


# ============================================
# EMACS BUFFER INTEGRATION (OPTIONAL)
# ============================================

def is_emacs_running() -> bool:
    if not OPEN_IN_EMACS_IF_RUNNING:
        return False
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
        if res.returncode == 0:
            return True
    except Exception:
        pass

    return False


def _elisp_quote(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def open_captions_in_emacs(items: list[tuple[str, str, str]]) -> bool:
    """Create a new buffer per result in the running Emacs server; return True on success."""
    if not items or shutil.which("emacsclient") is None:
        return False

    try:
        for idx, (filepath, prompt_label, caption_text) in enumerate(items, 1):
            buf_name = f"*Caption [{idx}/{len(items)}]: {os.path.basename(filepath)}*"
            header = f"File:   {filepath}\nPrompt: {prompt_label}\n{'-' * 60}\n\n"
            body = f"{header}{caption_text}\n"

            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                prefix="nautilus_caption_",
                suffix=".txt",
                delete=False,
            ) as tmp:
                tmp.write(body)
                tmp_path = tmp.name

            q_buf = _elisp_quote(buf_name)
            q_tmp = _elisp_quote(tmp_path)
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


# ============================================
# DIALOGS & POPUP
# ============================================

class CaptionDialog(Gtk.ApplicationWindow):
    def __init__(self, app, file_count: int):
        super().__init__(
            application=app,
            title=f"Caption ({file_count} file{'s' if file_count != 1 else ''})",
        )
        self.set_default_size(400, -1)
        self.set_resizable(False)
        self.submitted = False
        self.selected_prompt = None
        self.question_text = ""

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        box.set_margin_start(16)
        box.set_margin_end(16)
        self.set_child(box)

        prompt_label = Gtk.Label(label="Prompt mode", xalign=0)
        box.append(prompt_label)

        self.dropdown = Gtk.DropDown.new_from_strings(PROMPT_OPTIONS)
        if DEFAULT_PROMPT in PROMPT_OPTIONS:
            self.dropdown.set_selected(PROMPT_OPTIONS.index(DEFAULT_PROMPT))
        self.dropdown.connect("notify::selected", self.on_prompt_changed)
        box.append(self.dropdown)

        self.question_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        q_label = Gtk.Label(label="Question (--question)", xalign=0)
        self.entry = Gtk.Entry(placeholder_text="How many people on the picture?")
        self.entry.connect("changed", self.update_submit_state)
        self.entry.connect("activate", self.on_activate_entry)
        self.question_box.append(q_label)
        self.question_box.append(self.entry)
        box.append(self.question_box)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.connect("clicked", lambda *_: self.close())

        self.run_btn = Gtk.Button(label="Run", css_classes=["suggested-action"])
        self.run_btn.connect("clicked", self.on_run_clicked)

        btn_box.append(cancel_btn)
        btn_box.append(self.run_btn)
        box.append(btn_box)

        self.on_prompt_changed()

    def current_prompt(self) -> str:
        idx = self.dropdown.get_selected()
        if idx < 0 or idx >= len(PROMPT_OPTIONS):
            return PROMPT_OPTIONS[0] if PROMPT_OPTIONS else ""
        return PROMPT_OPTIONS[idx]

    def needs_question(self) -> bool:
        return self.current_prompt() in QUESTION_PROMPTS

    def on_prompt_changed(self, *_):
        show_q = self.needs_question()
        self.question_box.set_visible(show_q)
        if show_q:
            self.entry.grab_focus()
        self.update_submit_state()

    def update_submit_state(self, *_):
        if not self.needs_question():
            self.run_btn.set_sensitive(True)
            return
        has_question = bool(self.entry.get_text().strip())
        self.run_btn.set_sensitive(has_question)

    def on_activate_entry(self, *_):
        if self.run_btn.get_sensitive():
            self.on_run_clicked()

    def on_run_clicked(self, *_):
        self.selected_prompt = self.current_prompt()
        self.question_text = self.entry.get_text().strip()
        if self.needs_question() and not self.question_text:
            return
        self.submitted = True
        self.close()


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
        for margin_attr in (
            "set_margin_top",
            "set_margin_bottom",
            "set_margin_start",
            "set_margin_end",
        ):
            getattr(root, margin_attr)(14)
        self.set_child(root)

        self.meta_label = Gtk.Label(xalign=0, wrap=True)
        root.append(self.meta_label)

        scroller = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        self.text_view = Gtk.TextView(
            editable=False,
            cursor_visible=True,
            wrap_mode=Gtk.WrapMode.WORD_CHAR,
        )
        for pad_attr in (
            "set_top_margin",
            "set_bottom_margin",
            "set_left_margin",
            "set_right_margin",
        ):
            getattr(self.text_view, pad_attr)(8)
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
    stop_event, _ = start_sway_focus_guard()

    Gtk.init()
    win = CaptionResultWindow(items)
    win.set_visible(True)
    ctx = GLib.MainContext.default()
    try:
        while not win.closed:
            ctx.iteration(True)
    finally:
        stop_sway_focus_guard(stop_event)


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

    state: dict[str, CaptionDialog] = {}

    def on_activate_prompt(app):
        win = CaptionDialog(app, len(files))
        state["win"] = win
        win.present()

    prompt_app = Gtk.Application(
        application_id="local.kritomatic.nautilus.caption",
        flags=Gio.ApplicationFlags.NON_UNIQUE,
    )
    prompt_app.connect("activate", on_activate_prompt)
    prompt_app.run(None)

    win = state.get("win")
    if not win or not win.submitted or not win.selected_prompt:
        sys.exit(0)

    prompt = win.selected_prompt
    question = win.question_text if prompt in QUESTION_PROMPTS else None
    prompt_text = _SERVER_MOD.get_prompt_text(prompt, question=question)
    if prompt_text is None:
        sys.exit(1)

    log_path = getattr(_SERVER_MOD, "CAPTION_LOG_PATH", CAPTION_LOG_PATH)
    results: list[tuple[str, str, str]] = []

    for filepath in files:
        caption = _SERVER_MOD.caption_image_via_server(filepath, prompt_text)
        _SERVER_MOD.append_caption_log(
            caption,
            filepath,
            prompt,
            question=question,
            log_path=log_path,
        )
        results.append((filepath, prompt, caption))

    if SHOW_POPUP_MODE and results:
        if is_emacs_running() and open_captions_in_emacs(results):
            return
        run_result_popup_without_app(results)


if __name__ == "__main__":
    main()
