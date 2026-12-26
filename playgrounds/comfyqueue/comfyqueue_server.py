"""HTTP routes for the comfyqueue playground.

Routes
======
    POST /queue_snapshot       normalized view of ComfyUI /api/queue
    POST /history_snapshot     latest entries from ComfyUI /history
    POST /cancel_job           cancel one prompt_id
    POST /cancel_queued        cancel all pending
    POST /cancel_running       interrupt the running one
    POST /cancel_all           interrupt running + cancel all pending
    POST /comfy_status         reachability check
    POST /diff                 semantic diff of two graphs by prompt_id
    POST /playground_reregister
"""

import hashlib

import requests

from pgruntime.daemon_registry import reregister_handler
from pgruntime.ports import port_for


COMFYUI_URL = "http://127.0.0.1:8188"
HTTP_TIMEOUT = 10

PLAYGROUND_ID   = "comfyqueue"
PLAYGROUND_NAME = "Comfy Queue"
PLAYGROUND_PORT = port_for(PLAYGROUND_ID)

LAYER_SLOTS = []

HISTORY_LIMIT = 30


def _log(msg):
    print(f"[comfyqueue] {msg}", flush=True)


def _comfy_get(path, timeout=HTTP_TIMEOUT):
    return requests.get(f"{COMFYUI_URL}{path}", timeout=timeout)


def _comfy_post(path, body=None, timeout=HTTP_TIMEOUT):
    return requests.post(f"{COMFYUI_URL}{path}", json=body or {}, timeout=timeout)


# ---------------------------------------------------------------------------
#  Normalization
# ---------------------------------------------------------------------------

def _graph_signature(graph):
    """Structure-only hash (node IDs + class types, inputs excluded)."""
    if not isinstance(graph, dict):
        return None
    h = hashlib.sha256()
    for nid in sorted(graph.keys()):
        node = graph[nid]
        if not isinstance(node, dict):
            continue
        h.update(f"{nid}:{node.get('class_type', '')}\n".encode("utf-8", "replace"))
    return h.hexdigest()[:12]


def _normalize_queue_item(item, state):
    if not isinstance(item, (list, tuple)) or len(item) < 3:
        return None
    number = item[0] if len(item) > 0 else 0
    prompt_id = str(item[1]) if len(item) > 1 else ""
    graph = item[2] if len(item) > 2 else {}
    extra = item[3] if len(item) > 3 and isinstance(item[3], dict) else {}
    create_time = extra.get("create_time", 0)
    if not isinstance(create_time, (int, float)):
        create_time = 0
    return {
        "prompt_id":          prompt_id,
        "job_number":         number,
        "create_time_ms":     int(create_time),
        "state":              state,
        "workflow_signature": _graph_signature(graph),
        "node_count":         len(graph) if isinstance(graph, dict) else 0,
    }


# ---------------------------------------------------------------------------
#  Handlers
# ---------------------------------------------------------------------------

def handle_queue_snapshot(_payload):
    try:
        r = _comfy_get("/api/queue")
        if r.status_code != 200:
            return {"success": False, "comfy_reachable": False,
                    "comfy_url": COMFYUI_URL,
                    "message": f"ComfyUI queue: HTTP {r.status_code}"}
        data = r.json()
    except Exception as e:
        return {"success": False, "comfy_reachable": False,
                "comfy_url": COMFYUI_URL, "message": str(e)}

    running = [n for n in (
        _normalize_queue_item(i, "running")
        for i in (data.get("queue_running") or [])
    ) if n]
    pending = [n for n in (
        _normalize_queue_item(i, "pending")
        for i in (data.get("queue_pending") or [])
    ) if n]
    pending.sort(key=lambda x: (x.get("create_time_ms") or 0,
                                x.get("job_number") or 0))

    return {
        "success":         True,
        "comfy_reachable": True,
        "comfy_url":       COMFYUI_URL,
        "running":         running,
        "pending":         pending,
    }


def handle_history_snapshot(_payload):
    try:
        r = _comfy_get("/history")
        if r.status_code != 200:
            return {"success": False,
                    "message": f"ComfyUI history: HTTP {r.status_code}"}
        history = r.json()
    except Exception as e:
        return {"success": False, "message": str(e)}

    entries = []
    for pid, entry in history.items():
        if not isinstance(entry, dict):
            continue
        pt = entry.get("prompt")
        graph = None
        number = 0
        create_time = 0
        if isinstance(pt, (list, tuple)):
            if len(pt) > 0: number = pt[0]
            if len(pt) > 2: graph = pt[2]
            if len(pt) > 3 and isinstance(pt[3], dict):
                create_time = pt[3].get("create_time", 0)
        so = entry.get("status") or {}
        entries.append({
            "prompt_id":          str(pid),
            "job_number":         number,
            "create_time_ms":     int(create_time) if isinstance(create_time, (int, float)) else 0,
            "status":             so.get("status_str", "unknown"),
            "completed":          bool(so.get("completed", False)),
            "workflow_signature": _graph_signature(graph),
            "node_count":         len(graph) if isinstance(graph, dict) else 0,
        })

    entries.sort(
        key=lambda x: (x.get("create_time_ms") or 0, x.get("job_number") or 0),
        reverse=True,
    )
    return {"success": True, "history": entries[:HISTORY_LIMIT]}


def handle_cancel_job(payload):
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}
    pid = payload.get("prompt_id")
    if not pid or not isinstance(pid, str):
        return {"success": False, "message": "prompt_id required"}
    try:
        r = _comfy_post(f"/api/jobs/{pid}/cancel")
        if r.status_code >= 400:
            return {"success": False,
                    "message": f"ComfyUI: HTTP {r.status_code}"}
        return {"success": True, "message": f"Cancelled #{pid[:8]}"}
    except Exception as e:
        return {"success": False, "message": str(e)}


def handle_cancel_queued(_payload):
    try:
        r = _comfy_get("/api/queue")
        if r.status_code != 200:
            return {"success": False,
                    "message": f"ComfyUI: HTTP {r.status_code}"}
        data = r.json()
    except Exception as e:
        return {"success": False, "message": str(e)}

    pending = data.get("queue_pending") or []
    ids = [str(i[1]) for i in pending
           if isinstance(i, (list, tuple)) and len(i) >= 2 and i[1]]

    if not ids:
        return {"success": True, "cancelled": 0, "message": "No pending jobs"}

    try:
        r = _comfy_post("/api/jobs/cancel", {"job_ids": ids})
        if r.status_code >= 400:
            return {"success": False,
                    "message": f"ComfyUI: HTTP {r.status_code}"}
        return {"success": True, "cancelled": len(ids),
                "message": f"Cancelled {len(ids)} queued job(s)"}
    except Exception as e:
        return {"success": False, "message": str(e)}


def handle_cancel_running(_payload):
    try:
        r = _comfy_post("/api/interrupt")
        if r.status_code >= 400:
            return {"success": False,
                    "message": f"ComfyUI: HTTP {r.status_code}"}
        return {"success": True, "message": "Interrupted running job"}
    except Exception as e:
        return {"success": False, "message": str(e)}


def handle_cancel_all(_payload):
    interrupted = False
    try:
        r = _comfy_post("/api/interrupt")
        interrupted = r.status_code < 400
    except Exception:
        pass

    qresp = handle_cancel_queued({})
    queued = qresp.get("cancelled", 0) if qresp.get("success") else 0

    return {
        "success": True,
        "interrupted": interrupted,
        "cancelled": queued + (1 if interrupted else 0),
        "message": (f"Interrupted running job + cancelled {queued} queued"
                    if interrupted else f"Cancelled {queued} queued job(s)"),
    }


def handle_comfy_status(_payload):
    try:
        r = _comfy_get("/api/queue", timeout=3)
        reachable = r.status_code == 200
    except Exception:
        reachable = False
    return {"success": True, "reachable": reachable, "url": COMFYUI_URL}


# ---------------------------------------------------------------------------
#  Diff
# ---------------------------------------------------------------------------

def _fetch_graph(pid):
    try:
        r = _comfy_get(f"/history/{pid}")
        if r.status_code == 200:
            h = r.json()
            if pid in h:
                pt = h[pid].get("prompt")
                if isinstance(pt, (list, tuple)) and len(pt) > 2:
                    return pt[2]
    except Exception:
        pass
    try:
        r = _comfy_get("/api/queue")
        if r.status_code == 200:
            q = r.json()
            for item in (q.get("queue_running") or []) + (q.get("queue_pending") or []):
                if isinstance(item, (list, tuple)) and len(item) >= 3 \
                        and str(item[1]) == pid:
                    return item[2]
    except Exception:
        pass
    return None


def _diff_graphs(a, b):
    def nodes(g):
        if not isinstance(g, dict):
            return {}
        return {str(k): v for k, v in g.items() if isinstance(v, dict)}

    an, bn = nodes(a), nodes(b)
    added   = sorted(set(bn) - set(an))
    removed = sorted(set(an) - set(bn))
    changed = []
    for nid in sorted(set(an) & set(bn)):
        ai = an[nid].get("inputs") or {}
        bi = bn[nid].get("inputs") or {}
        diffs = []
        for k in sorted(set(ai) | set(bi)):
            av, bv = ai.get(k), bi.get(k)
            if av != bv:
                diffs.append({"key": k, "a": av, "b": bv})
        if diffs:
            changed.append({
                "node_id":        nid,
                "class_type":     an[nid].get("class_type") or bn[nid].get("class_type") or "?",
                "changed_inputs": diffs,
            })
    return {"added": added, "removed": removed, "changed": changed}


def handle_diff(payload):
    if not isinstance(payload, dict):
        return {"success": False, "message": "expected a JSON object"}
    a_id = payload.get("a")
    b_id = payload.get("b")
    if not a_id or not b_id:
        return {"success": False, "message": "a and b prompt_ids required"}

    ag = _fetch_graph(a_id)
    bg = _fetch_graph(b_id)
    if ag is None:
        return {"success": False, "message": f"could not fetch graph for {a_id}"}
    if bg is None:
        return {"success": False, "message": f"could not fetch graph for {b_id}"}

    return {"success": True, "a_id": a_id, "b_id": b_id,
            "diff": _diff_graphs(ag, bg)}


# ---------------------------------------------------------------------------
#  Routes
# ---------------------------------------------------------------------------

handle_playground_reregister = reregister_handler(
    PLAYGROUND_ID, PLAYGROUND_NAME, PLAYGROUND_PORT,
    layer_slots=LAYER_SLOTS,
)

ROUTES = {
    "/queue_snapshot":         handle_queue_snapshot,
    "/history_snapshot":       handle_history_snapshot,
    "/cancel_job":             handle_cancel_job,
    "/cancel_queued":          handle_cancel_queued,
    "/cancel_running":         handle_cancel_running,
    "/cancel_all":             handle_cancel_all,
    "/comfy_status":           handle_comfy_status,
    "/diff":                   handle_diff,
    "/playground_reregister":  handle_playground_reregister,
}

RAW_ROUTES = {}