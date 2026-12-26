"""Panel logic for the comfyqueue playground."""

CQ_PANEL_JS = r"""
import {
    queueSnapshot, historySnapshot,
    cancelJob, cancelQueued, cancelRunning, cancelAll,
    diffJobs,
} from "./cq_client.js";
import { flashStatus } from "./pgkit/panel_core.js";

const POLL_MS = 1000;

let _state = {
    running: [],
    pending: [],
    history: [],
    comfyReachable: false,
    comfyUrl: "",
};
let _pollTimer = null;
let _refreshing = false;
let _cancelling = new Set();

/* ============ Install ============ */

export async function installPanel() {
    document.getElementById("cqRefreshBtn")
        .addEventListener("click", refreshAll);
    document.getElementById("cqCancelRunningBtn")
        .addEventListener("click", () => doBulk(cancelRunning, "running"));
    document.getElementById("cqCancelQueuedBtn")
        .addEventListener("click", () => doBulk(cancelQueued, "queued"));
    document.getElementById("cqCancelAllBtn")
        .addEventListener("click", () => doBulk(cancelAll, "all"));

    for (const id of ["cqRunningList", "cqPendingList", "cqHistoryList"]) {
        document.getElementById(id).addEventListener("click", onListClick);
    }

    const modal = document.getElementById("cqDiffModal");
    document.getElementById("cqDiffClose")
        .addEventListener("click", () => { modal.hidden = true; });
    modal.addEventListener("click", (ev) => {
        if (ev.target === modal) modal.hidden = true;
    });
    window.addEventListener("keydown", (ev) => {
        if (ev.key === "Escape" && !modal.hidden) modal.hidden = true;
    });

    await refreshAll();
    _startPolling();
}

/* ============ Refresh ============ */

async function refreshAll() {
    if (_refreshing) return;
    _refreshing = true;
    try {
        const [qs, hs] = await Promise.all([queueSnapshot(), historySnapshot()]);
        if (qs && qs.success) {
            _state.running = qs.running || [];
            _state.pending = qs.pending || [];
            _state.comfyReachable = !!qs.comfy_reachable;
            _state.comfyUrl = qs.comfy_url || _state.comfyUrl;
        } else {
            _state.comfyReachable = false;
            _state.comfyUrl = (qs && qs.comfy_url) || _state.comfyUrl;
            _state.running = [];
            _state.pending = [];
        }
        if (hs && hs.success) _state.history = hs.history || [];
        render();
    } finally {
        _refreshing = false;
    }
}

function _startPolling() {
    if (_pollTimer) return;
    _pollTimer = setInterval(() => {
        if (document.hidden) return;
        if (_cancelling.size > 0) return;
        refreshAll();
    }, POLL_MS);
}

/* ============ Render ============ */

function render() {
    _renderComfyStatus();
    _renderRunning();
    _renderPending();
    _renderHistory();
}

function _renderComfyStatus() {
    const el = document.getElementById("cqComfyStatus");
    if (!el) return;
    if (_state.comfyReachable) {
        el.className = "cq-comfy ok";
        el.textContent = "✓ ComfyUI reachable at " + (_state.comfyUrl || "…");
    } else {
        el.className = "cq-comfy bad";
        el.textContent = "✗ ComfyUI not reachable at " + (_state.comfyUrl || "…");
    }
}

function _renderRunning() {
    _fillList("cqRunningList", "cqRunningCount", _state.running,
              "Nothing running", (it) => makeQueueRow(it));
}

function _renderPending() {
    _fillList("cqPendingList", "cqPendingCount", _state.pending,
              "Queue is empty", (it) => makeQueueRow(it));
}

function _renderHistory() {
    _fillList("cqHistoryList", "cqHistoryCount", _state.history,
              "No history yet", (it, i) => makeHistoryRow(it, i));
}

function _fillList(listId, countId, items, emptyMsg, makeRow) {
    const list = document.getElementById(listId);
    const count = document.getElementById(countId);
    if (!list) return;
    list.innerHTML = "";
    if (count) count.textContent = items.length + " total";
    if (items.length === 0) {
        const e = document.createElement("div");
        e.className = "cq-empty";
        e.textContent = emptyMsg;
        list.appendChild(e);
        return;
    }
    items.forEach((it, i) => list.appendChild(makeRow(it, i)));
}

function _shortId(id) { return (id || "").slice(0, 8); }

function _humanTime(ms) {
    if (!ms) return "—";
    try {
        const d = new Date(ms);
        const p = (n) => String(n).padStart(2, "0");
        return p(d.getHours()) + ":" + p(d.getMinutes()) + ":" + p(d.getSeconds());
    } catch (e) { return String(ms); }
}

function makeQueueRow(item) {
    const row = document.createElement("div");
    row.className = "cq-row" + (item.state === "running" ? " running" : "");
    row.dataset.promptId = item.prompt_id;
    row.dataset.state = item.state;

    const head = document.createElement("div");
    head.className = "cq-row-head";

    const id = document.createElement("span");
    id.className = "cq-id";
    id.textContent = "#" + (item.job_number ?? "?");
    id.title = item.prompt_id || "";
    head.appendChild(id);

    const st = document.createElement("span");
    st.className = "cq-state " + (item.state || "unknown");
    st.textContent = item.state || "?";
    head.appendChild(st);

    const meta = document.createElement("span");
    meta.className = "cq-meta";
    meta.textContent = _humanTime(item.create_time_ms) + "  ·  " + _shortId(item.prompt_id);
    head.appendChild(meta);

    const actions = document.createElement("div");
    actions.className = "cq-row-actions";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "accent-red";
    btn.dataset.action = "cancel";
    const busy = _cancelling.has(item.prompt_id);
    btn.textContent = busy ? "…" : "✕ Cancel";
    btn.disabled = busy;
    actions.appendChild(btn);
    head.appendChild(actions);

    row.appendChild(head);
    return row;
}

function makeHistoryRow(item, index) {
    const row = document.createElement("div");
    row.className = "cq-row";
    row.dataset.promptId = item.prompt_id;
    row.dataset.index = String(index);

    const head = document.createElement("div");
    head.className = "cq-row-head";

    const id = document.createElement("span");
    id.className = "cq-id";
    id.textContent = "#" + (item.job_number ?? "?");
    id.title = item.prompt_id || "";
    head.appendChild(id);

    const stName = _mapHistoryState(item);
    const st = document.createElement("span");
    st.className = "cq-state " + stName;
    st.textContent = stName;
    head.appendChild(st);

    const meta = document.createElement("span");
    meta.className = "cq-meta";
    meta.textContent = _humanTime(item.create_time_ms) + "  ·  " + _shortId(item.prompt_id);
    head.appendChild(meta);

    const actions = document.createElement("div");
    actions.className = "cq-row-actions";
    if (index < _state.history.length - 1) {
        const d = document.createElement("button");
        d.type = "button";
        d.dataset.action = "diff";
        d.title = "Diff against the previous run";
        d.textContent = "Δ prev";
        actions.appendChild(d);
    }
    head.appendChild(actions);

    row.appendChild(head);
    return row;
}

function _mapHistoryState(item) {
    const s = (item.status || "").toLowerCase();
    if (s === "success") return "completed";
    if (s === "interrupted") return "cancelled";
    if (s === "cancelled") return "cancelled";
    if (s === "error") return "failed";
    return "completed";
}

/* ============ Row actions ============ */

async function onListClick(ev) {
    const btn = ev.target.closest("[data-action]");
    if (!btn) return;
    const row = btn.closest(".cq-row");
    if (!row) return;

    if (btn.dataset.action === "cancel") {
        await _cancelOne(row.dataset.promptId, btn);
    } else if (btn.dataset.action === "diff") {
        const idx = parseInt(row.dataset.index, 10);
        if (isNaN(idx) || idx + 1 >= _state.history.length) return;
        const current = _state.history[idx];
        const prev = _state.history[idx + 1];
        await _showDiff(prev, current);
    }
}

async function _cancelOne(pid, btn) {
    if (!pid || _cancelling.has(pid)) return;
    _cancelling.add(pid);
    btn.disabled = true;
    btn.textContent = "…";
    try {
        const resp = await cancelJob(pid);
        if (!resp || !resp.success) {
            flashStatus("Cancel failed: " + ((resp && resp.message) || "unknown"), "bad");
            btn.disabled = false;
            btn.textContent = "✕ Cancel";
        } else {
            flashStatus("Cancelled #" + _shortId(pid), "ok");
        }
    } catch (e) {
        flashStatus("Cancel error: " + (e && e.message || e), "bad");
        btn.disabled = false;
        btn.textContent = "✕ Cancel";
    } finally {
        _cancelling.delete(pid);
        await refreshAll();
    }
}

/* ============ Bulk actions ============ */

async function doBulk(fn, label) {
    flashStatus("Cancelling " + label + "…", "");
    try {
        const resp = await fn();
        if (!resp || !resp.success) {
            flashStatus("Cancel " + label + " failed: "
                        + ((resp && resp.message) || "unknown"), "bad");
            return;
        }
        flashStatus(resp.message || ("Cancelled " + label), "ok");
        await refreshAll();
    } catch (e) {
        flashStatus("Cancel " + label + " error: " + (e && e.message || e), "bad");
    }
}

/* ============ Diff modal ============ */

async function _showDiff(prev, current) {
    const modal = document.getElementById("cqDiffModal");
    const title = document.getElementById("cqDiffTitle");
    const body = document.getElementById("cqDiffBody");

    title.textContent = "Diff #" + (prev.job_number ?? "?")
        + " → #" + (current.job_number ?? "?");
    body.innerHTML = '<div class="cq-empty">Loading…</div>';
    modal.hidden = false;

    const resp = await diffJobs(prev.prompt_id, current.prompt_id);
    if (!resp || !resp.success) {
        body.innerHTML = "";
        const err = document.createElement("div");
        err.className = "cq-empty";
        err.textContent = "Diff failed: " + ((resp && resp.message) || "unknown");
        body.appendChild(err);
        return;
    }

    body.innerHTML = "";
    const { added = [], removed = [], changed = [] } = resp.diff || {};

    if (added.length === 0 && removed.length === 0 && changed.length === 0) {
        const same = document.createElement("div");
        same.className = "cq-empty";
        same.textContent = "No differences — the two graphs are identical.";
        body.appendChild(same);
        return;
    }

    if (added.length) {
        const h = document.createElement("h4");
        h.className = "added";
        h.textContent = "Added nodes (" + added.length + ")";
        body.appendChild(h);
        for (const nid of added) {
            const e = document.createElement("div");
            e.className = "cq-diff-entry added";
            e.textContent = "node " + nid;
            body.appendChild(e);
        }
    }
    if (removed.length) {
        const h = document.createElement("h4");
        h.className = "removed";
        h.textContent = "Removed nodes (" + removed.length + ")";
        body.appendChild(h);
        for (const nid of removed) {
            const e = document.createElement("div");
            e.className = "cq-diff-entry removed";
            e.textContent = "node " + nid;
            body.appendChild(e);
        }
    }
    if (changed.length) {
        const h = document.createElement("h4");
        h.className = "changed";
        h.textContent = "Changed nodes (" + changed.length + ")";
        body.appendChild(h);
        for (const c of changed) {
            const e = document.createElement("div");
            e.className = "cq-diff-entry changed";
            e.textContent = "node " + c.node_id
                + " (" + (c.class_type || "?") + ")";
            body.appendChild(e);
            for (const inp of (c.changed_inputs || [])) {
                const sub = document.createElement("div");
                sub.style.paddingLeft = "16px";
                sub.style.fontSize = "10px";
                sub.style.color = "#7b8794";
                sub.textContent = "· " + inp.key + ": "
                    + _fmt(inp.a) + " → " + _fmt(inp.b);
                body.appendChild(sub);
            }
        }
    }
}

function _fmt(v) {
    if (v === null || v === undefined) return "(none)";
    if (typeof v === "string") {
        return v.length > 60 ? '"' + v.slice(0, 60) + '…"' : '"' + v + '"';
    }
    try { return JSON.stringify(v); } catch (e) { return String(v); }
}
"""