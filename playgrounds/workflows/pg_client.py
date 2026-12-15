"""HTTP bridge for the workflows playground UI."""

PG_CLIENT_JS = r"""
async function _post(url, body) {
    try {
        const res = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
        });
        if (!res.ok) {
            return { success: false, message: "HTTP " + res.status };
        }
        return await res.json();
    } catch (e) {
        return { success: false, message: e.message || String(e) };
    }
}

export function listWorkflows() {
    return _post("/list_workflows", {});
}

export function launchWorkflow(name) {
    return _post("/launch_workflow", { name });
}

export function comfyStatus() {
    return _post("/comfy_status", {});
}

export function version() {
    return _post("/version", {});
}
"""