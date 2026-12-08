#!/usr/bin/env python3
"""
comfy_workflow_to_api_converter.py

Convert a normal (UI-format) ComfyUI workflow to API format and inject
{{handle_id}} tokens for user-supplied inputs, recording the handle spec
in each node's _meta.handles block.

Conversion is performed by comfy-cli, the official ComfyUI command-line
tool maintained by Comfy-Org. `comfy run --workflow <path>
--print-prompt` accepts a UI-format workflow and prints the converted
API JSON to stdout. It inherits the frontend's serialization semantics
(virtual-node stripping, bypassed-node handling) and is the
authoritative UI→API translator outside the browser.

Two correction passes run against comfy-cli's output before annotation:

  1. `_apply_ui_widget_overrides` — prefer the UI workflow's
     `widgets_values_named` map (keyed by input name, immune to
     positional drift) over comfy-cli's positional mapping. Fixes
     nodes whose widget schema has changed since the workflow was
     authored (widget added, removed, reordered).

  2. `_apply_schema_validation` — fetch ComfyUI's `/object_info` and
     replace any remaining *type*-mismatched widget value with the
     schema default. Catches fields absent from
     `widgets_values_named` that now have stale positionally-mapped
     values. Best-effort: if ComfyUI is unreachable, conversion
     proceeds with pass (1)'s corrections only and a warning is
     emitted.

Pass (2) fixes type mismatches only; it deliberately does NOT
replace COMBO values whose scalar choice is not present in the
choices list. Two important classes live there: `@`-prefixed
resource markers, and model/filename values the user selected that
aren't installed on the current ComfyUI. Both are preserved.

Output directory is `comfy_workflow_to_api_converted/`, next to this
script. Sources conventionally live in `comfy_workflow_ui/` (also
next to this script), but nothing enforces that — explicit `--input`
works from anywhere.

Re-conversion is cached via a `.meta.json` sidecar next to each
output, keyed by source identity (path + mtime + size) and converter
version. `convert_if_ui` is the cached entry point that
comfy_bridge.ensure_api_workflow uses. `convert_workflow` (the
explicit-convert worker behind `--input`) always converts.

Dependencies:
    - comfy-cli: `pip install comfy-cli` (provides the `comfy` script).
    - A running ComfyUI. comfy-cli's `--print-prompt` mode still
      fetches `/object_info` from the configured ComfyUI to map
      `widgets_values` against the live widget schema. When ComfyUI
      is unreachable, comfy-cli exits non-zero with a structured
      error envelope, which this module detects and surfaces as
      `ConversionError(comfyui_unreachable=True)` with a short,
      actionable message. The schema-validation pass additionally
      uses `/object_info` and degrades gracefully when ComfyUI is
      down.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional


# ============================================================================
#  Paths
# ============================================================================

_SCRIPT_DIR = Path(__file__).resolve().parent

OUTPUT_SUBDIR_NAME = "comfy_workflow_to_api_converted"
CONVERT_DIR = _SCRIPT_DIR / OUTPUT_SUBDIR_NAME

DEFAULT_COMFY_URL = "http://127.0.0.1:8188"


# ============================================================================
#  Handle configuration
# ============================================================================

# Map: node class_type -> list of input fields that become handles.
HANDLE_FIELDS = {
    "LoadImage": ["image"],
    "ttN text": ["text"],
}

# Map: (class_type, field) -> semantic type label.
HANDLE_TYPES = {
    ("LoadImage", "image"): "image_filename",
    ("ttN text", "text"): "string",
}


class ConversionError(Exception):
    """Any failure while converting or invoking comfy-cli.

    The `comfyui_unreachable` attribute is True when the failure is
    specifically "ComfyUI is not running", as detected from a
    comfy-cli structured error envelope. Callers that want to render
    a short message can check the flag rather than matching the
    exception text.
    """
    def __init__(self, message, *, comfyui_unreachable: bool = False):
        super().__init__(message)
        self.comfyui_unreachable = comfyui_unreachable


# ============================================================================
#  comfy-cli discovery
# ============================================================================

def _find_comfy_executable() -> Optional[str]:
    """Locate the `comfy` console script.

    Search order:
      1. A script-local `.venv/bin/comfy` (if one exists).
      2. The directory containing the current Python interpreter.
      3. Whatever `comfy` is on PATH.
    """
    candidates = [
        _SCRIPT_DIR / ".venv" / "bin" / "comfy",
        _SCRIPT_DIR / ".venv" / "Scripts" / "comfy.exe",
        Path(sys.executable).parent / "comfy",
        Path(sys.executable).parent / "comfy.exe",
    ]
    for c in candidates:
        if c.is_file() and os.access(str(c), os.X_OK):
            return str(c)
    return shutil.which("comfy")


def _describe_missing_comfy() -> str:
    return (
        "The 'comfy' command is required for UI→API conversion but was "
        "not found on PATH or in a script-local .venv.\n\n"
        "Install comfy-cli:\n"
        "    pip install comfy-cli\n"
        "or, for an isolated install:\n"
        "    pipx install comfy-cli"
    )


# ============================================================================
#  JSON extraction from mixed stdout
# ============================================================================

def _extract_json_candidates(raw: str) -> list[str]:
    """Return every JSON object substring in `raw` that parses cleanly.

    Uses `json.JSONDecoder.raw_decode` at each `{` position instead of
    a hand-rolled brace counter, because brace counting has to
    re-derive every rule of JSON's lexer (braces inside strings do not
    nest; escaped quotes do not terminate strings; unterminated
    strings are parse errors, not nesting). `raw_decode` already
    knows the rules, and the failure mode of a wrong brace count is
    silent.

    Every returned string is guaranteed to parse as JSON.
    """
    decoder = json.JSONDecoder()
    candidates: list[str] = []
    i = 0
    n = len(raw)
    while i < n:
        start = raw.find("{", i)
        if start == -1:
            break
        try:
            _obj, end = decoder.raw_decode(raw, start)
        except json.JSONDecodeError:
            i = start + 1
            continue
        candidates.append(raw[start:end])
        i = end
    return candidates


def _looks_like_api_graph(obj) -> bool:
    """True iff `obj` matches ComfyUI's API-graph shape.

    Non-empty dict; every value a dict carrying `class_type`.
    """
    if not isinstance(obj, dict) or not obj:
        return False
    for value in obj.values():
        if not isinstance(value, dict):
            return False
        if "class_type" not in value:
            return False
    return True


def _find_api_graph(obj) -> Optional[dict]:
    """Locate the API graph inside a parsed JSON structure.

    Returns the structure itself if it is already an API graph.
    Otherwise looks one level deep under common wrapper keys, then
    recurses into dict values and list items.
    """
    if _looks_like_api_graph(obj):
        return obj

    if isinstance(obj, dict):
        for key in ("prompt", "api", "workflow", "graph"):
            sub = obj.get(key)
            if _looks_like_api_graph(sub):
                return sub
        for value in obj.values():
            found = _find_api_graph(value)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _find_api_graph(item)
            if found is not None:
                return found
    return None


def _parse_api_graph_from_stdout(raw: str) -> dict:
    """Find and parse the API graph in comfy-cli's stdout.

    Tries every balanced top-level object in order; returns the first
    whose parsed form resolves to an API graph.
    """
    candidates = _extract_json_candidates(raw)
    if not candidates:
        raise ConversionError(
            f"comfy-cli produced no JSON object on stdout.\n"
            f"stdout preview: {raw[:600]!r}"
        )

    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        api = _find_api_graph(parsed)
        if api is not None:
            return api

    shapes: list[str] = []
    for candidate in candidates[:3]:
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                shapes.append(f"dict with keys {list(parsed.keys())[:12]}")
            elif isinstance(parsed, list):
                shapes.append(f"list of {len(parsed)} item(s)")
            else:
                shapes.append(type(parsed).__name__)
        except json.JSONDecodeError:
            shapes.append("(unparseable)")

    raise ConversionError(
        "comfy-cli produced JSON, but none of the objects found match "
        "the ComfyUI API-graph shape.\n"
        f"Candidates: {len(candidates)}; shapes: {shapes}\n"
        f"Raw stdout preview: {raw[:600]!r}"
    )


# ============================================================================
#  comfy-cli error envelope parsing
# ============================================================================

def _extract_comfy_cli_envelope(raw: str) -> Optional[dict]:
    """Return the `envelope/1` object from `raw`, or None."""
    if not raw:
        return None
    stripped = raw.strip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            pass
        else:
            if isinstance(obj, dict) and obj.get("schema") == "envelope/1":
                return obj
    for candidate in _extract_json_candidates(raw):
        try:
            obj = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and obj.get("schema") == "envelope/1":
            return obj
    return None


def _find_comfyui_unreachable_message(raw: str) -> Optional[str]:
    """Return a short user-facing message if `raw` shows ComfyUI
    unreachable, else None.

    Recognized: an `envelope/1` with `ok: false` whose `error.code` is
    `"connection_error"` OR whose `error.message` contains
    `"Connection refused"`. Either signal is unambiguous.
    """
    envelope = _extract_comfy_cli_envelope(raw)
    if envelope is None:
        return None
    if envelope.get("ok") is not False:
        return None
    err = envelope.get("error")
    if not isinstance(err, dict):
        return None
    code = err.get("code")
    msg = err.get("message") or ""
    if code != "connection_error" and "Connection refused" not in msg:
        return None

    match = re.search(r"from ([\w\.\-]+:\d+)", msg)
    target = match.group(1) if match else DEFAULT_COMFY_URL
    return f"ComfyUI is not running at {target}. Start ComfyUI and retry."


# ============================================================================
#  comfy-cli invocation
# ============================================================================

def _run_comfy_print_prompt(workflow_path: Path) -> dict:
    """Run `comfy run --workflow <path> --print-prompt` and return the
    API graph parsed from its stdout.
    """
    comfy = _find_comfy_executable()
    if comfy is None:
        raise ConversionError(_describe_missing_comfy())

    argv = [
        comfy,
        "run",
        "--workflow", str(workflow_path),
        "--print-prompt",
    ]

    try:
        result = subprocess.run(
            argv, capture_output=True, text=True, timeout=120.0,
        )
    except FileNotFoundError as e:
        raise ConversionError(
            f"Could not execute {comfy}: {e}\n"
            f"Run `pip install comfy-cli` to install it."
        ) from e
    except subprocess.TimeoutExpired as e:
        raise ConversionError(
            f"comfy-cli did not finish within 120 seconds.\n"
            f"Workflow: {workflow_path}"
        ) from e
    except OSError as e:
        raise ConversionError(f"Could not run {comfy}: {e}") from e

    if result.returncode != 0:
        stderr_text = result.stderr or ""
        stdout_text = result.stdout or ""

        friendly = (
            _find_comfyui_unreachable_message(stdout_text)
            or _find_comfyui_unreachable_message(stderr_text)
        )
        if friendly is not None:
            raise ConversionError(friendly, comfyui_unreachable=True)

        detail = stderr_text.strip() or stdout_text.strip() or "(no output)"
        raise ConversionError(
            f"comfy-cli exited with code {result.returncode}.\n"
            f"Command: {' '.join(argv)}\n"
            f"Output:\n{detail}"
        )

    return _parse_api_graph_from_stdout(result.stdout or "")


# ============================================================================
#  Format detection
# ============================================================================

def is_ui_format(workflow: object) -> bool:
    """True iff the JSON looks like a ComfyUI UI-format workflow.

    UI format has a top-level `nodes` array and a top-level `links`
    array. API format is a dict keyed by node id. The two never
    overlap.
    """
    if not isinstance(workflow, dict):
        return False
    return "nodes" in workflow or "links" in workflow


# ============================================================================
#  Correction passes
# ============================================================================

def _warn(msg: str) -> None:
    print(f"[convert] warning: {msg}", file=sys.stderr)


def _is_edge(value) -> bool:
    """True iff `value` looks like a ComfyUI prompt-format edge.

    Shape: [<str node id>, <int output slot>]. `bool` is excluded
    because `isinstance(True, int)` is True.
    """
    return (
        isinstance(value, list)
        and len(value) == 2
        and isinstance(value[0], str)
        and isinstance(value[1], int)
        and not isinstance(value[1], bool)
    )


def _collect_ui_nodes(ui_workflow: dict) -> dict:
    """Flat {api_node_id: ui_node_dict} covering top-level and one
    level of subgraph-internal nodes.
    """
    out: dict = {}
    for node in ui_workflow.get("nodes", []) or []:
        nid = node.get("id")
        if nid is None:
            continue
        out[str(nid)] = node

    subgraphs = (
        (ui_workflow.get("definitions") or {}).get("subgraphs") or []
    )
    for sg in subgraphs:
        sg_id = sg.get("id")
        if not sg_id:
            continue
        for node in sg.get("nodes", []) or []:
            nid = node.get("id")
            if nid is None:
                continue
            out[f"{sg_id}:{nid}"] = node

    return out


def _apply_ui_widget_overrides(api_graph: dict, ui_nodes: dict) -> None:
    """Overwrite non-edge inputs from `widgets_values_named`.

    `widgets_values_named` is keyed by input name and immune to
    positional drift, so it is authoritative for every field it
    contains. Fields absent from the named map are left as comfy-cli
    produced them.
    """
    for api_nid, api_node in api_graph.items():
        if not isinstance(api_node, dict):
            continue
        ui_node = ui_nodes.get(str(api_nid))
        if ui_node is None:
            continue
        named = ui_node.get("widgets_values_named")
        if not isinstance(named, dict):
            continue
        inputs = api_node.get("inputs") or {}
        for field, value in named.items():
            if field not in inputs:
                continue
            if _is_edge(inputs[field]):
                continue
            inputs[field] = value
        api_node["inputs"] = inputs


def _fetch_object_info(url: str, timeout: float = 5.0) -> Optional[dict]:
    """GET ComfyUI's `/object_info`. None on any failure."""
    if not url:
        return None
    try:
        req = urllib.request.Request(
            url.rstrip("/") + "/object_info", method="GET",
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except (urllib.error.URLError, socket.timeout, OSError, ValueError):
        return None


def _schema_default(field):
    """Extract the default value from one `/object_info` field entry.

    Returns None when no default can be inferred; the caller treats
    None as "cannot recover; leave the value alone".
    """
    if not isinstance(field, list) or not field:
        return None
    field_type = field[0]
    options = (
        field[1]
        if len(field) > 1 and isinstance(field[1], dict)
        else {}
    )
    if "default" in options:
        return options["default"]
    if isinstance(field_type, list) and field_type:
        return field_type[0]
    if field_type == "INT":
        return 0
    if field_type == "FLOAT":
        return 0.0
    if field_type == "STRING":
        return ""
    if field_type == "BOOLEAN":
        return False
    if field_type == "COMBO":
        choices = options.get("options") or options.get("choices")
        if isinstance(choices, list) and choices:
            return choices[0]
    return None


def _matches_schema(value, field) -> bool:
    """True iff `value` is a type-valid widget value for `field`.

    Checks the *type* of the value, not choice-list membership.
    Choice membership is deliberately not checked; `@`-resource
    markers and not-installed model names must not be silently
    replaced. Range is not checked; ComfyUI clamps.
    """
    if not isinstance(field, list) or not field:
        return True
    field_type = field[0]
    if isinstance(field_type, list) or field_type == "COMBO":
        return not isinstance(value, (list, dict, type(None)))
    if field_type == "INT":
        return isinstance(value, int) and not isinstance(value, bool)
    if field_type == "FLOAT":
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
        )
    if field_type == "STRING":
        return isinstance(value, str)
    if field_type == "BOOLEAN":
        return isinstance(value, bool)
    return True


def _apply_schema_validation(api_graph: dict, object_info: dict) -> None:
    """Replace widget values that don't match their schema type.

    For each non-edge input:
      · @-prefixed daemon resource markers are left alone.
      · Type-valid values are left alone.
      · Type-invalid values are replaced with the schema default.

    Missing inputs are left alone; ComfyUI fills optional ones from
    schema defaults or rejects required ones.
    """
    for api_node in api_graph.values():
        if not isinstance(api_node, dict):
            continue
        cls = api_node.get("class_type")
        if not isinstance(cls, str) or not cls:
            continue
        spec = object_info.get(cls)
        if not isinstance(spec, dict):
            continue
        inputs_spec = spec.get("input") or {}
        all_fields: dict = {}
        for category in ("required", "optional"):
            fields = inputs_spec.get(category) or {}
            if isinstance(fields, dict):
                all_fields.update(fields)

        inputs = api_node.get("inputs") or {}
        for name, field in all_fields.items():
            if name not in inputs:
                continue
            value = inputs[name]
            if _is_edge(value):
                continue
            if isinstance(value, str) and value.startswith("@"):
                continue
            if _matches_schema(value, field):
                continue
            default = _schema_default(field)
            if default is None:
                continue
            _warn(
                f"{cls}.{name}: value {value!r} "
                f"(type {type(value).__name__}) does not match "
                f"schema type {field[0]!r}; replaced with schema "
                f"default {default!r}.  Fix the source workflow's "
                f"widget values or re-save it in ComfyUI to silence "
                f"this warning."
            )
            inputs[name] = default
        api_node["inputs"] = inputs


# ============================================================================
#  Handle annotation
# ============================================================================

def _slug(s: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in s.lower()).strip("_")


def _make_handle_id(node_id: str, node: dict, field: str,
                    scheme: str) -> str:
    cls = node["class_type"]
    if scheme == "auto":
        return f"{_slug(cls)}_{field}_{node_id}"
    if scheme == "title":
        title = node.get("_meta", {}).get("title", cls)
        return f"{_slug(title)}_{field}"
    if scheme == "field":
        return field
    raise ConversionError(f"Unknown id scheme: {scheme}")


def annotate_handles(api: dict,
                     scheme: str = "auto",
                     ) -> tuple[dict, list[dict]]:
    """Replace handle fields with {{id}} tokens, record the spec.

    Skips inputs whose current value is a `@`-prefixed resource
    reference. Those are daemon-managed, substituted by a different
    layer before ComfyUI sees them.
    """
    seen: dict[str, str] = {}
    records: list[dict] = []

    for node_id, node in api.items():
        if not isinstance(node, dict):
            continue
        fields = HANDLE_FIELDS.get(node.get("class_type"))
        if not fields:
            continue

        meta = node.setdefault("_meta", {})
        handles = meta.setdefault("handles", {})
        inputs = node.setdefault("inputs", {})

        for field in fields:
            existing = inputs.get(field)
            if isinstance(existing, str) and existing.startswith("@"):
                continue

            hid = _make_handle_id(node_id, node, field, scheme)
            if hid in seen:
                raise ConversionError(
                    f"handle id collision — {hid!r} is claimed by both "
                    f"node {seen[hid]} and node {node_id}. "
                    f"Try --id-scheme auto."
                )
            seen[hid] = node_id

            token = "{{" + hid + "}}"
            inputs[field] = token
            htype = HANDLE_TYPES.get(
                (node["class_type"], field), "string"
            )
            handles[field] = {
                "id": hid,
                "type": htype,
                "token": token,
                "required": True,
                "description": f"{node['class_type']}.{field}",
            }
            records.append({
                "id": hid,
                "type": htype,
                "token": token,
                "node_id": node_id,
                "field": field,
                "class_type": node["class_type"],
            })

    return api, records


# ============================================================================
#  Core conversion
# ============================================================================

def convert_workflow(source_path: Path,
                     output_path: Path,
                     *,
                     url: str = DEFAULT_COMFY_URL,
                     id_scheme: str = "auto",
                     annotate: bool = True,
                     ) -> tuple[Path, list[dict]]:
    """Read a UI-format workflow, convert it, optionally annotate
    handles, save.

    Both correction passes run against comfy-cli's output before
    annotation. `url` is used only for the `/object_info` fetch; pass
    `url=""` to skip schema validation explicitly.

    `annotate=False` writes the raw converted graph without injecting
    `{{handle_id}}` tokens; `@`-prefixed resources and hardcoded
    filenames are preserved verbatim.

    Raises ConversionError on any failure.
    """
    try:
        workflow = json.loads(source_path.read_text(encoding="utf-8"))
    except OSError as e:
        raise ConversionError(f"Could not read {source_path}: {e}") from e
    except json.JSONDecodeError as e:
        raise ConversionError(
            f"{source_path} is not valid JSON: {e}"
        ) from e

    if not is_ui_format(workflow):
        raise ConversionError(
            f"{source_path} is not in ComfyUI UI format; nothing to "
            f"convert."
        )

    api = _run_comfy_print_prompt(source_path)

    ui_nodes = _collect_ui_nodes(workflow)
    _apply_ui_widget_overrides(api, ui_nodes)

    object_info = _fetch_object_info(url) if url else None
    if object_info is not None:
        _apply_schema_validation(api, object_info)
    else:
        _warn(
            f"could not reach ComfyUI at {url!r} for schema "
            f"validation; the converted graph may still contain "
            f"stale widget values for nodes whose widget schema "
            f"has changed since the workflow was authored.  Start "
            f"ComfyUI and re-convert to fix."
        )

    records: list[dict] = []
    if annotate:
        api, records = annotate_handles(api, scheme=id_scheme)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(api, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return output_path, records


def default_output_dir() -> Path:
    """The directory converted files land in by default."""
    CONVERT_DIR.mkdir(parents=True, exist_ok=True)
    return CONVERT_DIR


# ============================================================================
#  Cache (sidecar + stat validation)
# ============================================================================

CONVERTER_VERSION = 3   # bumped: COMBO values preserved; @-prefix skipped


def _cache_sidecar_path(out_path: Path) -> Path:
    return out_path.with_name(out_path.name + ".meta.json")


def _read_cache_sidecar(out_path: Path,
                        source_path: Path,
                        id_scheme: str,
                        annotate: bool,
                        ) -> Optional[dict]:
    """Return the sidecar dict if the cache is valid, else None.

    Validity requires: converted file exists; sidecar exists and
    parses; converter_version, annotate, id_scheme, source_path,
    source_mtime, and source_size all match.
    """
    if not out_path.is_file():
        return None
    sidecar_path = _cache_sidecar_path(out_path)
    if not sidecar_path.is_file():
        return None
    try:
        meta = json.loads(sidecar_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(meta, dict):
        return None
    if meta.get("converter_version") != CONVERTER_VERSION:
        return None
    if meta.get("annotate") is not annotate:
        return None
    if meta.get("id_scheme") != id_scheme:
        return None
    if meta.get("source_path") != str(source_path):
        return None
    try:
        src_stat = source_path.stat()
    except OSError:
        return None
    if meta.get("source_mtime") != src_stat.st_mtime:
        return None
    if meta.get("source_size") != src_stat.st_size:
        return None
    return meta


def _write_cache_sidecar(out_path: Path,
                         source_path: Path,
                         id_scheme: str,
                         annotate: bool,
                         records: list,
                         ) -> None:
    """Write the sidecar next to a freshly written converted file.

    Best-effort: a failure does not fail the conversion; the next
    call treats the cache as a miss and re-converts.
    """
    try:
        src_stat = source_path.stat()
    except OSError:
        return
    payload = {
        "converter_version": CONVERTER_VERSION,
        "annotate": annotate,
        "id_scheme": id_scheme,
        "source_path": str(source_path),
        "source_mtime": src_stat.st_mtime,
        "source_size": src_stat.st_size,
        "records": list(records),
    }
    try:
        _cache_sidecar_path(out_path).write_text(
            json.dumps(payload, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass


# ============================================================================
#  High-level entry point
# ============================================================================

def convert_if_ui(source_path: Path,
                  *,
                  url: str = DEFAULT_COMFY_URL,
                  id_scheme: str = "auto",
                  annotate: bool = True,
                  ) -> tuple[Path, list[dict], bool]:
    """Return the API-format path for `source_path`, converting if needed.

    If `source_path` is already API format, returns it unchanged:
    ``(source_path, [], False)``. No subprocess is spawned, no cache
    is consulted.

    If it is UI format, converts (once) to
    ``<script_dir>/comfy_workflow_to_api_converted/<source_name>`` with
    a sidecar at ``<source_name>.meta.json``. A subsequent call with
    the same source, same annotate/id_scheme flags, and an unchanged
    source file returns the cached result without spawning a
    subprocess. Both fresh and cached cases return
    ``(converted_path, records, True)``.

    `annotate` and `id_scheme` are part of the cache key.
    """
    try:
        data = json.loads(source_path.read_text(encoding="utf-8"))
    except OSError as e:
        raise ConversionError(f"Could not read {source_path}: {e}") from e
    except json.JSONDecodeError as e:
        raise ConversionError(
            f"{source_path} is not valid JSON: {e}"
        ) from e

    if not is_ui_format(data):
        return source_path, [], False

    out_path = default_output_dir() / source_path.name

    meta = _read_cache_sidecar(out_path, source_path, id_scheme, annotate)
    if meta is not None:
        records = meta.get("records")
        if not isinstance(records, list):
            records = []
        return out_path, records, True

    converted, records = convert_workflow(
        source_path, out_path,
        url=url, id_scheme=id_scheme, annotate=annotate,
    )
    _write_cache_sidecar(
        converted, source_path, id_scheme, annotate, records,
    )
    return converted, records, True


# ============================================================================
#  CLI
# ============================================================================

def short(path: Path) -> str:
    """Show a path relative to CWD when possible, else as-is."""
    try:
        return str(Path(path).resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path)


def resolve_output_path(input_path: Path, user_output) -> Path:
    """Resolve `--output` to a concrete file path.

    None → default_output_dir()/<input_name>.
    Directory (no suffix) → <dir>/<input_name>.
    Otherwise → treat as a file path.
    """
    input_name = input_path.name
    if user_output is None:
        return default_output_dir() / input_name
    user_output = Path(user_output)
    if user_output.suffix == "":
        user_output.mkdir(parents=True, exist_ok=True)
        return user_output / input_name
    user_output.parent.mkdir(parents=True, exist_ok=True)
    return user_output


def print_report(records: list[dict], out_path: Path) -> None:
    out_dir = out_path.parent
    out_name = out_path.name
    print(f"  Output   {short(out_dir)}/")
    print(f"           {out_name}")
    print()

    if not records:
        print("  No user-supplied inputs — ready to run as-is.")
        return

    n = len(records)
    plural = "" if n == 1 else "s"
    print(f"  {n} handle{plural} to fill:")
    print()
    for r in records:
        print(f'    "{r["token"]}"')
        print(f"      type   {r['type']}")
        print(f"      node   {r['node_id']}.{r['field']}")
        print()


def main() -> None:
    p = argparse.ArgumentParser(
        prog="comfy_workflow_to_api_converter.py",
        description=(
            "Convert a normal (UI-format) ComfyUI workflow to API "
            "format via comfy-cli, inject {{handle_id}} tokens for "
            "user-supplied inputs, and save the result to "
            f"./{OUTPUT_SUBDIR_NAME}/ by default."
        ),
    )
    p.add_argument("--input", required=True, type=Path,
                   help="Path to the normal (UI-format) workflow JSON.")
    p.add_argument("--output", type=Path, default=None,
                   help=(f"Output file or directory. Default: "
                         f"<script_dir>/{OUTPUT_SUBDIR_NAME}/"
                         f"<input_filename>"))
    p.add_argument("--url", default=DEFAULT_COMFY_URL,
                   help=f"ComfyUI base URL for /object_info schema "
                        f"validation (default: {DEFAULT_COMFY_URL}). "
                        f"Pass '' to skip schema validation.")
    p.add_argument("--id-scheme", choices=["auto", "title", "field"],
                   default="auto",
                   help=("How handle ids are generated: "
                         "auto = <class>_<field>_<node_id> (default); "
                         "title = <slug(node title)>_<field>; "
                         "field = <field>."))
    p.add_argument("--quiet", action="store_true",
                   help="Print only the final output path.")
    args = p.parse_args()

    if not args.input.is_file():
        sys.exit(f"Error: input file not found: {args.input}")

    out_path = resolve_output_path(args.input, args.output)

    if not args.quiet:
        print(f"Converting {short(args.input)} ...", flush=True)

    try:
        output, records = convert_workflow(
            args.input, out_path,
            url=args.url, id_scheme=args.id_scheme, annotate=True,
        )
    except ConversionError as e:
        sys.exit(f"Error: {e}")

    if args.quiet:
        print(short(output))
        return

    print()
    print_report(records, output)


if __name__ == "__main__":
    main()