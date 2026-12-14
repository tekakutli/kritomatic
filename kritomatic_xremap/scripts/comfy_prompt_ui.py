#!/usr/bin/env python3
"""Shared wofi workflow + optional text-input selector for ComfyUI GUIs."""
from __future__ import annotations

import os
import shutil
import subprocess
import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, Gtk  # noqa: E402


def _default_preferred_workflows() -> list[str]:
    """Fetch PREFERRED_WORKFLOWS from comfy_bridge, or [] if unavailable."""
    try:
        from comfy_bridge import PREFERRED_WORKFLOWS
    except Exception:
        return []
    return list(PREFERRED_WORKFLOWS)


def _ordered_workflows(
    workflow_options: list[str],
    preferred: list[str] | None = None,
    _default_workflow: str = "",
) -> list[str]:
    """Preferred workflows first (declared order), remainder sorted A→Z.

    If `preferred` is None, PREFERRED_WORKFLOWS is pulled from
    comfy_bridge automatically so callers don't need to pass it.
    """
    if preferred is None:
        preferred = _default_preferred_workflows()

    available_set = set(workflow_options)
    ordered: list[str] = []
    seen: set[str] = set()

    for label in preferred:
        if label in available_set and label not in seen:
            ordered.append(label)
            seen.add(label)

    for label in sorted(workflow_options, key=str.casefold):
        if label not in seen:
            ordered.append(label)
            seen.add(label)

    return ordered


def _run_wofi_dmenu(
    *,
    prompt: str,
    lines: list[str] | None = None,
    extra_args: list[str] | None = None,
) -> tuple[int, str]:
    wofi_bin = shutil.which("wofi")
    if not wofi_bin:
        raise FileNotFoundError("wofi not found in PATH")

    cmd = [
        wofi_bin,
        "--dmenu",
        "-i",
        "--sort-order=default",
        "-k",
        "/dev/null",
        "-p",
        prompt,
    ]
    if extra_args:
        cmd.extend(extra_args)

    input_payload = "\n".join(lines) + ("\n" if lines else "")
    proc = subprocess.run(
        cmd,
        input=input_payload,
        text=True,
        capture_output=True,
        check=False,
    )
    return proc.returncode, proc.stdout.strip()


class _TextPromptDialog(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application, title_text: str, placeholder: str):
        super().__init__(application=app, title=title_text)
        self.set_default_size(420, -1)
        self.set_resizable(False)
        self.submitted = False
        self.text_prompt = ""

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for margin_fn in (
            box.set_margin_top,
            box.set_margin_bottom,
            box.set_margin_start,
            box.set_margin_end,
        ):
            margin_fn(16)
        self.set_child(box)

        box.append(Gtk.Label(label="Text prompt (--text)", xalign=0))

        self.entry = Gtk.Entry(placeholder_text=placeholder)
        self.entry.connect("changed", self._on_changed)
        self.entry.connect("activate", self._on_submit)
        box.append(self.entry)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.connect("clicked", lambda *_: self.close())

        self.run_btn = Gtk.Button(label="Run", css_classes=["suggested-action"])
        self.run_btn.set_sensitive(False)
        self.run_btn.connect("clicked", self._on_submit)

        btn_box.append(cancel_btn)
        btn_box.append(self.run_btn)
        box.append(btn_box)

        self.entry.grab_focus()

    def _on_changed(self, *_):
        self.run_btn.set_sensitive(bool(self.entry.get_text().strip()))

    def _on_submit(self, *_):
        val = self.entry.get_text().strip()
        if not val:
            return
        self.text_prompt = val
        self.submitted = True
        self.close()


def _prompt_text_gtk(application_id: str, title_text: str, placeholder: str) -> str | None:
    state: dict[str, _TextPromptDialog] = {}

    def on_activate(app: Gtk.Application):
        win = _TextPromptDialog(app, title_text=title_text, placeholder=placeholder)
        state["win"] = win
        win.present()

    app = Gtk.Application(
        application_id=application_id,
        flags=Gio.ApplicationFlags.NON_UNIQUE,
    )
    app.connect("activate", on_activate)
    app.run(None)

    win = state.get("win")
    if not win or not win.submitted or not win.text_prompt:
        return None
    return win.text_prompt


def run_workflow_dialog(
    *,
    application_id: str,
    title_text: str,
    workflow_options: list[str],
    text_workflows: set[str],
    default_workflow: str,
    preferred_workflows: list[str] | None = None,
    workflow_label_text: str = "Workflow",
    text_placeholder: str = "Enter text prompt for this workflow...",
    sway_guard_start=None,
    sway_guard_stop=None,
) -> tuple[str | None, str]:
    """Run the workflow selector dialog via wofi and return (selected_workflow, text_prompt)."""
    if not workflow_options:
        return None, ""

    os.environ.pop("DESKTOP_STARTUP_ID", None)
    os.environ.pop("XDG_ACTIVATION_TOKEN", None)
    stop_event = None
    if callable(sway_guard_start):
        stop_event, _ = sway_guard_start()

    try:
        ordered = _ordered_workflows(
            workflow_options, preferred_workflows, default_workflow
        )
        rc, chosen = _run_wofi_dmenu(prompt=workflow_label_text, lines=ordered)
        if rc != 0 or not chosen:
            return None, ""

        selected_workflow = chosen if chosen in workflow_options else next(
            (w for w in workflow_options if w.strip() == chosen),
            "",
        )
        if not selected_workflow:
            return None, ""

        if selected_workflow not in text_workflows:
            return selected_workflow, ""

        text_rc, text_val = _run_wofi_dmenu(prompt=text_placeholder, lines=[])
        if text_rc == 0 and text_val:
            return selected_workflow, text_val
        if text_rc != 0:
            return None, ""

        fallback_val = _prompt_text_gtk(
            application_id=application_id,
            title_text=title_text,
            placeholder=text_placeholder,
        )
        if not fallback_val:
            return None, ""
        return selected_workflow, fallback_val
    finally:
        if callable(sway_guard_stop):
            sway_guard_stop(stop_event)
