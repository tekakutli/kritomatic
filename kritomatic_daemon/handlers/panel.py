"""
Panel description handler.

Owns the panel's *content*: the machine-readable description that every
frontend (the Krita docker, the browser panel, the Emacs client)
renders. The description is a list of sections; each section is a
metadata strip, a form, a workflow-bar, or a set of action buttons.

Two config models
=================
  * **Command fields** — carry a `set_command`; the docker sends the
    command on edit. Used for state the daemon owns (run options,
    workflow picker, intercept toggle).

  * **Config fields** — carry a `config_path` into the v2 config dict
    (resources/params/crop/paste). The docker watches these for edits
    and pushes a full `comfy_apply_config` on a 150 ms debounce.

Workflow bar
============
The `workflow-bar` section kind renders the workflow picker and the
Load / Save-config buttons on one row. Kept as its own section kind
rather than a form+actions pair so the renderer can layout them
together (picker stretches, buttons hug the right edge).

Autoload on comfy_load
======================
`comfy_load` autoloads `panel_configs/<slug>.json` if it exists. The
providers here read `_active_config` to populate field values, so
autoloaded values appear in the panel with no extra work on this side.

Slot extraction failure
=======================
When `comfy_load` could not extract slots (duplicate @-name or
`_meta.title`), the panel has no fields to render, but it is not
broken — the graph is loaded.  `WorkflowMetadataProvider` renders a
red "Slot error" line so the user sees *why* the form is empty
instead of a silently blank panel.

Composite (row) fields
======================
A field with `type: "row"` is a composite: one row containing N
sub-widgets laid out horizontally. Each sub-widget carries its own
`key`, `config_path`, and (optionally) `visible_when` / `stretch` /
`kind_hint`. Both renderers register the sub-widgets as ordinary
leaf fields keyed by their own key; the composite key itself is only
the row's label.

Used by ResourcesProvider so each resource renders as
    @thecanvas    [ global/active/layer ▼ ]   [ thecanvas________ ]
on one line, with the layer-name input shown only when the dropdown
is "layer".

Playground-claimed resources
============================
A registered playground may declare slots that shadow workflow
resource slots of the same `@`-name.  For example, inpaint registers
`@thecanvas`, `@thecontext`, and `@theselection` — the playground
itself drives what those resources point at, and duplicates in the
Resources section would be a second source of truth for the same
input.  This produces exactly the bug that "hide the field, keep the
value working" is meant to prevent: user edits the Resources field,
the playground overrides it on the next sync, no visible error.

`ResourcesProvider` therefore drops any resource slot whose name is
claimed by a registered playground's `layer_slots[].id`.  The claimed
values still flow through `comfy_apply_config` (they retain whatever
the saved panel config had), but the UI no longer exposes them for
editing.  If *every* workflow resource is claimed, the Resources
section disappears entirely rather than rendering as an empty box.

The docker's Playgrounds section renders the corresponding row for
slots that are not marked `managed_by_playground: True` — see
`_update_playgrounds` in `panel/docker.py`.

Playground-claimed parameters
=============================
The same mechanism applies to *parameters*.  A registered playground
may declare one or more param names it owns (via `param_slots` on
register; see `handlers/playgrounds.py`'s PARAM SLOTS).  Those names
disappear from the Parameters section, and if every workflow
parameter is claimed the section is suppressed entirely — same rule
as Resources.

The claimed values are not shown *anywhere* the user can edit them.
They are provided by the playground's `/params` route at generation
time and substituted into the graph by
`comfyui_generation._fetch_playground_params`.  Nothing on the
docker side has to know or care: the values are simply absent from
`comfy_apply_config` payloads because there's no widget to collect
them from.

Playground-claimed control params
=================================
`control_params` are a third claimant kind, parallel to
`param_slots`.  They are pipeline-routing hints (e.g. `DESTINATION`)
owned by the daemon's registry, edited from the docker's Playground
Input section, and never substituted into the graph.  They still
need to be hidden from the Parameters section, because a workflow
might happen to declare a graph primitive of the same name and the
playground's value would silently override it at generation time.
`_claimed_param_names` folds `control_params` into the same set it
builds from `param_slots`, so both kinds disappear from Parameters
under the same rule.

Layer alias kind hints
======================
Each resource slot has a `kind` from `comfyui_inspect`'s resource
extractor: `"image"` for `LoadImage`, `"mask"` for `LoadImageMask`.
`ResourcesProvider` propagates that as `kind_hint` on the layer-name
sub-field, which tells the docker to render an editable
`_LayerComboBox` populated with layers of that kind (image-bearing
vs transparency/selection masks) and ordered by the recent-alias
list. Fields without `kind_hint` continue to render as plain
`QLineEdit`s.

Hidden fields (`visible: false`)
================================
A field carrying `visible: false` is created by both renderers but
not shown to the user. Its widget still exists (and its current
value is still read by `build_config_from_widgets`), so the field is
still submitted to `comfy_apply_config`. Only the UI row is hidden.

This capability is not used by any daemon-side provider today.  It
exists so that a *client* (the docker or the web panel) can mark
fields as hidden when it applies a local display filter — the
Parameters prefix filter being the one such filter today.  Each
client filters its own copy of the description before passing it to
the renderer, so the daemon emits all fields unconditionally.

Param prefix filter (client-side)
=================================
The Parameters section carries a "Filter prefix" text field at the
top with `local_handler: "param_prefix_filter"`.  That field has no
`set_command` — it is not routed through the daemon.  Each client
(docker, web panel) registers a local handler for that name, stores
the current prefix in its own settings (QSettings on the docker
side, localStorage on the web side, keyed by workflow name), and
applies the filter to its local copy of the description before
rendering.  The daemon never sees the prefix, which means docker and
web panel can filter independently without interfering.

When a workflow changes, each client restores its saved prefix for
that workflow.  The config file does not carry the prefix — a
display preference in a shared, daemon-owned file would let one
client's choice leak into another client's UI.

Crop section removed
====================
The Crop section (`context`, `padding`) was removed because neither
field can influence an inpaint run.  Rule 1 of `_determine_crop_bounds`
reads `@thecontext`'s bbox and ignores `[crop]`.  Rule 2 only fires for
`source="global"` resources, which the user's workflows do not use.
The daemon still honors `[crop]` in config files and CLI batches —
`comfy_apply_config` validates and normalizes it — the fields just
are not surfaced in the panel.  This keeps the file format
backward-compatible while removing noise from the UI.

Paste section: name + batch mode only
=====================================
`x`, `y`, and `resize_canvas` used to be exposed here.  They are gone
from the panel because none of them can influence an inpaint run:
the paste origin is `crop_bounds[0..1] + (x, y)`, and `crop_bounds`
comes from `@thecontext`'s bbox — pasting at that origin is already
exact, so `x = y = 0` is the only correct value.  `resize_canvas`
only matters for dimension-changing workflows; inpaint preserves
dimensions.  The daemon still honors all three fields if a config
file sets them; they are just not exposed in the panel.

`name` and `batch_mode` stay because they *can* matter the day a
workflow produces more than one image per run (naming the pasted
layers; choosing between stack-as-layers and import-as-animation).

Intercept toggle
================
"Route via interceptor" lives in the **Run options** section,
alongside timeout / count / seed — it is a run-time routing decision,
so it belongs with the other per-run switches, not in its own
section.

The field has `set_command`, not `config_path`: the toggle is
daemon-owned state, not a per-client display preference.  It is
rendered only when the daemon reports an `intercept` block in
`comfy_status` — older daemon builds without intercept mode simply
hide it.  Because it is a `set_command` field, its edits are not
included in `build_config_from_widgets` and therefore do not trigger
the debounced `comfy_apply_config` path.  The daemon command
(`comfy_set_intercept --enabled <bool>`) fires directly.

The field's appearance does not depend on whether a workflow is
loaded — a user can pre-configure the mode before their first Run.
"""

from __future__ import annotations

import hashlib
import json
import threading
from typing import Callable, Optional

from ..decorators import command, AutoDispatchHandler
from .comfyui_types import _WORKFLOW_DIR


PANEL_ID = "kritomatic_main"
PANEL_TITLE = "Kritomatic"


# ============================================================================
#  Description builder
# ============================================================================

class PanelDescriptionBuilder:
    def __init__(self):
        self.sections: list = []

    def add_section(self, section: dict) -> None:
        self.sections.append(section)


_STRUCTURE_FIELD_KEYS = (
    "key", "type", "options", "visible_when", "visible",
    "set_command", "arg_key", "kind_hint", "local_handler",
    "config_path", "no_sync",
)

# Sub-fields contribute to the structure hash only by their *shape*
# (key, type, options, config_path, visibility rule, stretch,
# kind_hint, local_handler) — never by their current value. Otherwise
# a value change would produce a new structure_id and defeat the
# sync-in-place optimization in both renderers.
#
# `kind_hint`, `visible`, and `local_handler` are *shape*, not value:
# whether a text field renders as a plain QLineEdit or as a
# _LayerComboBox, whether it is hidden behind a `visible: false`, and
# whether a commit routes through the daemon or a client-local
# handler, are all decided at rebuild time. Switching any at runtime
# requires the tree to be rebuilt. So a change to any of them must
# change structure_id.
_STRUCTURE_SUBFIELD_KEYS = (
    "key", "type", "options", "visible_when", "visible",
    "config_path", "kind_hint", "stretch", "local_handler",
)


def _field_structure(f: dict) -> dict:
    out = {k: f.get(k) for k in _STRUCTURE_FIELD_KEYS}
    subs = f.get("sub_fields")
    if isinstance(subs, list):
        out["sub_fields"] = [
            {k: sf.get(k) for k in _STRUCTURE_SUBFIELD_KEYS}
            for sf in subs if isinstance(sf, dict)
        ]
    return out


def _finalize_description(sections: list) -> dict:
    structure_src = []
    for s in sections:
        # Metadata sections display volatile runtime state:
        # active-batch counts, intercepted-batch counts, slot errors.
        # The *presence* of those fields toggles as batches start and
        # finish, which used to feed back into structure_id and cause
        # the docker to tear down and rebuild its widget tree on every
        # run start / run end.  That rebuild is what flashes the whole
        # Krita window (the docker's height changes during rebuild,
        # which reflows the main window).
        #
        # Excluding metadata fields from the hash means an appearing /
        # disappearing "Active batches: 1" line does not change
        # structure_id.  The fields still render on the next panel
        # push — nothing is suppressed from display, only from the
        # rebuild trigger.  The metadata section itself (id / kind)
        # remains hashed, so loading or unloading a workflow still
        # rebuilds as expected.
        is_metadata = s.get("kind") == "metadata"
        structure_src.append({
            "id": s.get("id"),
            "kind": s.get("kind"),
            "title": s.get("title"),
            "commit": s.get("commit"),
            "fields": (
                []
                if is_metadata
                else [_field_structure(f) for f in (s.get("fields") or [])]
            ),
            "items": s.get("items"),
        })
    digest = hashlib.sha1(
        json.dumps(structure_src, sort_keys=True).encode("utf-8")
    ).hexdigest()[:12]
    return {
        "id": PANEL_ID,
        "title": PANEL_TITLE,
        "structure_id": digest,
        "sections": sections,
    }


# ============================================================================
#  Providers
# ============================================================================

class WorkflowPickerProvider:
    """The workflow picker + Load + Save-config buttons, on one row.

    Replaces the previous form section that only carried the picker.
    Load and Save-config moved here from `run-actions` because they
    operate on the current workflow's config file, not on execution
    state.
    """

    def contribute(self, builder, ctx):
        status = ctx.get("comfy_status") or {}
        current = status.get("workflow") or ""

        try:
            slugs = sorted(p.stem for p in _WORKFLOW_DIR.glob("*.json"))
        except OSError:
            slugs = []

        if not slugs:
            picker_field = {
                "key": "workflow-name",
                "label": "Name",
                "type": "text",
                "value": "",
                "set_command": {"type": "comfy_load"},
                "arg_key": "name",
            }
        else:
            selected = current if current in slugs else slugs[0]
            picker_field = {
                "key": "workflow-name",
                "label": "Name",
                "type": "select",
                "options": slugs,
                "value": selected,
                "set_command": {"type": "comfy_load"},
                "arg_key": "name",
            }

        builder.add_section({
            "id": "workflow-picker",
            "kind": "workflow-bar",
            "title": "Workflow",
            "fields": [picker_field],
            "items": [
                {
                    "key": "load",
                    "label": "Load",
                    "command": {"type": "comfy_load"},
                    "collect": {"workflow-name": "name"},
                },
                {
                    "key": "save_config",
                    "label": "Save config",
                    "command": {"type": "comfy_save_config"},
                },
            ],
        })


class WorkflowMetadataProvider:
    """Workflow identity, source, output-node count, slot error,
    active-batch count. Rendered only when a workflow is loaded."""

    def contribute(self, builder, ctx):
        status = ctx.get("comfy_status") or {}
        if not status.get("workflow"):
            return
        fields = [{
            "label": "Workflow",
            "value": status.get("workflow", ""),
            "emphasis": "strong",
        }]
        if status.get("workflow_source"):
            fields.append({
                "label": "Source",
                "value": status["workflow_source"],
                "emphasis": "dim",
            })
        output_nodes = status.get("workflow_output_nodes") or {}
        if output_nodes:
            fields.append({
                "label": "Output nodes",
                "value": str(len(output_nodes)),
                "emphasis": "dim",
            })
        if status.get("workflow_slot_error"):
            fields.append({
                "label": "Slot error",
                "value": status["workflow_slot_error"],
                "emphasis": "danger",
            })
        active_batches = status.get("active_batches") or []
        if active_batches:
            fields.append({
                "label": "Active batches",
                "value": str(len(active_batches)),
                "emphasis": "dim",
            })
        intercepted = status.get("intercepted_batches") or []
        if intercepted:
            fields.append({
                "label": "Intercepted",
                "value": str(len(intercepted)) + " pending",
                "emphasis": "dim",
            })
        builder.add_section({
            "id": "workflow",
            "kind": "metadata",
            "title": None,
            "fields": fields,
        })


def _claimed_resource_names(playgrounds: list) -> set:
    """Return every `@`-name claimed by any registered playground.

    Walks each registration's `layer_slots[].id`.  `managed_by_playground`
    does not matter here — the daemon hides any `@`-name a playground
    claims, whether or not that playground exposes a UI row for it.
    The playground that claims a slot is the sole source of truth for
    that resource's value, so a duplicate field in Resources would be
    an editing trap.
    """
    out: set = set()
    for p in playgrounds or ():
        if not isinstance(p, dict):
            continue
        for slot in (p.get("layer_slots") or ()):
            if isinstance(slot, dict):
                sid = slot.get("id")
                if isinstance(sid, str) and sid.startswith("@"):
                    out.add(sid)
    return out


def _claimed_param_names(playgrounds: list) -> set:
    """Return every parameter name claimed by any registered playground.

    Walks each registration's `param_slots` (flat list of names) **and
    `control_params` (list of `{name, ...}` dicts)**.  Claimed names
    disappear from the Parameters section, and if every workflow
    param is claimed the section is suppressed entirely.

    Folding `control_params` in here is what keeps a graph Primitive
    that happens to share a control-param name (e.g. a workflow that
    declares its own `DESTINATION` primitive) from being shown in
    Parameters while the daemon's registry silently overrides its
    value at generation time.  The daemon's registry is the sole
    source of truth for a control param; the workflow primitive, if
    one exists, must not be user-editable.

    See the module docstring, "Playground-claimed parameters" and
    "Playground-claimed control params".
    """
    out: set = set()
    for p in playgrounds or ():
        if not isinstance(p, dict):
            continue
        for name in (p.get("param_slots") or ()):
            if isinstance(name, str) and name:
                out.add(name)
        for cp in (p.get("control_params") or ()):
            if isinstance(cp, dict):
                name = cp.get("name")
                if isinstance(name, str) and name:
                    out.add(name)
    return out


class ResourcesProvider:
    """Per-@-name: a single composite row with the source dropdown and
    a conditional layer_name field.

    Resources whose names are claimed by a registered playground are
    dropped from this section entirely — see the module docstring,
    "Playground-claimed resources".  If *all* workflow resources are
    claimed, the section is not emitted at all.

    The composite's `key` is only the row's label. Its sub-widgets
    carry the real `config_path`s and are wired independently — the
    docker auto-applies on every edit to either sub-widget.

    The layer_name sub-field carries two hints that matter to the
    docker:

      * `kind_hint` — copied from the workflow slot's `kind`. Value is
        "image" (LoadImage) or "mask" (LoadImageMask). The docker
        uses this to decide whether the field renders as a plain
        `QLineEdit` or as an editable `_LayerComboBox` populated
        with layers of the matching kind.

      * `visible_when` — points at the sibling `source` sub-widget,
        so the field collapses when the dropdown is `active` or
        `global` and reappears on `layer`. Both renderers register
        sub-widgets as ordinary leaf fields keyed by their own key,
        so all per-field plumbing (read_widget_value, apply_value,
        sync_values, build_config_from_widgets, focus and in-flight
        tracking, set_layers) works unchanged.
    """

    def contribute(self, builder, ctx):
        status = ctx.get("comfy_status") or {}
        slots = status.get("workflow_resource_slots") or {}
        if not slots:
            return

        claimed = _claimed_resource_names(
            status.get("playgrounds") or []
        )
        visible_names = [n for n in sorted(slots.keys()) if n not in claimed]
        if not visible_names:
            # Every workflow resource is claimed by a playground.
            # The section would be an empty box; suppress it.
            return

        config = status.get("config") or {}
        cfg_resources = config.get("resources") or {}
        fields = []
        for name in visible_names:
            slot = slots.get(name) or {}
            # The extractor records `kind` as "image" or "mask"
            # depending on whether the node was LoadImage or
            # LoadImageMask. That's exactly what the docker's
            # _LayerComboBox needs to pick the right bucket. Default
            # to "image" if the slot dict is somehow missing the
            # field — a plain text input is the safe fallback.
            slot_kind = slot.get("kind") or "image"
            res_cfg = cfg_resources.get(name) or {}
            current_source = res_cfg.get("source") or "layer"
            current_layer = (
                res_cfg.get("layer_name") or name.lstrip("@")
            )
            fields.append({
                "key": f"cfg-resource.{name}",
                "label": name,
                "type": "row",
                "sub_fields": [
                    {
                        "key": f"cfg-resource.{name}.source",
                        "type": "select",
                        "options": ["active", "global", "layer"],
                        "value": current_source,
                        "config_path": ["resources", name, "source"],
                        "stretch": 0,
                    },
                    {
                        "key": f"cfg-resource.{name}.layer_name",
                        "type": "text",
                        "value": current_layer,
                        "config_path": ["resources", name, "layer_name"],
                        "visible_when": {
                            f"cfg-resource.{name}.source": "layer",
                        },
                        "kind_hint": slot_kind,
                        "stretch": 1,
                    },
                ],
            })
        builder.add_section({
            "id": "resources",
            "kind": "form",
            "title": "Resources",
            "fields": fields,
        })


def _param_widget_and_default(kind: str):
    if kind == "float":
        return "number", 0.0
    if kind == "int":
        return "integer", 0
    if kind == "boolean":
        return "toggle", False
    return "text", ""


class ParamsProvider:
    """Per-title: a typed input matching the slot kind. The docker
    auto-applies on every edit.

    Emits one form section with a `local_handler` text field at the
    top — the prefix filter — followed by one field per param.  The
    prefix field is not routed through the daemon; each client
    registers a handler named `param_prefix_filter` and stores the
    prefix in its own settings.  See the module docstring, "Param
    prefix filter (client-side)".

    The daemon emits *all* params unconditionally, with their current
    `_active_config` values.  A client that has an active prefix
    filters its local copy of the description before rendering; the
    params it hides keep their `config_path` and value, so
    `build_config_from_widgets` still re-applies them through
    `comfy_apply_config` on every subsequent edit.

    Params claimed by a registered playground are dropped from the
    section entirely — see the module docstring, "Playground-claimed
    parameters".  If *every* workflow param is claimed, the section
    is suppressed.  The prefix-filter field goes with it, since
    there's nothing left for it to filter.
    """

    def contribute(self, builder, ctx):
        status = ctx.get("comfy_status") or {}
        slots = status.get("workflow_param_slots") or {}
        if not slots:
            return
        config = status.get("config") or {}
        cfg_params = config.get("params") or {}

        claimed = _claimed_param_names(
            status.get("playgrounds") or []
        )
        visible_titles = [
            t for t in sorted(slots.keys()) if t not in claimed
        ]
        if not visible_titles:
            # Every workflow param is claimed by a playground.
            # The section would carry only the prefix field with
            # nothing below it; suppress the whole section.
            return

        fields = []

        # Prefix filter field first. It sits inside the Parameters
        # section — not a separate "Filter" section — because it's
        # the control that decides which of the fields below are
        # shown.  `local_handler` means "the client invokes its own
        # handler for this field; do not send a command".  The
        # daemon does not know, and must not know, what prefix the
        # client is filtering by.
        fields.append({
            "key": "param-prefix",
            "label": "Filter prefix",
            "type": "text",
            "value": "",
            "local_handler": "param_prefix_filter",
        })

        for title in visible_titles:
            slot = slots[title]
            kind = slot.get("kind", "string")
            widget_type, kind_default = _param_widget_and_default(kind)
            workflow_default = slot.get("default")
            if workflow_default is None:
                workflow_default = kind_default
            current = cfg_params.get(title, workflow_default)
            fields.append({
                "key": f"cfg-param.{title}",
                "label": title,
                "type": widget_type,
                "value": current,
                "config_path": ["params", title],
            })

        builder.add_section({
            "id": "params",
            "kind": "form",
            "title": "Parameters",
            "fields": fields,
        })


class PasteProvider:
    """Layer name and batch mode for pasted results.

    X / Y / resize_canvas used to live here.  They are gone from the
    panel because none of them can influence an inpaint run:

      * The paste origin is `crop_bounds[0..1] + (x, y)`, and
        `crop_bounds` comes from `@thecontext`'s bbox — pasting at
        that origin is already exact, so `x = y = 0` is the only
        correct value.

      * `resize_canvas` only matters for dimension-changing workflows
        (outpaint, tile upscale); inpaint preserves dimensions.

    The daemon still honors all three fields if a config file sets
    them — `comfy_apply_config` validates and normalizes them — they
    just are not exposed in the panel.  This keeps the file format
    backward-compatible while removing noise from the UI.

    `name` and `batch_mode` stay because they *can* matter the day a
    workflow produces more than one image per run (naming the pasted
    layers; choosing between stack-as-layers and import-as-animation).
    See `comfyui_generation._paste_result` for the exact multi-image
    behavior.
    """

    def contribute(self, builder, ctx):
        status = ctx.get("comfy_status") or {}
        output_nodes = status.get("workflow_output_nodes") or {}
        if not output_nodes:
            return
        config = status.get("config") or {}
        paste = config.get("paste") or {}
        builder.add_section({
            "id": "paste",
            "kind": "form",
            "title": "Paste",
            "fields": [
                {
                    "key": "cfg-paste.name",
                    "label": "Name",
                    "type": "text",
                    "value": paste.get("name") or "",
                    "config_path": ["paste", "name"],
                },
                {
                    "key": "cfg-paste.batch_mode",
                    "label": "Batch mode",
                    "type": "select",
                    "options": ["default", "layers", "animation"],
                    "value": paste.get("batch_mode") or "default",
                    "config_path": ["paste", "batch_mode"],
                },
            ],
        })


class RunOptionsProvider:
    """Timeout, count, seed — and the 'Route via interceptor' toggle.

    Timeout / count / seed commit via `panel_set_run_options`; the
    toggle commits via `comfy_set_intercept`.  All four are per-run
    routing decisions, so they live in one section together.

    The intercept toggle is rendered only when the daemon reports an
    `intercept` block in `comfy_status` — an older daemon build
    without intercept mode simply hides it.  See the module
    docstring, "Intercept toggle".
    """

    def contribute(self, builder, ctx):
        status = ctx.get("comfy_status") or {}
        opts = (ctx.get("panel_state") or {}).get("run_options") or {}
        try:
            timeout = float(opts.get("timeout", 55.0))
        except (TypeError, ValueError):
            timeout = 55.0
        try:
            count = int(opts.get("count", 1))
        except (TypeError, ValueError):
            count = 1
        seed = opts.get("seed", "")

        fields = [
            {
                "key": "run-timeout",
                "label": "Timeout (s)",
                "type": "number",
                "value": timeout,
                "min": 1.0, "max": 3600.0,
                "set_command": {
                    "type": "panel_set_run_options",
                    "name": "timeout",
                },
                "arg_key": "value",
            },
            {
                "key": "run-count",
                "label": "Count",
                "type": "integer",
                "value": count,
                "min": 1, "max": 64,
                "set_command": {
                    "type": "panel_set_run_options",
                    "name": "count",
                },
                "arg_key": "value",
            },
            {
                "key": "run-seed",
                "label": "Seed (blank = auto)",
                "type": "text",
                "value": str(seed) if seed not in (None, "") else "",
                "set_command": {
                    "type": "panel_set_run_options",
                    "name": "seed",
                },
                "arg_key": "value",
            },
        ]

        builder.add_section({
            "id": "run-options",
            "kind": "form",
            "title": "Run options",
            "fields": fields,
        })


class RunActionsProvider:
    """Run / Cancel / Cancel-All.

    Load moved to `WorkflowPickerProvider`'s `workflow-bar` section
    (it operates on the config file, not on execution state).
    """

    def contribute(self, builder, ctx):
        builder.add_section({
            "id": "run-actions",
            "kind": "actions",
            "title": None,
            "items": [
                {
                    "key": "run",
                    "label": "Run",
                    "style": "primary",
                    "command": {"type": "comfy_panel_run"},
                    "collect": {
                        "run-timeout": "timeout",
                        "run-count": "count",
                        "run-seed": "seed",
                    },
                },
                {
                    "key": "cancel",
                    "label": "Cancel",
                    "style": "danger",
                    "command": {"type": "comfy_cancel"},
                },
                {
                    "key": "cancel_all",
                    "label": "ALL",
                    "style": "danger",
                    "command": {"type": "comfy_cancel"},
                    "thin": True,
                    "attach_to": "cancel",
                    "cancel_all": True,
                },
            ],
        })


# ============================================================================
#  Panel handler
# ============================================================================

class PanelHandler(AutoDispatchHandler):

    def __init__(self):
        super().__init__()
        self._lock = threading.Lock()
        self._run_options = {
            "timeout": 55.0,
            "count": 1,
            "seed": "",
            "output_name": "",
        }
        self._last_comfy_status: dict = {}
        self._latest_description: dict = _finalize_description([])
        self._comfy_status_puller: Optional[Callable[[], dict]] = None
        self._providers = [
            WorkflowPickerProvider(),
            WorkflowMetadataProvider(),
            ResourcesProvider(),
            ParamsProvider(),
            PasteProvider(),
            RunOptionsProvider(),
            RunActionsProvider(),
        ]
        self._register_listener()

    def set_comfy_status_puller(self, puller: Callable[[], dict]) -> None:
        self._comfy_status_puller = puller

    def _pull_current_comfy_status(self) -> Optional[dict]:
        if self._comfy_status_puller is None:
            return None
        try:
            result = self._comfy_status_puller()
        except Exception:
            return None
        if not isinstance(result, dict):
            return None
        if not result.get('success'):
            return None
        data = result.get('data')
        return data if isinstance(data, dict) else None

    def _register_listener(self):
        try:
            from ..server.event_bus import get_event_bus
            get_event_bus().add_listener(self._on_bus_event)
        except Exception:
            pass

    def _on_bus_event(self, event_type, data):
        if event_type != "state":
            return
        try:
            with self._lock:
                self._last_comfy_status = dict(data or {})
            self._republish()
        except Exception:
            pass

    def _build_description_from_state(self) -> dict:
        builder = PanelDescriptionBuilder()
        with self._lock:
            comfy_status = dict(self._last_comfy_status)
            panel_state = {"run_options": dict(self._run_options)}
        ctx = {
            "comfy_status": comfy_status,
            "panel_state": panel_state,
        }
        for provider in self._providers:
            try:
                provider.contribute(builder, ctx)
            except Exception as e:
                builder.add_section({
                    "id": f"provider-error-{len(builder.sections)}",
                    "kind": "metadata",
                    "title": None,
                    "fields": [{
                        "label": "Provider error",
                        "value": f"{type(provider).__name__}: {e}",
                        "emphasis": "danger",
                    }],
                })
        return _finalize_description(builder.sections)

    def _republish(self):
        try:
            description = self._build_description_from_state()
            with self._lock:
                self._latest_description = description
            from ..server.event_bus import get_event_bus
            get_event_bus().publish("panel", description)
        except Exception:
            pass

    @command(
        category='panel',
        help_text='Return the current panel description.',
        args={},
    )
    def panel_description(self, params):
        pulled = self._pull_current_comfy_status()
        if pulled is not None:
            with self._lock:
                self._last_comfy_status = dict(pulled)
        description = self._build_description_from_state()
        with self._lock:
            self._latest_description = description
        return {
            'success': True,
            'message': 'panel description',
            'data': description,
        }

    @command(
        category='panel',
        help_text='Report the panel handler state (run options).',
        args={},
    )
    def panel_status(self, params):
        with self._lock:
            return {
                'success': True,
                'message': 'panel handler state',
                'data': {
                    'run_options': dict(self._run_options),
                },
            }

    @command(
        category='panel',
        help_text='Set a panel run option.',
        args={
            '--name': {
                'type': 'str', 'required': True,
                'choices': ['timeout', 'count', 'seed', 'output_name'],
                'help': 'Option name',
            },
            '--value': {
                'type': 'str', 'required': True,
                'help': 'New value, as a string',
            },
        },
    )
    def panel_set_run_options(self, params):
        name = params.get('name')
        value = params.get('value')
        if name not in ('timeout', 'count', 'seed', 'output_name'):
            return {'success': False,
                    'message': f'unknown option: {name}'}
        with self._lock:
            if name == 'timeout':
                try:
                    coerced = float(value)
                except (TypeError, ValueError):
                    return {'success': False,
                            'message': f'timeout must be a number, got {value!r}'}
            elif name == 'count':
                try:
                    coerced = int(value)
                except (TypeError, ValueError):
                    return {'success': False,
                            'message': f'count must be an integer, got {value!r}'}
                if coerced < 1:
                    return {'success': False,
                            'message': 'count must be >= 1'}
            else:
                coerced = '' if value is None else str(value)
            self._run_options[name] = coerced
        self._republish()
        return {
            'success': True,
            'message': f'{name} = {coerced!r}',
            'data': {'name': name, 'value': coerced},
        }

    @command(
        category='panel',
        help_text='Rebuild and republish the panel description.',
        args={},
    )
    def panel_rebuild(self, params):
        self._republish()
        return {'success': True, 'message': 'panel description republished'}
