"""CSS and panel body for the comfyqueue playground."""

CQ_CSS = r"""
  #ui {
    width: min(1200px, calc(100vw - 24px)) !important;
    max-width: min(1200px, calc(100vw - 24px)) !important;
    max-height: calc(100vh - 24px) !important;
  }
  #collapseBtn { display: none !important; }

  .cq-comfy {
    padding: 6px 10px;
    border-radius: 2px;
    font-size: 10px;
    margin-bottom: 8px;
    border: 1px solid transparent;
    letter-spacing: 0.04em;
  }
  .cq-comfy.ok  { color:#00e5ff; border-color:rgba(0,229,255,0.40); background:rgba(0,229,255,0.05); }
  .cq-comfy.bad { color:#d48590; border-color:rgba(212,133,144,0.40); background:rgba(212,133,144,0.05); }

  .cq-actions { display:flex; gap:6px; margin-bottom:10px; }
  .cq-actions button { flex:1 1 auto; padding:6px 10px; font-size:10px; letter-spacing:0.10em; }
  .cq-actions button.accent-red { border-color:rgba(255,105,125,0.80); color:#ffb0bc; }
  .cq-actions button.accent-red:hover:not(:disabled) {
    border-color:rgba(255,130,150,1.00); color:#ffd0d8; background:rgba(220,90,110,0.12);
  }
  .cq-actions button:disabled { opacity:0.32; cursor:not-allowed; }

  .cq-section { margin-top:12px; }
  .cq-section-title {
    display:flex; align-items:center; gap:8px;
    padding:5px 0; border-bottom:1px solid #1e2836;
    font-size:9px; font-weight:700; letter-spacing:0.14em;
    text-transform:uppercase; color:#5a6774; margin-bottom:6px;
  }
  .cq-count { color:#3d4756; font-size:9px; font-variant-numeric:tabular-nums; margin-left:auto; }

  .cq-list { display:flex; flex-direction:column; gap:5px; }
  .cq-empty { color:#3d4756; font-size:10px; font-style:italic; padding:6px 4px; }

  .cq-row {
    display:flex; flex-direction:column;
    border:1px solid #223040; border-radius:3px;
    padding:6px 8px; background:#0e1622; gap:5px;
    transition:border-color 0.1s ease;
  }
  .cq-row:hover { border-color:#34445a; }
  .cq-row.running { border-color:rgba(0,229,255,0.40); background:rgba(0,229,255,0.04); }

  .cq-row-head { display:flex; align-items:center; gap:8px; }
  .cq-id {
    font-size:11px; font-weight:700; letter-spacing:0.04em;
    font-variant-numeric:tabular-nums; color:#b8c4d2;
  }
  .cq-row.running .cq-id { color:#00e5ff; }
  .cq-meta {
    font-size:9px; color:#7b8794; letter-spacing:0.04em;
    font-variant-numeric:tabular-nums; margin-left:auto;
  }

  .cq-state {
    padding:1px 6px; border-radius:2px; font-size:9px; font-weight:700;
    letter-spacing:0.10em; text-transform:uppercase; border:1px solid; white-space:nowrap;
  }
  .cq-state.running   { color:#00e5ff; border-color:rgba(0,229,255,0.55); }
  .cq-state.pending   { color:#ffe600; border-color:rgba(255,230,0,0.55); }
  .cq-state.completed { color:#00e5ff; border-color:rgba(0,229,255,0.55); }
  .cq-state.failed    { color:#d48590; border-color:rgba(212,133,144,0.55); }
  .cq-state.cancelled { color:#7b8794; border-color:#34445a; }

  .cq-row-actions { display:flex; gap:5px; margin-left:auto; }
  .cq-row-actions button { padding:2px 8px; font-size:9px; letter-spacing:0.08em; min-width:0; }
  .cq-row-actions button.accent-red { border-color:rgba(255,105,125,0.70); color:#ffb0bc; }
  .cq-row-actions button.accent-red:hover:not(:disabled) {
    border-color:rgba(255,130,150,1.00); color:#ffd0d8; background:rgba(220,90,110,0.12);
  }

  .cq-modal {
    position:fixed; inset:0; background:rgba(0,0,0,0.65); z-index:999;
    display:flex; align-items:center; justify-content:center; padding:20px;
  }
  .cq-modal[hidden] { display:none; }
  .cq-modal-content {
    background:#0b1018; border:1px solid #223040; border-radius:4px;
    box-shadow:0 8px 32px rgba(0,0,0,0.8);
    max-width:720px; width:100%; max-height:80vh;
    display:flex; flex-direction:column; overflow:hidden;
  }
  .cq-modal-header {
    display:flex; align-items:center; padding:10px 14px;
    border-bottom:1px solid #1e2836; font-size:11px; font-weight:700;
    letter-spacing:0.08em; color:#dce6f2;
  }
  .cq-modal-header button {
    margin-left:auto; border:0; background:transparent;
    color:#dce6f2; font-size:16px; padding:0 6px; cursor:pointer; border-radius:2px;
  }
  .cq-modal-header button:hover { background:rgba(220,230,242,0.08); }
  .cq-diff-body {
    padding:12px 14px; overflow-y:auto; font-size:11px; line-height:1.5; color:#a8b5c4;
  }
  .cq-diff-body h4 {
    margin:12px 0 6px; font-size:10px; font-weight:700;
    letter-spacing:0.12em; text-transform:uppercase; color:#7b8794;
  }
  .cq-diff-body h4:first-child { margin-top:0; }
  .cq-diff-body h4.added   { color:#00e5ff; }
  .cq-diff-body h4.removed { color:#d48590; }
  .cq-diff-body h4.changed { color:#ffe600; }
  .cq-diff-entry {
    padding:4px 8px; margin:3px 0; border-left:2px solid #34445a;
    font-variant-numeric:tabular-nums; word-break:break-word;
  }
  .cq-diff-entry.added   { border-left-color:#00e5ff; }
  .cq-diff-entry.removed { border-left-color:#d48590; }
  .cq-diff-entry.changed { border-left-color:#ffe600; }
"""

CQ_BODY = r"""
<div id="cqComfyStatus" class="cq-comfy">Checking ComfyUI…</div>
<div class="cq-actions">
  <button id="cqRefreshBtn" title="Refresh queue and history">↻ Refresh</button>
  <button id="cqCancelRunningBtn" class="accent-red"
          title="Interrupt the currently running job">✕ Running</button>
  <button id="cqCancelQueuedBtn" class="accent-red"
          title="Cancel all pending jobs">✕ Queued</button>
  <button id="cqCancelAllBtn" class="accent-red"
          title="Interrupt running + cancel all pending">✕ All</button>
</div>

<div class="cq-section">
  <div class="cq-section-title">Running
    <span id="cqRunningCount" class="cq-count"></span>
  </div>
  <div id="cqRunningList" class="cq-list"></div>
</div>

<div class="cq-section">
  <div class="cq-section-title">Pending
    <span id="cqPendingCount" class="cq-count"></span>
  </div>
  <div id="cqPendingList" class="cq-list"></div>
</div>

<div class="cq-section">
  <div class="cq-section-title">History
    <span id="cqHistoryCount" class="cq-count"></span>
  </div>
  <div id="cqHistoryList" class="cq-list"></div>
</div>

<div id="cqDiffModal" class="cq-modal" hidden>
  <div class="cq-modal-content">
    <div class="cq-modal-header">
      <span id="cqDiffTitle">Diff</span>
      <button id="cqDiffClose" title="Close">×</button>
    </div>
    <div id="cqDiffBody" class="cq-diff-body"></div>
  </div>
</div>
"""