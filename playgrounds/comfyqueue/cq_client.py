"""HTTP bridge for the comfyqueue playground UI."""

CQ_CLIENT_JS = r"""
async function _post(url, body) {
    try {
        const res = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
        });
        if (!res.ok) return { success: false, message: "HTTP " + res.status };
        return await res.json();
    } catch (e) {
        return { success: false, message: e.message || String(e) };
    }
}

export function queueSnapshot()  { return _post("/queue_snapshot",   {}); }
export function historySnapshot(){ return _post("/history_snapshot", {}); }
export function cancelJob(pid)   { return _post("/cancel_job",  { prompt_id: pid }); }
export function cancelQueued()   { return _post("/cancel_queued",  {}); }
export function cancelRunning()  { return _post("/cancel_running", {}); }
export function cancelAll()      { return _post("/cancel_all",     {}); }
export function diffJobs(a, b)   { return _post("/diff", { a, b }); }
"""