#!/usr/bin/env python3
"""
ComfyUI img2img workflow runner — caption_server.py analogue.

Discovers workflows from both:
  * comfy_workflow_ui/                 — UI-format source workflows
  * comfy_workflow_to_api_converted/   — API-format converted workflows

The *catalog* — what `get_workflow_metadata()` returns and what every
client (Nautilus, future GUIs, the CLI when no --workflow is given)
uses to pick from — is restricted to UI-source stems. The UI dir is
the authoritative list of what the pipeline offers; converted files
are derived artifacts. `ensure_api_workflow` converts on demand and
caches via a sidecar, so the UI-restricted catalog covers the full
lifecycle.

Execution still accepts any stem in the union: `run_workflow_for_image`
resolves through `ensure_api_workflow`, which tries the UI source first
and falls back to an existing API file. The CLI `--workflow <stem>`
flag is a deliberate escape hatch — a power user can run a
previously-converted workflow whose UI source has been removed.

Handle policy:
  - image_filename → auto-filled from the uploaded image
  - text / string / prompt → filled from --text (required if present)
  - anything else → refuse before contacting ComfyUI, naming the handle

Examples:
    python3 comfy_server.py --file image.png --workflow comfy_workflow_rmbg
    python3 comfy_server.py image.png
    python3 comfy_server.py images/ --workflow comfy_workflow_rmbg --output-format jsonl
    python3 comfy_server.py --file i.png -w comfy_workflow_rmbg_prompted --text "remove background"
    python3 comfy_server.py --status
    python3 comfy_server.py --dump-workflows-json
    python3 comfy_server.py -w comfy_workflow_rmbg --list-handles
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Tuple

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from comfy_bridge import (  # noqa: E402
    WORKFLOWS_DIR,
    UI_WORKFLOWS_DIR,
    DEFAULT_COMFY_LOG_PATH,
    ERROR_SENTINEL,
    load_comfy_handles,
    discover_workflows,
    build_workflow_options,
    is_ui_format,
    ui_workflow_handle_types,
    ensure_api_workflow,
)

# ============================================
# CONFIGURATION (EDIT THESE)
# ============================================

COMFYUI_URL = "http://127.0.0.1:8188"
RESULT_LOG_PATH = DEFAULT_COMFY_LOG_PATH

EXTENSIONS = ['.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp']
OUTPUT_SUFFIX = "_output"

HEALTH_TIMEOUT = 5
TIMEOUT_SECONDS = 300
POLL_INTERVAL = 1.0

TEXT_HANDLE_TYPES = {"text", "string", "prompt"}

# ============================================
# DYNAMIC WORKFLOW DISCOVERY
# ============================================
#
# Two views over the same files:
#
#   * `_WORKFLOWS` — union of both dirs. Used by execution
#     (`run_workflow_for_image`, `list_handles`) and by the
#     handle-type introspection that feeds `_ALL_TEXT_WORKFLOWS`.
#
#   * `_WORKFLOW_LABELS` — catalog: UI-source stems only, ordered by
#     the bridge's preference list. Exposed via `get_workflow_metadata()`
#     and used as the default when no --workflow is given.
#
# Keeping them separate lets the CLI's `--workflow <stem>` flag accept
# API-only stems (escape hatch) while every *selector UI* only shows
# stems backed by a UI source.

_WORKFLOWS: dict[str, Path] = discover_workflows(WORKFLOWS_DIR, UI_WORKFLOWS_DIR)
_ALL_WORKFLOW_LABELS: List[str] = build_workflow_options(list(_WORKFLOWS.keys()))


def _ui_workflow_stems() -> set[str]:
    """Stems with a `comfy_workflow_ui/<stem>.json` source.

    Sidecar `.meta.json` cache files are excluded. Empty set if the
    directory is missing or empty.
    """
    d = UI_WORKFLOWS_DIR
    if not d.is_dir():
        return set()
    return {
        p.stem for p in d.glob("*.json")
        if p.is_file() and not p.name.endswith(".meta.json")
    }


_UI_STEMS: set[str] = _ui_workflow_stems()

# Catalog — what clients see. Restricted to UI-source stems.
_WORKFLOW_LABELS: List[str] = [
    w for w in _ALL_WORKFLOW_LABELS if w in _UI_STEMS
]
DEFAULT_WORKFLOW_LABEL: str = (
    _WORKFLOW_LABELS[0] if _WORKFLOW_LABELS else ""
)

_COMFY_HANDLES = load_comfy_handles()


def _workflow_handle_types(label: str) -> set[str]:
    """Return the set of handle *types* declared by a workflow.

    Handles both formats:
      * UI format: scanned via HANDLE_FIELDS in the converter, no
        conversion needed. Enables text-workflow detection at import
        time even when the API version has never been generated.
      * API format: read from each node's _meta.handles block.

    Returns an empty set on any error (missing file, bad JSON, unknown
    format). Text-workflow detection degrades gracefully.
    """
    path = _WORKFLOWS.get(label)
    if not path or not path.exists():
        return set()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if is_ui_format(data):
            return ui_workflow_handle_types(data)
        handles = _COMFY_HANDLES.discover_handles(data)
        return {spec["type"] for spec in handles.values()}
    except Exception:
        return set()


def _compute_text_workflows() -> set[str]:
    """Union view: labels in either dir whose handles include text types.

    Used by the CLI pre-flight check so an API-only text workflow
    missing --text errors before execution. The *catalog* view below
    is filtered separately.
    """
    needed: set[str] = set()
    for label in _ALL_WORKFLOW_LABELS:
        types = _workflow_handle_types(label)
        if types & TEXT_HANDLE_TYPES:
            needed.add(label)
    return needed


_ALL_TEXT_WORKFLOWS: set[str] = _compute_text_workflows()

# Catalog view — what `get_workflow_metadata()` exposes. Only stems a
# client can select are listed, so the text-requirement set never
# references an unselectable workflow.
TEXT_PROMPT_WORKFLOWS: set[str] = _ALL_TEXT_WORKFLOWS & _UI_STEMS


# ============================================
# METADATA & LOGGING
# ============================================

def get_workflow_metadata() -> dict:
    """Expose workflow options and text-required labels for callers/GUIs."""
    return {
        "options": list(_WORKFLOW_LABELS),
        "text_workflows": sorted(TEXT_PROMPT_WORKFLOWS),
        "default": DEFAULT_WORKFLOW_LABEL,
    }


def append_result_log(output_info: str,
                      input_path: str,
                      workflow_label: str,
                      text_prompt: Optional[str] = None,
                      log_path: str = RESULT_LOG_PATH) -> None:
    """Append a result entry with timestamp and input/output locations."""
    abs_in = os.path.abspath(input_path)
    p_in = Path(abs_in)
    now = datetime.now()
    lines = [
        "",
        "################################################################################",
        f"## ENTRY | {now.strftime('%Y-%m-%d %H:%M:%S')} | {p_in.name}",
        "################################################################################",
        f"Time:      {now.strftime('%Y-%m-%d %H:%M:%S')}",
        f"Input:     {p_in.name}",
        f"In-Dir:    {p_in.parent}",
        f"Workflow:  {workflow_label}",
    ]
    if text_prompt:
        lines.append(f"Text:      {text_prompt}")
    if output_info.startswith(ERROR_SENTINEL):
        err = output_info[len(ERROR_SENTINEL):].strip()
        lines.append(f"Error:     {err}")
    else:
        abs_out = os.path.abspath(output_info)
        p_out = Path(abs_out)
        lines.append(f"Output:    {p_out.name}")
        lines.append(f"Out-Dir:   {p_out.parent}")
        lines.append(f"Out-Path:  {abs_out}")
    lines.append("")
    with open(log_path, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# ============================================
# SERVER HEALTH
# ============================================

def check_server_health(comfy_url: str = COMFYUI_URL) -> bool:
    try:
        r = requests.get(f"{comfy_url}/queue", timeout=HEALTH_TIMEOUT)
        return r.status_code == 200
    except Exception:
        return False


def print_server_instructions(comfy_url: str = COMFYUI_URL) -> None:
    print("\n" + "!" * 60)
    print(f"ERROR: ComfyUI server is not reachable at {comfy_url}")
    print("!" * 60)
    print()
    print("Start ComfyUI (typically `python main.py` from your ComfyUI dir).")
    print()
    print("Verify it's running:")
    print(f"  curl -s {comfy_url}/queue")
    print()
    print("If your ComfyUI runs at a different URL, use --url or edit")
    print("COMFYUI_URL in comfy_server.py.")
    print("=" * 60)


# ============================================
# COMFYUI API HELPERS
# ============================================

def upload_image(file_path: str, comfy_url: str = COMFYUI_URL) -> str:
    """Upload an image and return the filename ComfyUI stored it as."""
    url = f"{comfy_url}/upload/image"
    p = Path(file_path)
    unique_name = f"{p.stem}_{int(time.time())}{p.suffix}"
    with open(file_path, "rb") as f:
        files = {"image": (unique_name, f, "image/png")}
        data = {"overwrite": "true"}
        response = requests.post(url, files=files, data=data)
    if response.status_code != 200:
        raise RuntimeError(f"Upload failed: {response.status_code} {response.text}")
    return response.json()["name"]


def queue_prompt(workflow: dict, comfy_url: str = COMFYUI_URL) -> str:
    response = requests.post(f"{comfy_url}/prompt", json={"prompt": workflow})
    if response.status_code != 200:
        raise RuntimeError(f"Queue failed: {response.status_code} {response.text}")
    return response.json()["prompt_id"]


def wait_for_completion(prompt_id: str,
                        comfy_url: str = COMFYUI_URL,
                        timeout: int = TIMEOUT_SECONDS,
                        poll_interval: float = POLL_INTERVAL) -> dict:
    start = time.time()
    while True:
        if time.time() - start > timeout:
            raise RuntimeError(f"Workflow timed out after {timeout}s")
        response = requests.get(f"{comfy_url}/history/{prompt_id}")
        if response.status_code == 200:
            history = response.json()
            if prompt_id in history:
                return history[prompt_id]
        time.sleep(poll_interval)


def get_output_images(history: dict) -> List[dict]:
    images = []
    for node_out in history.get("outputs", {}).values():
        if "images" in node_out:
            images.extend(node_out["images"])
    return images


def download_image(image_info: dict, save_path: str,
                   comfy_url: str = COMFYUI_URL) -> bool:
    filename = image_info.get("filename")
    subfolder = image_info.get("subfolder", "")
    url = (f"{comfy_url}/view"
           f"?filename={filename}&subfolder={subfolder}&type=output")
    response = requests.get(url)
    if response.status_code == 200:
        with open(save_path, "wb") as f:
            f.write(response.content)
        return True
    return False


def output_extension(image_info: dict) -> str:
    fn = image_info.get("filename", "")
    ext = Path(fn).suffix.lower()
    return ext if ext else ".png"


def unique_output_path(base_path: Path) -> Path:
    """Return base_path if free, else append _N (N=1,2,...) before the suffix.

    Used for auto-generated output paths so that running the same input
    image through several workflows / prompts in sequence does not
    overwrite earlier generations. Explicit `--output` paths are *not*
    routed through this — the caller opted into that exact filename.
    """
    if not base_path.exists():
        return base_path
    parent = base_path.parent
    stem = base_path.stem
    suffix = base_path.suffix
    n = 1
    while True:
        candidate = parent / f"{stem}_{n}{suffix}"
        if not candidate.exists():
            return candidate
        n += 1


# ============================================
# HANDLE VALUE ASSIGNMENT
# ============================================

def build_handle_values(handles: dict,
                        uploaded_filename: str,
                        text_prompt: Optional[str]) -> dict:
    """Fill image_filename handles with uploaded image, text handles with text_prompt.

    Any other handle type is a hard error, surfaced to the caller.
    """
    values: dict[str, str] = {}
    unsupported: list[tuple[str, str, str, str]] = []
    text_handles: list[str] = []

    for hid, spec in handles.items():
        htype = spec["type"]
        if htype == "image_filename":
            values[hid] = uploaded_filename
        elif htype in TEXT_HANDLE_TYPES:
            text_handles.append(hid)
        else:
            unsupported.append((hid, htype, spec["node_id"], spec["field"]))

    if unsupported:
        lines = [
            f"  handle '{hid}' (type '{t}', node {nid}.{field})"
            for hid, t, nid, field in unsupported
        ]
        raise RuntimeError(
            "Workflow declares unsupported handle types:\n" + "\n".join(lines)
        )

    if text_handles:
        if not text_prompt:
            raise RuntimeError(
                f"Workflow requires a text prompt (handles: {text_handles})"
            )
        for hid in text_handles:
            values[hid] = text_prompt

    return values


# ============================================
# CORE PROCESSING
# ============================================

def run_workflow_for_image(image_path: str,
                           workflow_label: str,
                           text_prompt: Optional[str] = None,
                           output_path: Optional[str] = None,
                           comfy_url: str = COMFYUI_URL,
                           timeout: int = TIMEOUT_SECONDS) -> str:
    """Run one workflow against one image. Returns output path or raises.

    The workflow file is resolved via `ensure_api_workflow`, which
    converts UI-format sources on demand (cached) before loading.
    """
    try:
        workflow_path = ensure_api_workflow(workflow_label, url=comfy_url)
    except Exception as e:
        raise RuntimeError(f"Workflow not found: {workflow_label} ({e})")

    if not workflow_path.exists():
        raise RuntimeError(f"Workflow not found: {workflow_label}")

    with open(workflow_path, "r", encoding="utf-8") as f:
        workflow = json.load(f)

    handles = _COMFY_HANDLES.discover_handles(workflow)
    if not handles:
        raise RuntimeError(f"Workflow '{workflow_label}' declares no handles")

    uploaded_filename = upload_image(image_path, comfy_url=comfy_url)
    values = build_handle_values(handles, uploaded_filename, text_prompt)
    _COMFY_HANDLES.fill_handles(workflow, values)

    prompt_id = queue_prompt(workflow, comfy_url=comfy_url)
    history = wait_for_completion(prompt_id, comfy_url=comfy_url, timeout=timeout)
    images = get_output_images(history)
    if not images:
        raise RuntimeError("No output images generated by workflow")

    if output_path is None:
        inp = Path(image_path)
        ext = output_extension(images[0])
        output_path = unique_output_path(
            inp.parent / f"{inp.stem}{OUTPUT_SUFFIX}{ext}"
        )

    if not download_image(images[0], str(output_path), comfy_url=comfy_url):
        raise RuntimeError(f"Failed to download output image to {output_path}")

    return str(output_path)


def _is_generated_output(path: Path) -> bool:
    """True for files this pipeline produced, so directory scans skip them.

    Covers both `<stem>_output.<ext>` (legacy) and
    `<stem>_output_<N>.<ext>` (the unique_output_path suffix).
    """
    stem = path.stem
    if stem.endswith(OUTPUT_SUFFIX):
        return True
    head, sep, tail = stem.rpartition("_")
    return bool(sep) and tail.isdigit() and head.endswith(OUTPUT_SUFFIX)


def find_images(input_dir: str, extensions: List[str], recursive: bool = True) -> List[str]:
    """Find images, skipping hidden dirs and previously generated *_output files."""
    images: list[str] = []
    pattern = "**/*" if recursive else "*"
    for ext in extensions:
        search_pattern = os.path.join(input_dir, pattern + ext)
        found = glob.glob(search_pattern, recursive=recursive)
        for f in found:
            rel = os.path.relpath(f, input_dir)
            if any(part.startswith('.') for part in Path(rel).parts):
                continue
            if _is_generated_output(Path(f)):
                continue
            images.append(f)
    return sorted(list(set(images)))


def is_image_file(filepath: str) -> bool:
    return any(filepath.lower().endswith(ext) for ext in EXTENSIONS)


def format_output(output_info: str,
                  input_path: str,
                  rel_path: str,
                  workflow_label: str,
                  text_prompt: Optional[str],
                  fmt: str) -> str:
    is_err = output_info.startswith(ERROR_SENTINEL)
    if fmt == "jsonl":
        record = {
            "input": Path(input_path).name,
            "input_path": rel_path,
            "input_abs": os.path.abspath(input_path),
            "output": None if is_err else output_info,
            "workflow": workflow_label,
            "text": text_prompt,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "error": is_err,
        }
        if is_err:
            record["error_message"] = output_info[len(ERROR_SENTINEL):].strip()
        return json.dumps(record, ensure_ascii=False) + "\n"

    if is_err:
        err = output_info[len(ERROR_SENTINEL):].strip()
        return (
            "-" * 50 + "\n"
            f"FILE: {Path(input_path).name}\n"
            f"PATH: {rel_path}\n"
            f"ERROR: {err}\n\n"
        )
    return (
        "-" * 50 + "\n"
        f"FILE: {Path(input_path).name}\n"
        f"PATH: {rel_path}\n"
        f"OUT:  {output_info}\n\n"
    )


def process_single_image(image_path: str,
                         workflow_label: str,
                         text_prompt: Optional[str],
                         output_path: Optional[str] = None,
                         comfy_url: str = COMFYUI_URL,
                         append_log: bool = True,
                         log_path: str = RESULT_LOG_PATH) -> str:
    """Run one image; print progress to stderr; return output path or error sentinel."""
    filename = Path(image_path).name
    print(f"Processing: {filename}", file=sys.stderr)

    try:
        output_info = run_workflow_for_image(
            image_path, workflow_label, text_prompt=text_prompt,
            output_path=output_path, comfy_url=comfy_url,
        )
    except Exception as e:
        output_info = f"{ERROR_SENTINEL} {e}"

    if append_log and log_path:
        append_result_log(output_info, image_path, workflow_label,
                         text_prompt=text_prompt, log_path=log_path)

    if output_info.startswith(ERROR_SENTINEL):
        print(f"  ✗ {output_info[len(ERROR_SENTINEL):].strip()}", file=sys.stderr)
    else:
        print(f"  ✓ {output_info}", file=sys.stderr)

    return output_info


def process_directory(input_dir: str,
                      workflow_label: str,
                      text_prompt: Optional[str],
                      report_path: str,
                      fmt: str = "txt",
                      comfy_url: str = COMFYUI_URL,
                      append_log: bool = True,
                      log_path: str = RESULT_LOG_PATH) -> Tuple[int, int]:
    """Process all images in a dir, write a manifest report. Returns (ok, failed)."""
    print(f"Scanning for images in: {input_dir}")
    images = find_images(input_dir, EXTENSIONS, recursive=True)

    if not images:
        print(f"No images found with extensions: {', '.join(EXTENSIONS)}")
        return 0, 0

    print(f"Found {len(images)} images\nStarting...\n")

    success = 0
    failed = 0

    with open(report_path, 'w', encoding='utf-8') as out:
        if fmt == "txt":
            out.write("=" * 60 + "\n")
            out.write(f"ComfyUI Manifest: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            out.write(f"ComfyUI URL: {comfy_url}\n")
            out.write(f"Input Directory: {input_dir}\n")
            out.write(f"Workflow: {workflow_label}\n")
            if text_prompt:
                out.write(f"Text: {text_prompt}\n")
            out.write("=" * 60 + "\n\n")

        for idx, image_path in enumerate(images, 1):
            rel_path = os.path.relpath(image_path, input_dir)
            print(f"[{idx}/{len(images)}] {rel_path}")

            try:
                output_info = run_workflow_for_image(
                    image_path, workflow_label, text_prompt=text_prompt,
                    comfy_url=comfy_url,
                )
            except Exception as e:
                output_info = f"{ERROR_SENTINEL} {e}"

            if append_log and log_path:
                append_result_log(output_info, image_path, workflow_label,
                                 text_prompt=text_prompt, log_path=log_path)

            out.write(format_output(output_info, image_path, rel_path,
                                    workflow_label, text_prompt, fmt))
            out.flush()

            if output_info.startswith(ERROR_SENTINEL):
                failed += 1
                print(f"  ✗ {output_info[len(ERROR_SENTINEL):].strip()[:100]}")
            else:
                success += 1
                print(f"  ✓ {output_info}")

        if fmt == "txt":
            out.write("=" * 60 + "\n")
            out.write("COMPLETE\n")
            out.write(f"Total: {len(images)}\n")
            out.write(f"Successful: {success}\n")
            out.write(f"Failed: {failed}\n")
            out.write("=" * 60 + "\n")

    return success, failed


def list_handles(workflow_label: str) -> int:
    try:
        workflow_path = ensure_api_workflow(workflow_label)
    except Exception as e:
        print(f"Error: Cannot resolve workflow '{workflow_label}': {e}",
              file=sys.stderr)
        return 1
    with open(workflow_path, "r", encoding="utf-8") as f:
        workflow = json.load(f)
    handles = _COMFY_HANDLES.discover_handles(workflow)
    print(f"Workflow: {workflow_label}")
    print(f"File:     {workflow_path}")
    if not handles:
        print("Handles:  (none)")
        return 0
    print(f"Handles:  {len(handles)}")
    print()
    for hid, spec in handles.items():
        print(f"  {hid}")
        print(f"    type   {spec['type']}")
        print(f"    node   {spec['node_id']}.{spec['field']}")
        print()
    return 0


def resolve_targets(file_args: Optional[List[str]],
                    positional_path: Optional[str]) -> List[str]:
    targets: List[str] = []
    if file_args:
        targets.extend(file_args)
    if positional_path is not None:
        targets.append(positional_path)
    return targets


def main() -> int:
    parser = argparse.ArgumentParser(
        prog='comfy_server.py',
        description='Run ComfyUI img2img workflows over images (caption_server analogue).',
        epilog=(
            'Examples:\n'
            '  python3 comfy_server.py --file image.png --workflow comfy_workflow_rmbg\n'
            '  python3 comfy_server.py image.png\n'
            '  python3 comfy_server.py images/ --workflow comfy_workflow_rmbg --output-format jsonl\n'
            '  python3 comfy_server.py --file i.png -w comfy_workflow_rmbg_prompted --text "remove background"\n'
            '  python3 comfy_server.py --status\n'
            '  python3 comfy_server.py --dump-workflows-json\n'
            '  python3 comfy_server.py -w comfy_workflow_rmbg --list-handles\n'
        ),
    )
    parser.add_argument('input_path', nargs='?', default=None,
                        help='Image file or directory (optional if --file is used)')
    parser.add_argument('--file', '-f', action='append', dest='files', default=None,
                        help='Explicit image file path (can be passed multiple times)')
    parser.add_argument('--workflow', '-w', type=str, default=None,
                        help=f'Workflow label (default: {DEFAULT_WORKFLOW_LABEL})')
    parser.add_argument('--text', '-t', type=str, default=None,
                        help='Text prompt for workflows that declare text handles')
    parser.add_argument('--output', '-o', type=str, default=None,
                        help='Output image path (single file) or report path (directory)')
    parser.add_argument('--output-format', type=str, choices=['txt', 'jsonl'],
                        default='txt',
                        help='Report format for directory processing')
    parser.add_argument('--log-file', type=str, default=RESULT_LOG_PATH,
                        help=f'Append log path (default: {RESULT_LOG_PATH})')
    parser.add_argument('--no-log', action='store_true',
                        help='Do not append to the log file')
    parser.add_argument('--status', '-s', action='store_true',
                        help='Check ComfyUI server reachability and exit')
    parser.add_argument('--dump-workflows-json', action='store_true',
                        help='Print workflow options and text-required labels as JSON and exit')
    parser.add_argument('--list-handles', action='store_true',
                        help='List handles of the selected workflow and exit')
    parser.add_argument('--url', type=str, default=COMFYUI_URL,
                        help=f'ComfyUI base URL (default: {COMFYUI_URL})')
    parser.add_argument('--timeout', type=int, default=TIMEOUT_SECONDS,
                        help=f'Per-image workflow timeout in seconds (default: {TIMEOUT_SECONDS})')

    args = parser.parse_args()

    if args.dump_workflows_json:
        print(json.dumps(get_workflow_metadata(), ensure_ascii=False))
        return 0

    if args.list_handles:
        workflow_label = args.workflow or DEFAULT_WORKFLOW_LABEL
        if not workflow_label:
            print(
                f"ERROR: No UI-format workflows in {UI_WORKFLOWS_DIR}/, "
                f"and no --workflow given.",
                file=sys.stderr,
            )
            return 1
        return list_handles(workflow_label)

    if args.status:
        if check_server_health(args.url):
            print(f"✓ ComfyUI reachable at {args.url}")
            return 0
        print(f"✗ ComfyUI not reachable at {args.url}")
        print_server_instructions(args.url)
        return 1

    if not _WORKFLOWS:
        print(
            f"ERROR: No workflows found in {UI_WORKFLOWS_DIR}/ "
            f"or {WORKFLOWS_DIR}/",
            file=sys.stderr,
        )
        return 1

    if not check_server_health(args.url):
        print_server_instructions(args.url)
        return 1

    workflow_label = args.workflow or DEFAULT_WORKFLOW_LABEL
    if not workflow_label:
        print(
            f"ERROR: No UI-format workflows in {UI_WORKFLOWS_DIR}/. "
            f"The catalog is empty, so there is no default. Either add "
            f"a UI-format .json there, or pass --workflow <stem> to "
            f"run an existing API-only workflow explicitly.",
            file=sys.stderr,
        )
        return 1
    if workflow_label not in _WORKFLOWS:
        print(
            f"ERROR: Workflow '{workflow_label}' not found.",
            file=sys.stderr,
        )
        avail = ", ".join(_WORKFLOW_LABELS) or "(none)"
        print(f"Available (UI catalog): {avail}", file=sys.stderr)
        return 1

    text_prompt = args.text
    if workflow_label in _ALL_TEXT_WORKFLOWS and not text_prompt:
        print(
            f"ERROR: Workflow '{workflow_label}' requires "
            f"--text \"...\"",
            file=sys.stderr,
        )
        return 1

    append_log = not args.no_log
    targets = resolve_targets(args.files, args.input_path)

    if not targets:
        print("No input provided. Enter image path: ", end='')
        p = input().strip()
        if not p:
            print("ERROR: No image path provided.", file=sys.stderr)
            return 1
        targets = [p]

    resolved = [os.path.abspath(t) for t in targets]
    for p in resolved:
        if not os.path.exists(p):
            print(f"ERROR: Path not found: {p}", file=sys.stderr)
            return 1

    # ---- Multiple explicit files ----
    if len(resolved) > 1:
        for single in resolved:
            if not (os.path.isfile(single) and is_image_file(single)):
                print(f"ERROR: Expected image file, got: {single}", file=sys.stderr)
                return 1
        if args.output:
            print("ERROR: --output not supported with multiple input files.",
                  file=sys.stderr)
            return 1
        exit_code = 0
        for single in resolved:
            info = process_single_image(
                single, workflow_label, text_prompt,
                output_path=None, comfy_url=args.url,
                append_log=append_log, log_path=args.log_file,
            )
            if info.startswith(ERROR_SENTINEL):
                exit_code = 1
            else:
                print(info)
        return exit_code

    input_path = resolved[0]
    single_image = os.path.isfile(input_path) and is_image_file(input_path)

    # ---- Single image ----
    if single_image:
        print("=" * 60, file=sys.stderr)
        print(f"ComfyUI: {args.url}", file=sys.stderr)
        print(f"Input: {input_path}", file=sys.stderr)
        print(f"Workflow: {workflow_label}", file=sys.stderr)
        if text_prompt:
            print(f"Text: {text_prompt}", file=sys.stderr)
        print("=" * 60, file=sys.stderr)
        print("", file=sys.stderr)

        output_info = process_single_image(
            input_path, workflow_label, text_prompt,
            output_path=args.output, comfy_url=args.url,
            append_log=append_log, log_path=args.log_file,
        )
        if not output_info.startswith(ERROR_SENTINEL):
            print(output_info)
            return 0
        return 1

    # ---- Directory ----
    if not os.path.isdir(input_path):
        print(f"ERROR: Not a directory: {input_path}", file=sys.stderr)
        return 1

    if args.output:
        report_path = args.output
    else:
        ext = "jsonl" if args.output_format == "jsonl" else "txt"
        report_path = os.path.join(
            input_path, f"comfy_manifest_{Path(input_path).name}.{ext}"
        )

    print("=" * 60)
    print(f"ComfyUI: {args.url}")
    print(f"Input Dir: {input_path}")
    print(f"Workflow: {workflow_label}")
    if text_prompt:
        print(f"Text: {text_prompt}")
    print("=" * 60)
    print()

    success, failed = process_directory(
        input_path, workflow_label, text_prompt,
        report_path=report_path, fmt=args.output_format,
        comfy_url=args.url,
        append_log=append_log, log_path=args.log_file,
    )

    print("\n" + "=" * 50)
    print("COMPLETE")
    print(f"Total: {success + failed}  OK: {success}  Failed: {failed}")
    print(f"Report: {report_path}")
    print("=" * 50)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n\nInterrupted by user.", file=sys.stderr)
        sys.exit(130)
