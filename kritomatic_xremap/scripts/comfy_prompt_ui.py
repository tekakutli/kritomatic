#!/usr/bin/env python3
"""Shared GTK4 workflow + optional text-input selector for ComfyUI GUIs."""
from __future__ import annotations

import os
import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, Gtk  # noqa: E402


class WorkflowSelectionDialog(Gtk.ApplicationWindow):
    def __init__(
        self,
        app: Gtk.Application,
        title_text: str,
        workflow_options: list[str],
        text_workflows: set[str],
        default_workflow: str,
        workflow_label_text: str = "Workflow",
        text_placeholder: str = "Enter text prompt for this workflow...",
    ):
        super().__init__(application=app, title=title_text)
        self.workflow_options = workflow_options
        self.text_workflows = text_workflows
        self.set_default_size(420, -1)
        self.set_resizable(False)
        self.submitted = False
        self.selected_workflow: str | None = None
        self.text_prompt: str = ""

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for margin_fn in (
            box.set_margin_top,
            box.set_margin_bottom,
            box.set_margin_start,
            box.set_margin_end,
        ):
            margin_fn(16)
        self.set_child(box)

        box.append(Gtk.Label(label=workflow_label_text, xalign=0))

        self.dropdown = Gtk.DropDown.new_from_strings(self.workflow_options)
        if default_workflow in self.workflow_options:
            self.dropdown.set_selected(self.workflow_options.index(default_workflow))
        self.dropdown.connect("notify::selected", self.on_workflow_changed)
        box.append(self.dropdown)

        self.text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.entry = Gtk.Entry(placeholder_text=text_placeholder)
        self.entry.connect("changed", self.update_submit_state)
        self.entry.connect("activate", self.on_activate_entry)
        self.text_box.append(Gtk.Label(label="Text prompt (--text)", xalign=0))
        self.text_box.append(self.entry)
        box.append(self.text_box)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.connect("clicked", lambda *_: self.close())

        self.run_btn = Gtk.Button(label="Run", css_classes=["suggested-action"])
        self.run_btn.connect("clicked", self.on_run_clicked)

        btn_box.append(cancel_btn)
        btn_box.append(self.run_btn)
        box.append(btn_box)

        self.on_workflow_changed()

    def current_workflow(self) -> str:
        idx = self.dropdown.get_selected()
        if idx < 0 or idx >= len(self.workflow_options):
            return self.workflow_options[0] if self.workflow_options else ""
        return self.workflow_options[idx]

    def needs_text(self) -> bool:
        return self.current_workflow() in self.text_workflows

    def on_workflow_changed(self, *_):
        show_t = self.needs_text()
        self.text_box.set_visible(show_t)
        if show_t:
            self.entry.grab_focus()
        self.update_submit_state()

    def update_submit_state(self, *_):
        self.run_btn.set_sensitive(
            True if not self.needs_text() else bool(self.entry.get_text().strip())
        )

    def on_activate_entry(self, *_):
        if self.run_btn.get_sensitive():
            self.on_run_clicked()

    def on_run_clicked(self, *_):
        self.selected_workflow = self.current_workflow()
        self.text_prompt = self.entry.get_text().strip()
        if self.needs_text() and not self.text_prompt:
            return
        self.submitted = True
        self.close()


def run_workflow_dialog(
    *,
    application_id: str,
    title_text: str,
    workflow_options: list[str],
    text_workflows: set[str],
    default_workflow: str,
    workflow_label_text: str = "Workflow",
    text_placeholder: str = "Enter text prompt for this workflow...",
    sway_guard_start=None,
    sway_guard_stop=None,
) -> tuple[str | None, str]:
    """Run the workflow selector dialog and return (selected_workflow, text_prompt)."""
    if not workflow_options:
        return None, ""

    os.environ.pop("DESKTOP_STARTUP_ID", None)
    os.environ.pop("XDG_ACTIVATION_TOKEN", None)
    stop_event = None
    if callable(sway_guard_start):
        stop_event, _ = sway_guard_start()

    state: dict[str, WorkflowSelectionDialog] = {}

    def on_activate(app: Gtk.Application):
        win = WorkflowSelectionDialog(
            app,
            title_text=title_text,
            workflow_options=workflow_options,
            text_workflows=text_workflows,
            default_workflow=default_workflow,
            workflow_label_text=workflow_label_text,
            text_placeholder=text_placeholder,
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
    if not win or not win.submitted or not win.selected_workflow:
        return None, ""

    t = win.text_prompt if win.selected_workflow in text_workflows else ""
    return win.selected_workflow, t