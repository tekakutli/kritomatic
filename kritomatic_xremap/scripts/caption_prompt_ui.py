#!/usr/bin/env python3
"""Shared GTK4 prompt + optional question selector for caption GUIs."""
from __future__ import annotations

import os
import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, Gtk  # noqa: E402


class PromptSelectionDialog(Gtk.ApplicationWindow):
    def __init__(
        self,
        app: Gtk.Application,
        title_text: str,
        prompt_options: list[str],
        question_prompts: set[str],
        default_prompt: str,
        prompt_label_text: str = "Prompt mode",
        question_placeholder: str = "Enter question for this image...",
    ):
        super().__init__(application=app, title=title_text)
        self.prompt_options = prompt_options
        self.question_prompts = question_prompts
        self.set_default_size(420, -1)
        self.set_resizable(False)
        self.submitted = False
        self.selected_prompt: str | None = None
        self.question_text: str = ""

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for margin_fn in (
            box.set_margin_top,
            box.set_margin_bottom,
            box.set_margin_start,
            box.set_margin_end,
        ):
            margin_fn(16)
        self.set_child(box)

        box.append(Gtk.Label(label=prompt_label_text, xalign=0))

        self.dropdown = Gtk.DropDown.new_from_strings(self.prompt_options)
        if default_prompt in self.prompt_options:
            self.dropdown.set_selected(self.prompt_options.index(default_prompt))
        self.dropdown.connect("notify::selected", self.on_prompt_changed)
        box.append(self.dropdown)

        self.question_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.entry = Gtk.Entry(placeholder_text=question_placeholder)
        self.entry.connect("changed", self.update_submit_state)
        self.entry.connect("activate", self.on_activate_entry)
        self.question_box.append(Gtk.Label(label="Question (--question)", xalign=0))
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
        if idx < 0 or idx >= len(self.prompt_options):
            return self.prompt_options[0] if self.prompt_options else ""
        return self.prompt_options[idx]

    def needs_question(self) -> bool:
        return self.current_prompt() in self.question_prompts

    def on_prompt_changed(self, *_):
        show_q = self.needs_question()
        self.question_box.set_visible(show_q)
        if show_q:
            self.entry.grab_focus()
        self.update_submit_state()

    def update_submit_state(self, *_):
        self.run_btn.set_sensitive(
            True if not self.needs_question() else bool(self.entry.get_text().strip())
        )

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


def run_prompt_dialog(
    *,
    application_id: str,
    title_text: str,
    prompt_options: list[str],
    question_prompts: set[str],
    default_prompt: str,
    prompt_label_text: str = "Prompt mode",
    question_placeholder: str = "Enter question for this image...",
    sway_guard_start=None,
    sway_guard_stop=None,
) -> tuple[str | None, str]:
    """Run the prompt selector dialog and return (selected_prompt, question_text)."""
    if not prompt_options:
        return None, ""

    os.environ.pop("DESKTOP_STARTUP_ID", None)
    os.environ.pop("XDG_ACTIVATION_TOKEN", None)
    stop_event = None
    if callable(sway_guard_start):
        stop_event, _ = sway_guard_start()

    state: dict[str, PromptSelectionDialog] = {}

    def on_activate(app: Gtk.Application):
        win = PromptSelectionDialog(
            app,
            title_text=title_text,
            prompt_options=prompt_options,
            question_prompts=question_prompts,
            default_prompt=default_prompt,
            prompt_label_text=prompt_label_text,
            question_placeholder=question_placeholder,
        )
        state["win"] = win
        win.present()

    app = Gtk.Application(
        application_id=application_id,
        flags=Gio.ApplicationFlags.NON_UNIQUE,
    )
    app.connect("activate", on_activate)
    try:
        app.run(None)
    finally:
        if callable(sway_guard_stop):
            sway_guard_stop(stop_event)

    win = state.get("win")
    if not win or not win.submitted or not win.selected_prompt:
        return None, ""

    q = win.question_text if win.selected_prompt in question_prompts else ""
    return win.selected_prompt, q
