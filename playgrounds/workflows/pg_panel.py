"""Panel: list rendering, launch actions, version polling, filter."""

PG_PANEL_JS = r"""
import {
    listWorkflows, launchWorkflow, comfyStatus, version,
} from "./pg_client.js";
import { flashStatus } from "./pgkit/panel_core.js";

const VERSION_POLL_MS = 2000;

let _workflows       = [];
let _version         = "";
let _comfyReachable  = false;
let _comfyUrl        = "";
let _pollTimer       = null;
let _launching       = new Set();
let _refreshInProgress = false;
let _filterText      = "";

/* ============================================================
   Install
   ============================================================ */

export async function installPanel() {
    document.getElementById("wfRefreshBtn")
        .addEventListener("click", refreshAll);

    const filterInput = document.getElementById("wfFilter");
    if (filterInput) {
        filterInput.addEventListener("input", () => {
            _filterText = filterInput.value;
            render();
        });
        /* Escape clears the filter.  Saves the backspace spree. */
        filterInput.addEventListener("keydown", (ev) => {
            if (ev.key === "Escape") {
                filterInput.value = "";
                _filterText = "";
                render();
            }
        });
    }

    const list = document.getElementById("wfList");
    list.addEventListener("click", onListClick);

    await refreshAll();
    _startPolling();
}

/* ============================================================
   Filter
   ============================================================
   Matching rules, applied in order:

     · "ui:"      — only workflows with a UI source (in
                    comfy_workflow_ui/).  Optional substring after
                    the colon narrows further.
     · "api:"     — only workflows with an API file (converted or
                    hand-placed).  Optional substring after the colon.
     · "handle:"  — only workflows declaring {{handle}} tokens.
                    Optional substring after the colon.
     · Anything else — case-insensitive substring match against the
                       workflow name.

   Prefix matching is case-insensitive (both the prefix keyword and
   the following fragment are compared lowercase).  Whitespace around
   the query is trimmed — "  ui:  " behaves like "ui:".

   The filter is client-side only — it never affects what the
   playground asks the server for.  `_workflows` always holds the
   full list; filtering narrows what's rendered.  A poll-driven
   `_refreshWorkflows()` re-runs `render()`, which re-applies the
   current `_filterText`, so filter state survives background
   refreshes without any explicit preservation code.
   ============================================================ */

function _matchesFilter(wf) {
    const q = _filterText.trim().toLowerCase();
    if (!q) return true;

    if (q.startsWith("ui:")) {
        if (!wf.is_ui) return false;
        const want = q.slice(3).trim();
        return !want || wf.name.toLowerCase().includes(want);
    }
    if (q.startsWith("api:")) {
        if (!wf.has_api) return false;
        const want = q.slice(4).trim();
        return !want || wf.name.toLowerCase().includes(want);
    }
    if (q.startsWith("handle:")) {
        if (!wf.handle_count || wf.handle_count <= 0) return false;
        const want = q.slice(7).trim();
        return !want || wf.name.toLowerCase().includes(want);
    }

    return wf.name.toLowerCase().includes(q);
}

/* ============================================================
   Refresh
   ============================================================ */

async function refreshAll() {
    if (_refreshInProgress) return;
    _refreshInProgress = true;
    try {
        await Promise.all([
            _refreshComfyStatus(),
            _refreshWorkflows(),
        ]);
    } finally {
        _refreshInProgress = false;
    }
}

async function _refreshComfyStatus() {
    const resp = await comfyStatus();
    if (resp && resp.success) {
        _comfyReachable = !!resp.reachable;
        _comfyUrl = resp.url || "";
        _renderComfyStatus();
    }
}

async function _refreshWorkflows() {
    flashStatus("Loading workflows\u2026", "");
    const resp = await listWorkflows();
    if (!resp || !resp.success) {
        flashStatus(
            "Load failed: " + ((resp && resp.message) || "unknown"),
            "bad",
        );
        return;
    }
    _workflows = resp.workflows || [];
    _version = resp.version || "";
    render();
    flashStatus("Loaded " + _workflows.length + " workflow(s)", "ok");
}

/* ============================================================
   Version polling — notice on-disk changes without a manual refresh
   ============================================================ */

function _startPolling() {
    if (_pollTimer) return;
    _pollTimer = setInterval(_pollVersion, VERSION_POLL_MS);
}

async function _pollVersion() {
    if (document.hidden) return;
    if (_refreshInProgress) return;
    if (_launching.size > 0) return;

    try {
        const resp = await version();
        if (resp && resp.success && resp.version
            && resp.version !== _version) {
            await _refreshWorkflows();
        }
    } catch (_) {}
}

/* ============================================================
   Rendering
   ============================================================ */

function _renderComfyStatus() {
    const el = document.getElementById("wfComfyStatus");
    if (!el) return;
    if (_comfyReachable) {
        el.className = "wf-comfy ok";
        el.textContent = "\u2713 ComfyUI reachable at " + _comfyUrl;
    } else {
        el.className = "wf-comfy bad";
        el.textContent = "\u2717 ComfyUI not reachable at " + _comfyUrl;
    }
}

function _updateCount(shown) {
    const el = document.getElementById("wfCount");
    if (!el) return;
    if (_filterText.trim()) {
        el.textContent = shown + " of " + _workflows.length;
    } else {
        el.textContent = _workflows.length + " total";
    }
}

function render() {
    const list = document.getElementById("wfList");
    if (!list) return;
    list.innerHTML = "";

    if (_workflows.length === 0) {
        _updateCount(0);
        const empty = document.createElement("div");
        empty.className = "wf-empty";
        empty.textContent = "No workflows found in comfy_workflow_ui/";
        list.appendChild(empty);
        return;
    }

    const filtered = _workflows.filter(_matchesFilter);
    _updateCount(filtered.length);

    if (filtered.length === 0) {
        const empty = document.createElement("div");
        empty.className = "wf-empty";
        empty.textContent =
            "No workflows match \u201c" + _filterText + "\u201d.  "
            + "Try a name fragment, or a prefix: ui:, api:, handle:";
        list.appendChild(empty);
        return;
    }

    for (const wf of filtered) {
        list.appendChild(makeWorkflowRow(wf));
    }
}

function makeWorkflowRow(wf) {
    const row = document.createElement("div");
    row.className = "wf-row";
    row.dataset.name = wf.name;

    const name = document.createElement("div");
    name.className = "wf-name";
    name.textContent = wf.name;
    const srcPath = wf.ui_path || wf.api_path || "";
    if (srcPath) name.title = srcPath;
    row.appendChild(name);

    const meta = document.createElement("div");
    meta.className = "wf-meta";

    const badges = document.createElement("div");
    badges.className = "wf-badges";

    if (wf.is_ui) {
        const b = document.createElement("span");
        b.className = "wf-badge ui";
        b.textContent = "UI";
        b.title = "Has UI-format source in comfy_workflow_ui/";
        badges.appendChild(b);
    }

    if (wf.has_api) {
        const b = document.createElement("span");
        b.className = "wf-badge api";
        b.textContent = "API";
        b.title = "Has an API-format file in comfy_workflow_to_api_converted/";
        badges.appendChild(b);
    }

    if (wf.handle_count > 0) {
        const b = document.createElement("span");
        b.className = "wf-badge handle";
        b.textContent = wf.handle_count + " handle"
            + (wf.handle_count === 1 ? "" : "s");
        b.title = "Declares handles that need values: "
            + (wf.handle_ids || []).join(", ")
            + " \u2014 Launch will report these instead of queueing";
        badges.appendChild(b);
    }

    meta.appendChild(badges);

    const actions = document.createElement("div");
    actions.className = "wf-actions";

    const launchBtn = document.createElement("button");
    launchBtn.type = "button";
    const isLaunching = _launching.has(wf.name);
    launchBtn.textContent = isLaunching ? "Launching\u2026" : "Launch";
    launchBtn.disabled = isLaunching || !_comfyReachable;
    launchBtn.dataset.action = "launch";
    if (!_comfyReachable) {
        launchBtn.title = "ComfyUI is not reachable \u2014 start it first";
    } else if (wf.handle_count > 0) {
        launchBtn.title =
            "Queues if the workflow has no handles; this one does, "
            + "so Launch will list the required handles instead of "
            + "queueing.";
    } else {
        launchBtn.title = "Convert (if needed) and queue this workflow in ComfyUI";
    }
    actions.appendChild(launchBtn);

    meta.appendChild(actions);
    row.appendChild(meta);

    return row;
}

/* ============================================================
   Events
   ============================================================ */

async function onListClick(ev) {
    const btn = ev.target.closest("[data-action]");
    if (!btn) return;
    const row = btn.closest(".wf-row");
    if (!row) return;
    const name = row.dataset.name;
    if (btn.dataset.action === "launch") {
        await _launch(name);
    }
}

async function _launch(name) {
    if (_launching.has(name)) return;

    if (!_comfyReachable) {
        flashStatus(
            "ComfyUI is not reachable \u2014 start it first",
            "bad",
        );
        return;
    }

    _launching.add(name);
    render();
    flashStatus("Launching " + name + "\u2026", "");

    try {
        const resp = await launchWorkflow(name);
        if (!resp || !resp.success) {
            flashStatus(
                "Launch failed: " + ((resp && resp.message) || "unknown"),
                "bad",
            );
            if (resp && resp.handles) {
                try {
                    console.log(
                        "[wf] handles required for '" + name + "':",
                        resp.handles,
                    );
                } catch (_) {}
            }
            return;
        }
        flashStatus(resp.message || "Queued", "ok");
        await _refreshComfyStatus();
    } catch (e) {
        flashStatus(
            "Launch failed: " + (e && e.message || e),
            "bad",
        );
    } finally {
        _launching.delete(name);
        render();
    }
}
"""