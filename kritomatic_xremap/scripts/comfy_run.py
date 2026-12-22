#!/usr/bin/env python3
"""
comfy_run.py — minimal direct runner for any converted ComfyUI workflow.

In the spirit of bg_remove.py: set WORKFLOW_NAME (a label from the same
list the GUI shows) and IMAGE_PATH, run. No GUI.

Either or both can be overridden on the command line:

    python comfy_run.py                              # both from script
    python comfy_run.py photo.png                    # override image only
    python comfy_run.py --workflow RMBG              # override workflow only
    python comfy_run.py photo.png --workflow RMBG    # override both

Whichever is not supplied on the CLI falls back to the value compiled
into the script (IMAGE_PATH / WORKFLOW_NAME below).

The workflow file need not exist under comfy_workflow_to_api_converted/;
if only the UI-format source is present, `comfy_bridge.ensure_api_workflow`
converts it on the fly (cached) before loading.

Handle policy (matches comfy_server.py):
  - image_filename → auto-filled with the uploaded image
  - text / string / prompt → filled from TEXT_PROMPT (required if present)
  - anything else → refuse before contacting ComfyUI, naming the handle

Discover valid workflow labels with:
    python3 comfy_server.py --dump-workflows-json

Output:
    <input_stem><OUTPUT_SUFFIX>.<ext> next to the input. The resolved
    output path is printed to stdout (last line); diagnostics go to stderr.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path

import requests

SCRIPT_DIR = Path(__file__).parent
sys.path.insert(0, str(SCRIPT_DIR))

from comfy_bridge import ensure_api_workflow          # noqa: E402
from comfy_handles import discover_handles, fill_handles   # noqa: E402

# ===== CONFIGURABLE SETTINGS =====
WORKFLOW_NAME = "RMBG"              # label from `comfy_server.py --dump-workflows-json`
IMAGE_PATH    = "path/to/image.png" # default input; overridden by positional arg
TEXT_PROMPT   = None                # required only for text workflows
OUTPUT_SUFFIX = "_output"           # appended to <input_stem> for the output file
COMFYUI_URL   = "http://127.0.0.1:8188"
# =================================

TEXT_HANDLE_TYPES = {"text", "string", "prompt"}


def eprint(*args, **kwargs):
    print(*args, file=sys.stderr, **kwargs)


# ---------------------------------------------------------------------------
# ComfyUI API
# ---------------------------------------------------------------------------

def upload_image(file_path, comfy_url):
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


def queue_prompt(workflow, comfy_url):
    response = requests.post(f"{comfy_url}/prompt", json={"prompt": workflow})
    if response.status_code != 200:
        raise RuntimeError(f"Queue failed: {response.status_code} {response.text}")
    return response.json()["prompt_id"]


def wait_for_completion(prompt_id, comfy_url):
    while True:
        response = requests.get(f"{comfy_url}/history/{prompt_id}")
        if response.status_code == 200:
            history = response.json()
            if prompt_id in history:
                return history[prompt_id]
        time.sleep(1)


def get_output_images(history):
    images = []
    for node_out in history.get("outputs", {}).values():
        if "images" in node_out:
            images.extend(node_out["images"])
    return images


def download_image(image_info, save_path, comfy_url):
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


def output_extension(image_info):
    fn = image_info.get("filename", "")
    ext = Path(fn).suffix.lower()
    return ext if ext else ".png"


# ---------------------------------------------------------------------------
# Main flow
# ---------------------------------------------------------------------------

def run(image_path, workflow_name):
    # 1. Resolve workflow label → API-format path (converts UI→API if needed).
    try:
        api_path = ensure_api_workflow(workflow_name, url=COMFYUI_URL)
    except Exception as e:
        eprint(f"Error: Cannot resolve workflow '{workflow_name}': {e}")
        return None

    with open(api_path, "r", encoding="utf-8") as f:
        workflow = json.load(f)

    # 2. Discover handles.
    handles = discover_handles(workflow)
    if not handles:
        eprint(f"Error: Workflow '{workflow_name}' declares no handles.")
        return None

    # 3. Upload image.
    try:
        uploaded_filename = upload_image(image_path, COMFYUI_URL)
    except RuntimeError as e:
        eprint(f"Error: {e}")
        return None

    # 4. Build value map. Refuse unsupported handle types before submitting.
    values = {}
    unsupported = []
    text_handles = []
    for hid, spec in handles.items():
        htype = spec["type"]
        if htype == "image_filename":
            values[hid] = uploaded_filename
        elif htype in TEXT_HANDLE_TYPES:
            text_handles.append(hid)
        else:
            unsupported.append((hid, htype, spec["node_id"], spec["field"]))

    if unsupported:
        eprint("Error: Workflow declares unsupported handle types:")
        for hid, htype, nid, field in unsupported:
            eprint(f"  handle '{hid}' (type '{htype}', node {nid}.{field})")
        return None

    if text_handles:
        if not TEXT_PROMPT:
            eprint(f"Error: Workflow requires TEXT_PROMPT "
                   f"(handles: {text_handles}). Set it at the top of "
                   f"this script.")
            return None
        for hid in text_handles:
            values[hid] = TEXT_PROMPT

    # 5. Fill and validate.
    try:
        fill_handles(workflow, values)
    except RuntimeError as e:
        eprint(f"Error: {e}")
        return None

    # 6. Queue and wait.
    try:
        prompt_id = queue_prompt(workflow, COMFYUI_URL)
        history = wait_for_completion(prompt_id, COMFYUI_URL)
    except RuntimeError as e:
        eprint(f"Error: {e}")
        return None

    images = get_output_images(history)
    if not images:
        eprint("Error: No output images generated.")
        return None

    # 7. Save next to input.
    inp = Path(image_path)
    ext = output_extension(images[0])
    output_path = inp.parent / f"{inp.stem}{OUTPUT_SUFFIX}{ext}"

    if not download_image(images[0], str(output_path), COMFYUI_URL):
        eprint(f"Error: Failed to download output image to {output_path}")
        return None

    return str(output_path)


def main():
    parser = argparse.ArgumentParser(
        prog="comfy_run.py",
        description=(
            "Run a converted ComfyUI workflow against an image. "
            "Both the image path and the workflow label are optional; "
            "whichever is omitted falls back to the value compiled "
            "into this script (IMAGE_PATH / WORKFLOW_NAME)."
        ),
    )
    parser.add_argument(
        "image_path", nargs="?", default=None,
        help=f"Input image path (default: {IMAGE_PATH!r} from script).",
    )
    parser.add_argument(
        "--workflow", dest="workflow_name", default=None,
        help=f"Workflow label (default: {WORKFLOW_NAME!r} from script). "
             f"Discover labels with `comfy_server.py --dump-workflows-json`.",
    )
    args = parser.parse_args()

    image_path    = args.image_path    or IMAGE_PATH
    workflow_name = args.workflow_name or WORKFLOW_NAME

    if not os.path.exists(image_path):
        eprint(f"Error: Input file not found: {image_path}")
        return 1

    eprint(f"Workflow: {workflow_name}")
    eprint(f"Input:    {image_path}")

    output_path = run(image_path, workflow_name)

    if output_path:
        eprint("✓ Success")
        print(output_path)  # stdout: only the resolved path
        return 0
    eprint("✗ Failed")
    return 1


if __name__ == "__main__":
    sys.exit(main())
