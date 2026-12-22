#!/usr/bin/env python3
"""Shared wofi prompt + optional question-input selector for caption GUIs."""
from __future__ import annotations

import os
import shutil
import subprocess
import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, Gtk  # noqa: E402

# Suffix appended in the wofi display (not in the internal prompt label)
# for prompts whose output is JSON. Lets the user filter the wofi list by
# typing "json" — every such prompt appears with this marker.
_JSON_SUFFIX = " [json]"


def _default_preferred_prompts() -> list[str]:
    """Fetch PREFERRED_PROMPTS from caption_bridge, or [] if unavailable."""
    try:
        from caption_bridge import PREFERRED_PROMPTS
    except Exception:
        return []
    return list(PREFERRED_PROMPTS)


def _default_json_prompts() -> set[str]:
    """Fetch JSON_PROMPTS from caption_server via caption_bridge, or empty set."""
    try:
        from caption_bridge import load_caption_server
        server = load_caption_server()
        return set(getattr(server, "JSON_PROMPTS", set()))
    except Exception:
        return set()


def _decorate_for_wofi(label: str, json_prompts: set[str]) -> str:
    """Return the wofi display string for a prompt label.

    Appends `_JSON_SUFFIX` when the label is in `json_prompts` so the
    user can filter by typing "json" in wofi.
    """
    return f"{label}{_JSON_SUFFIX}" if label in json_prompts else label


def _strip_wofi_decoration(text: str) -> str:
    """Remove the JSON suffix if present — reverse of _decorate_for_wofi."""
    if text.endswith(_JSON_SUFFIX):
        return text[:-len(_JSON_SUFFIX)]
    return text


def _ordered_prompts(
    prompt_options: list[str],
    preferred: list[str] | None = None,
    _default_prompt: str = "",
) -> list[str]:
    """Preferred prompts first (declared order), remainder sorted A→Z.

    If `preferred` is None, PREFERRED_PROMPTS is pulled from
    caption_bridge automatically so callers don't need to pass it.
    """
    if preferred is None:
        preferred = _default_preferred_prompts()

    available_set = set(prompt_options)
    ordered: list[str] = []
    seen: set[str] = set()

    for label in preferred:
        if label in available_set and label not in seen:
            ordered.append(label)
            seen.add(label)

    for label in sorted(prompt_options, key=str.casefold):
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


class _QuestionDialog(Gtk.ApplicationWindow):
    """GTK fallback for question entry when wofi dmenu returns empty."""

    def __init__(self, app: Gtk.Application, title_text: str, placeholder: str):
        super().__init__(application=app, title=title_text)
        self.set_default_size(420, -1)
        self.set_resizable(False)
        self.submitted = False
        self.question_text = ""

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for margin_fn in (
            box.set_margin_top,
            box.set_margin_bottom,
            box.set_margin_start,
            box.set_margin_end,
        ):
            margin_fn(16)
        self.set_child(box)

        box.append(Gtk.Label(label="Question (--question)", xalign=0))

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
        self.question_text = val
        self.submitted = True
        self.close()


def _prompt_question_gtk(application_id: str, title_text: str, placeholder: str) -> str | None:
    state: dict[str, _QuestionDialog] = {}

    def on_activate(app: Gtk.Application):
        win = _QuestionDialog(app, title_text=title_text, placeholder=placeholder)
        state["win"] = win
        win.present()

    app = Gtk.Application(
        application_id=application_id,
        flags=Gio.ApplicationFlags.NON_UNIQUE,
    )
    app.connect("activate", on_activate)
    app.run(None)

    win = state.get("win")
    if not win or not win.submitted or not win.question_text:
        return None
    return win.question_text


def run_prompt_dialog(
    *,
    application_id: str,
    title_text: str,
    prompt_options: list[str],
    question_prompts: set[str],
    default_prompt: str,
    preferred_prompts: list[str] | None = None,
    json_prompts: set[str] | None = None,
    prompt_label_text: str = "Prompt mode",
    question_placeholder: str = "Enter question for this image...",
    sway_guard_start=None,
    sway_guard_stop=None,
) -> tuple[str | None, str]:
    """Run the prompt selector dialog via wofi and return (selected_prompt, question_text).

    JSON prompts (those in caption_server.JSON_PROMPTS, fetched from
    caption_bridge if `json_prompts` is not passed) get a ` [json]`
    suffix in the wofi display. This makes them filterable — type "json"
    in wofi to see only prompts whose output is structured JSON and will
    auto-open the visualizer.

    The suffix is stripped from the returned prompt label — callers see
    clean values.
    """
    if not prompt_options:
        return None, ""

    if json_prompts is None:
        json_prompts = _default_json_prompts()

    os.environ.pop("DESKTOP_STARTUP_ID", None)
    os.environ.pop("XDG_ACTIVATION_TOKEN", None)
    stop_event = None
    if callable(sway_guard_start):
        stop_event, _ = sway_guard_start()

    try:
        ordered = _ordered_prompts(
            prompt_options, preferred_prompts, default_prompt
        )
        decorated = [_decorate_for_wofi(p, json_prompts) for p in ordered]
        rc, chosen = _run_wofi_dmenu(prompt=prompt_label_text, lines=decorated)
        if rc != 0 or not chosen:
            return None, ""

        # Strip the display suffix before matching against prompt_options.
        chosen_clean = _strip_wofi_decoration(chosen)
        selected_prompt = chosen_clean if chosen_clean in prompt_options else next(
            (p for p in prompt_options if p.strip() == chosen_clean.strip()),
            "",
        )
        if not selected_prompt:
            return None, ""

        if selected_prompt not in question_prompts:
            return selected_prompt, ""

        # Prompt needs a question — try wofi dmenu as text input first.
        q_rc, q_val = _run_wofi_dmenu(prompt=question_placeholder, lines=[])
        if q_rc == 0 and q_val:
            return selected_prompt, q_val
        if q_rc != 0:
            return None, ""

        # Wofi returned empty text — fall back to GTK entry.
        fallback_val = _prompt_question_gtk(
            application_id=application_id,
            title_text=title_text,
            placeholder=question_placeholder,
        )
        if not fallback_val:
            return None, ""
        return selected_prompt, fallback_val
    finally:
        if callable(sway_guard_stop):
            sway_guard_stop(stop_event)