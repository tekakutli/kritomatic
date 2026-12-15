"""CSS and panel body for the workflows playground."""

PG_CSS = r"""
  #ui {
    width: calc(100vw - 24px) !important;
    max-width: calc(100vw - 24px) !important;
    max-height: calc(100vh - 24px) !important;
  }
  #collapseBtn { display: none !important; }

  .wf-comfy {
    padding: 6px 10px;
    border-radius: 2px;
    font-size: 10px;
    margin-bottom: 8px;
    border: 1px solid transparent;
    letter-spacing: 0.04em;
  }
  .wf-comfy.ok {
    color: #00e5ff;
    border-color: rgba(0,229,255,0.40);
    background: rgba(0,229,255,0.05);
  }
  .wf-comfy.bad {
    color: #d48590;
    border-color: rgba(212,133,144,0.40);
    background: rgba(212,133,144,0.05);
  }

  /* Filter row — text input + live count side by side. */
  .wf-filter-row {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 8px;
  }
  .wf-filter-input {
    flex: 1 1 auto;
    min-width: 0;
    background: #0a0e14;
    border: 1px solid #223040;
    border-radius: 2px;
    color: #dce6f2;
    font-family: inherit;
    font-size: 11px;
    padding: 5px 8px;
    outline: none;
    letter-spacing: 0.02em;
    transition: border-color 0.1s ease;
  }
  .wf-filter-input::placeholder {
    color: #5a6774;
    font-style: italic;
  }
  .wf-filter-input:hover:not(:focus) {
    border-color: #34445a;
  }
  .wf-filter-input:focus {
    border-color: #00e5ff;
  }
  .wf-count {
    flex: 0 0 auto;
    color: #7b8794;
    font-size: 10px;
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
    letter-spacing: 0.04em;
    min-width: 56px;
    text-align: right;
  }

  .wf-list {
    display: flex;
    flex-direction: column;
    gap: 6px;
    margin-top: 10px;
  }

  .wf-row {
    display: flex;
    flex-direction: column;
    border: 1px solid #223040;
    border-radius: 3px;
    padding: 8px 10px;
    background: #0e1622;
    gap: 6px;
    transition: border-color 0.1s ease;
  }
  .wf-row:hover { border-color: #34445a; }

  .wf-name {
    color: #00e5ff;
    font-family: inherit;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.06em;
    word-break: break-all;
  }

  .wf-meta {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
  }

  .wf-badges {
    display: flex;
    gap: 5px;
    flex-wrap: wrap;
    min-width: 0;
  }

  .wf-badge {
    padding: 1px 6px;
    border-radius: 2px;
    font-size: 9px;
    font-weight: 700;
    letter-spacing: 0.10em;
    text-transform: uppercase;
    border: 1px solid;
    white-space: nowrap;
  }
  .wf-badge.ui {
    color: #00e5ff;
    border-color: rgba(0,229,255,0.55);
  }
  .wf-badge.api {
    color: #b8c4d2;
    border-color: #34445a;
  }
  .wf-badge.handle {
    color: #ffe600;
    border-color: rgba(255,230,0,0.55);
  }

  .wf-actions {
    display: flex;
    gap: 6px;
    flex-shrink: 0;
  }

  #ui .wf-actions button {
    padding: 4px 12px;
    font-size: 10px;
    letter-spacing: 0.10em;
    border-color: rgba(0,229,255,0.55);
    color: #00e5ff;
    min-width: 70px;
  }
  #ui .wf-actions button:hover:not(:disabled) {
    border-color: rgba(0,229,255,1.00);
    background: rgba(0,229,255,0.08);
    color: #b8ecff;
  }
  #ui .wf-actions button:disabled {
    opacity: 0.32;
    cursor: not-allowed;
    border-color: #1e2836;
    color: #6d7a8a;
  }

  .wf-empty {
    color: #5a6774;
    font-style: italic;
    font-size: 11px;
    padding: 12px;
    text-align: center;
    line-height: 1.6;
  }
"""


PG_BODY = r"""
<div id="wfComfyStatus" class="wf-comfy">Checking ComfyUI…</div>
<div class="row" style="margin-bottom:8px;">
  <button id="wfRefreshBtn" style="flex:1;"
          title="Re-scan the workflows directory.">
    ↻ Refresh list
  </button>
</div>
<div class="wf-filter-row">
  <input id="wfFilter" type="text" class="wf-filter-input"
         placeholder="Filter workflows… (try ui:, api:, handle:)"
         autocomplete="off" spellcheck="false">
  <span id="wfCount" class="wf-count"></span>
</div>
<div id="wfList" class="wf-list"></div>
"""