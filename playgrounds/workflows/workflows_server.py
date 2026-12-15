"""HTTP routes for the workflows playground.

Routes
======

    POST /list_workflows    Scan comfy_workflow_ui/ (and the API
                            dir) and return one row per workflow
                            with format, handle summary, and path.
                            Ordering respects comfy_bridge's
                            PREFERRED_WORKFLOWS first (that list is
                            what comfy_server.py's own catalog uses
                            for its dropdown ordering), then UI-
                            source workflows, then the rest
                            alphabetically.
    POST /launch_workflow   Convert the named workflow UI→API if
                            needed, check handles, and POST to
                            ComfyUI's /prompt.  Refuses if the
                            workflow declares handles (they need
                            values a bare launcher cannot supply).
    POST /comfy_status      ComfyUI reachability check.
    POST /version           mtime hash of the workflow directories;
                            browser polls this to notice on-disk
                            changes.
    POST /playground_reregister  Daemon re-register (boilerplate).

The heavy lifting is done by `comfy_bridge` and `comfy_server` —
both from `kritomatic_xremap/scripts/`, imported via a sibling-
relative path.  This module is only the HTTP glue and the handle-
detection decision.
"""

import hashlib
import json
import os
import sys
import threading
from pathlib import Path

from pgruntime.daemon_registry import reregister_handler
from pgruntime.ports import port_for


# ---------------------------------------------------------------------------
#  Import the existing ComfyUI infrastructure
# ---------------------------------------------------------------------------
#
# `comfy_bridge.py` and `comfy_server.py` live at
# `<repo>/kritomatic_xremap/scripts/`.  Sibling to `playgrounds/`,
# so the relative path from this file is a fixed three-step walk:
#   playgrounds/workflows/workflows_server.py
#     └─ parents[0] = workflows/
#     └─ parents[1] = playgrounds/
#     └─ parents[2] = kritomatic/
#     └─ parents[2] / "kritomatic_xremap" / "scripts" = the scripts dir
#
# Adding scripts/ to sys.path lets `import comfy_bridge` work the
# same way it works from the CLI tools themselves.

_SCRIPTS_DIR = (
    Path(__file__).resolve().parents[2]
    / "kritomatic_xremap" / "scripts"
)


# ---------------------------------------------------------------------------
#  comfy-cli venv bootstrap
# ---------------------------------------------------------------------------
#
# `comfy_workflow_to_api_converter.py` shells out to `comfy`, the
# console script from comfy-cli, when converting a UI-format workflow
# to API format.  That executable lives in the project's venv — not
# on the system PATH when this playground is started from the system
# python.  `shutil.which("comfy")` misses it and conversion fails
# with "install comfy-cli".
#
# Same fix as `deeppeek/llm_scripts/_comfy_common.py` (its
# `_bootstrap_comfy_venv`) and as `nautilus_scripts/comfy.py` (its
# `_find_project_venv`): walk from the scripts dir upward looking for
# `.venv` / `venv` / `env` directories containing an executable
# `comfy`, and prepend that venv's `bin/` to PATH.  Idempotent — a
# second call finds the venv already on PATH and does nothing.
#
# We do NOT add site-packages to sys.path: this module uses the
# system Python's libraries (json, hashlib, pgruntime, pgkit), and
# letting the venv shadow those could surprise.  The venv only needs
# to provide the `comfy` executable; its own deps resolve via its
# own shebang.

_VENV_DIR_NAMES = (".venv", "venv", "env")


def _bootstrap_comfy_venv():
    """Prepend the project venv's `bin/` to PATH if a `comfy`
    executable is found.

    Walks from `_SCRIPTS_DIR` upward (the converter's home — likely
    closest to the venv), looking for `.venv` / `venv` / `env` dirs
    that contain an executable `comfy`.  Called once at module load,
    before the first `comfy_bridge` import, so the converter's
    `shutil.which("comfy")` sees the venv's bin/ from its first
    invocation.
    """
    for parent in (_SCRIPTS_DIR, *_SCRIPTS_DIR.parents):
        for name in _VENV_DIR_NAMES:
            candidate = parent / name
            bin_dir = candidate / "bin"
            if not bin_dir.is_dir():
                continue
            exe = bin_dir / "comfy"
            if not (exe.is_file() and os.access(str(exe), os.X_OK)):
                continue
            bin_str = str(bin_dir)
            path_parts = os.environ.get("PATH", "").split(os.pathsep)
            if bin_str not in path_parts:
                os.environ["PATH"] = (
                    bin_str + os.pathsep + os.environ.get("PATH", "")
                )
                print(
                    f"[workflows] comfy-cli venv activated: {candidate}",
                    flush=True,
                )
            os.environ.setdefault("VIRTUAL_ENV", str(candidate))
            return
    print(
        f"[workflows] no comfy-cli venv found under {_SCRIPTS_DIR} "
        f"or its parents — conversions may fail if comfy-cli is not "
        f"on PATH",
        flush=True,
    )


_bootstrap_comfy_venv()


if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

try:
    from comfy_bridge import (
        discover_workflows,
        ensure_api_workflow,
        is_ui_format,
        load_comfy_handles,
        ui_workflow_handle_types,
        UI_WORKFLOWS_DIR,
        WORKFLOWS_DIR,
        PREFERRED_WORKFLOWS,
    )
    from comfy_server import (
        check_server_health,
        queue_prompt,
        COMFYUI_URL,
    )
    _COMFY_HANDLES = load_comfy_handles()
    _COMFY_AVAILABLE = True
except Exception as _e:
    print(f"[workflows] ComfyUI helpers unavailable: {_e}", flush=True)
    _COMFY_AVAILABLE = False
    _COMFY_HANDLES = None
    UI_WORKFLOWS_DIR = None
    WORKFLOWS_DIR = None
    COMFYUI_URL = "http://127.0.0.1:8188"
    PREFERRED_WORKFLOWS = []


PLAYGROUND_ID   = "workflows"
PLAYGROUND_NAME = "Workflows"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = []  # no Krita integration — pure file-driven launcher


def _log(msg):
    print(f"[workflows] {msg}", flush=True)


# ---------------------------------------------------------------------------
#  Preferred-name ordering (shared with comfy_server.py)
# ---------------------------------------------------------------------------
#
# `comfy_bridge.PREFERRED_WORKFLOWS` is the *authoritative* ordering
# list — its docstring says "Add or remove workflow stems here to
# control their front-of-list order in dropdowns".  `comfy_server.py`
# honours it via `build_workflow_options()`, and the playground must
# honour it too, or the two views of "the catalog" disagree.
#
# The rank function returns the index into `PREFERRED_WORKFLOWS` for
# names that appear in it, else `len(PREFERRED_WORKFLOWS)` — a
# sentinel rank that is strictly greater than any preferred entry's
# rank, so preferred entries always sort first, in their declared
# order.  Non-preferred entries all tie on rank and fall through to
# the secondary sort keys (is_ui, then name).

_PREFERRED_RANK: dict = {}
for _i, _n in enumerate(PREFERRED_WORKFLOWS or []):
    _PREFERRED_RANK.setdefault(_n, _i)
_PREFERRED_MISS_RANK = len(PREFERRED_WORKFLOWS or [])


def _preferred_rank(name):
    return _PREFERRED_RANK.get(name, _PREFERRED_MISS_RANK)


# ---------------------------------------------------------------------------
#  Workflow discovery
# ---------------------------------------------------------------------------

def _scan_workflows():
    """Enumerate every workflow the bridge knows about.

    Sorted by:
      1. `PREFERRED_WORKFLOWS` index (preferred entries first, in
         their declared order — same ordering comfy_server.py's
         catalog uses),
      2. is_ui  (True first — UI-source workflows are the editable
         authoritative ones),
      3. name   (alphabetical).
    """
    if not _COMFY_AVAILABLE:
        return []

    try:
        workflows = discover_workflows(WORKFLOWS_DIR, UI_WORKFLOWS_DIR)
    except Exception as e:
        _log(f"discover_workflows failed: {e}")
        return []

    out = []
    for stem, _path in workflows.items():
        ui_path  = (UI_WORKFLOWS_DIR / f"{stem}.json") \
                   if UI_WORKFLOWS_DIR \
                   and (UI_WORKFLOWS_DIR / f"{stem}.json").is_file() \
                   else None
        api_path = (WORKFLOWS_DIR / f"{stem}.json") \
                   if WORKFLOWS_DIR \
                   and (WORKFLOWS_DIR / f"{stem}.json").is_file() \
                   else None

        is_ui   = ui_path is not None
        has_api = api_path is not None

        read_path = ui_path or api_path
        handle_ids:   list = []
        handle_types: list = []
        try:
            data = json.loads(read_path.read_text(encoding="utf-8"))
            if is_ui_format(data):
                types = ui_workflow_handle_types(data)
                handle_ids   = sorted(types)
                handle_types = sorted(types)
            else:
                handles = _COMFY_HANDLES.discover_handles(data)
                handle_ids   = sorted(handles.keys())
                handle_types = sorted(
                    {spec["type"] for spec in handles.values()}
                )
        except Exception as e:
            _log(f"could not read handles for {stem}: {e}")

        out.append({
            "name":         stem,
            "ui_path":      str(ui_path) if ui_path else None,
            "api_path":     str(api_path) if api_path else None,
            "is_ui":        is_ui,
            "has_api":      has_api,
            "has_handles":  len(handle_ids) > 0,
            "handle_count": len(handle_ids),
            "handle_ids":   handle_ids,
            "handle_types": handle_types,
        })

    out.sort(key=lambda d: (
        _preferred_rank(d["name"]),
        not d["is_ui"],
        d["name"],
    ))
    return out


def _compute_version():
    """mtime+size fingerprint over both workflow directories."""
    if not _COMFY_AVAILABLE:
        return "no-comfy"
    h = hashlib.sha256()
    for d in (UI_WORKFLOWS_DIR, WORKFLOWS_DIR):
        if not d or not d.is_dir():
            continue
        try:
            for p in sorted(d.glob("*.json")):
                if not p.is_file() or p.name.endswith(".meta.json"):
                    continue
                try:
                    st = p.stat()
                    h.update(
                        f"{p.parent.name}/{p.name}:"
                        f"{int(st.st_mtime)}:{st.st_size}".encode()
                    )
                except OSError:
                    pass
        except Exception:
            pass
    return h.hexdigest()[:16]


# ---------------------------------------------------------------------------
#  Handlers
# ---------------------------------------------------------------------------

def handle_list_workflows(_payload):
    if not _COMFY_AVAILABLE:
        return {
            "success": False,
            "message": (
                "ComfyUI helpers not available — expected at "
                f"{_SCRIPTS_DIR}/comfy_bridge.py"
            ),
        }
    try:
        workflows = _scan_workflows()
    except Exception as e:
        return {"success": False, "message": f"scan failed: {e}"}

    return {
        "success":   True,
        "workflows": workflows,
        "version":   _compute_version(),
    }


def handle_version(_payload):
    return {"success": True, "version": _compute_version()}


def handle_comfy_status(_payload):
    if not _COMFY_AVAILABLE:
        return {
            "success":   False,
            "reachable": False,
            "url":       COMFYUI_URL,
            "message":   "ComfyUI helpers not available",
        }
    try:
        reachable = check_server_health(COMFYUI_URL)
    except Exception as e:
        return {
            "success":   False,
            "reachable": False,
            "url":       COMFYUI_URL,
            "message":   str(e),
        }
    return {
        "success":   True,
        "reachable": reachable,
        "url":       COMFYUI_URL,
    }


def handle_launch_workflow(payload):
    """Attempt to queue a named workflow.

    Pipeline:
      1. Health check — ComfyUI must be up before we try anything.
      2. ensure_api_workflow(stem) — returns the API-format path,
         converting UI→API if needed (cached by the converter's
         sidecar).
      3. Load the API JSON and discover handles.
      4. If ANY handle exists (required or optional), refuse and
         return the handle list.
      5. Otherwise, queue via /prompt and report the prompt_id.
    """
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}
    if not _COMFY_AVAILABLE:
        return {"success": False, "message": "ComfyUI helpers not available"}

    stem = payload.get("name")
    if not stem or not isinstance(stem, str):
        return {"success": False, "message": "name required"}

    # 1. Health gate — a dead ComfyUI gives an unhelpful connection
    #    error three steps later; catch it here with a specific
    #    message.
    try:
        if not check_server_health(COMFYUI_URL):
            return {
                "success": False,
                "message": (
                    f"ComfyUI is not reachable at {COMFYUI_URL}.  "
                    f"Start ComfyUI and click Launch again."
                ),
            }
    except Exception as e:
        return {"success": False, "message": f"health check failed: {e}"}

    # 2. Resolve to an API-format file (converts if needed).
    try:
        api_path = ensure_api_workflow(stem, url=COMFYUI_URL)
    except Exception as e:
        return {
            "success": False,
            "message": (
                f"could not resolve workflow '{stem}' to API format: {e}"
            ),
        }

    try:
        workflow = json.loads(api_path.read_text(encoding="utf-8"))
    except Exception as e:
        return {"success": False, "message": f"could not load API file: {e}"}

    # 3. Handle check — any handle at all means we cannot bare-launch.
    try:
        handles = _COMFY_HANDLES.discover_handles(workflow)
    except Exception as e:
        return {"success": False, "message": f"handle scan failed: {e}"}

    if handles:
        handle_info = [
            {
                "id":       hid,
                "type":     spec["type"],
                "node_id":  spec["node_id"],
                "field":    spec["field"],
                "required": spec["required"],
            }
            for hid, spec in sorted(handles.items())
        ]
        _log(
            f"launch {stem}: refused — "
            f"{len(handles)} handle(s) need values"
        )
        return {
            "success": False,
            "message": (
                f"workflow '{stem}' declares {len(handles)} handle(s) "
                f"that need values before it can be queued — this "
                f"launcher cannot fill them.  Open the workflow in "
                f"ComfyUI's UI (drag the file from "
                f"{UI_WORKFLOWS_DIR}/{stem}.json into ComfyUI's "
                f"canvas), or use the dedicated CLI: "
                f"comfy_server.py --workflow {stem}"
            ),
            "handles": handle_info,
        }

    # 4. No handles — queue directly.
    try:
        prompt_id = queue_prompt(workflow, comfy_url=COMFYUI_URL)
    except Exception as e:
        return {"success": False, "message": f"queue failed: {e}"}

    _log(f"launch {stem}: queued prompt_id={prompt_id}")
    return {
        "success":   True,
        "prompt_id": prompt_id,
        "message":   f"queued '{stem}' as prompt_id {prompt_id}",
    }


handle_playground_reregister = reregister_handler(
    PLAYGROUND_ID, PLAYGROUND_NAME, PLAYGROUND_PORT,
    layer_slots=LAYER_SLOTS,
)


ROUTES = {
    "/list_workflows":         handle_list_workflows,
    "/launch_workflow":        handle_launch_workflow,
    "/comfy_status":           handle_comfy_status,
    "/version":                handle_version,
    "/playground_reregister":  handle_playground_reregister,
}

RAW_ROUTES = {}