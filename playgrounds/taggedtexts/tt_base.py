"""CSS and panel body for the taggedtexts playground."""

TT_CSS = r"""
  #ui {
    width: calc(100vw - 24px) !important;
    max-width: calc(100vw - 24px) !important;
    max-height: calc(100vh - 24px) !important;
  }
  #collapseBtn { display: none !important; }

  #ui .tt-primary-actions button {
    border-color: rgba(0,229,255,0.55);
    color: #00e5ff;
    padding: 6px 12px;
    font-size: 11px;
    letter-spacing: 0.14em;
  }
  #ui .tt-primary-actions button:hover:not(:disabled) {
    border-color: rgba(0,229,255,1.00);
    background: rgba(0,229,255,0.08);
    color: #b8ecff;
  }
  #ui .tt-primary-actions button:active:not(:disabled) {
    background: rgba(0,229,255,0.14);
  }

  .tt-file-actions {
    margin-top: 2px;
  }
  #ui .tt-file-actions button {
    font-size: 9px;
    letter-spacing: 0.08em;
    color: #6d7a8a;
    border-color: #1e2836;
    padding: 3px 6px;
  }
  #ui .tt-file-actions button:hover {
    color: #b8c4d2;
    border-color: #34445a;
    background: rgba(220,230,242,0.03);
  }

  .tag-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
    gap: 12px;
    margin-top: 12px;
  }

  .tag-cell {
    display: flex;
    flex-direction: column;
    border: 1px solid #223040;
    border-radius: 3px;
    padding: 8px;
    background: #0e1622;
    gap: 6px;
    position: relative;
    min-width: 0;
    transition: border-color 0.1s ease, background 0.1s ease,
                box-shadow 0.1s ease, opacity 0.1s ease;
  }
  .tag-cell.drag-source { opacity: 0.45; }

  .tag-cell.drag-over {
    border-color: #00e5ff;
    background: rgba(0,229,255,0.06);
    box-shadow: 0 0 0 1px rgba(0,229,255,0.30);
  }
  .tag-cell.drag-over .text-area {
    border-color: rgba(0,229,255,0.55);
  }

  .tag-cell .tag-row {
    display: flex;
    gap: 4px;
    align-items: center;
  }

  .tag-cell .drag-grip {
    flex: 0 0 auto;
    width: 16px;
    text-align: center;
    color: #5a6774;
    cursor: grab;
    font-size: 12px;
    line-height: 1;
    user-select: none;
  }
  .tag-cell .drag-grip:hover { color: #b8c4d2; }
  .tag-cell .drag-grip:active { cursor: grabbing; }

  .tag-cell .tag-input {
    flex: 1 1 auto;
    min-width: 0;
    background: #0a0e14;
    border: 1px solid #223040;
    color: #00e5ff;
    font-family: inherit;
    font-size: 11px;
    font-weight: 700;
    padding: 4px 6px;
    border-radius: 2px;
    outline: none;
    letter-spacing: 0.04em;
  }
  .tag-cell .tag-input:focus { border-color: #00e5ff; }
  .tag-cell .tag-input:hover:not(:focus) { border-color: #34445a; }

  .tag-cell .text-area {
    width: 100%;
    height: 120px;
    box-sizing: border-box;
    background: #050810;
    border: 1px solid #1e2836;
    border-radius: 2px;
    color: #dce6f2;
    font-family: inherit;
    font-size: 11px;
    line-height: 1.5;
    padding: 6px;
    resize: none;
    outline: none;
    letter-spacing: 0.01em;
    transition: border-color 0.1s ease;
  }
  .tag-cell .text-area:focus { border-color: #00e5ff; }
  .tag-cell .text-area:hover:not(:focus) { border-color: #34445a; }
  .tag-cell .text-area::placeholder {
    color: #3d4756;
    font-style: italic;
  }

  .tag-cell .row-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    min-width: 0;
  }
  #ui .tag-cell .row-actions button {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    padding: 3px 6px;
    font-size: 9px;
    letter-spacing: 0.06em;
  }
  #ui .tag-cell .row-actions button[data-action="load"] {
    flex: 1 1 100%;
  }
  #ui .tag-cell .row-actions .hist-btn,
  #ui .tag-cell .row-actions button[data-action="clear"] {
    flex: 1 1 0;
  }
  #ui .tag-cell .row-actions .hist-btn:disabled {
    opacity: 0.28;
    cursor: not-allowed;
  }
  #ui .tag-cell .row-actions button.del {
    flex: 0 0 auto;
    min-width: 22px;
    padding: 3px 0;
    color: #d48590;
    border-color: #4a2830;
  }
  #ui .tag-cell .row-actions button.del:hover {
    background: rgba(212,133,144,0.10);
    border-color: #7a3e4a;
    color: #e8a0a8;
  }

  .tt-hist-popover {
    box-sizing: border-box;
    z-index: 100;
    background: #0b1018;
    border: 1px solid #223040;
    border-radius: 3px;
    box-shadow: 0 8px 24px rgba(0,0,0,0.65);
    padding: 6px;
    display: flex;
    flex-direction: column;
    gap: 6px;
    overflow-y: auto;
    /* Stop wheel/touch scroll from chaining to the page once the
       popover hits its top/bottom.  Without this, an over-scroll
       fires a `scroll` event on the page, which the popover's
       capture-phase listener sees and reacts to by closing. */
    overscroll-behavior: contain;
  }
  .tt-hist-popover::-webkit-scrollbar { width: 4px; }
  .tt-hist-popover::-webkit-scrollbar-thumb {
    background: #1e2836; border-radius: 2px;
  }

  .tt-hist-entry {
    display: block;
    width: 100%;
    box-sizing: border-box;
    padding: 6px 8px;
    border: 1px solid #223040;
    background: #0a0e14;
    color: #dce6f2;
    border-radius: 2px;
    cursor: pointer;
    font-family: inherit;
    font-size: 10px;
    text-align: left;
    transition: border-color 0.1s ease, background 0.1s ease;
    flex: 0 0 auto;
  }
  .tt-hist-entry:hover {
    border-color: #00e5ff;
    background: rgba(0,229,255,0.06);
    color: #b8ecff;
  }

  .tt-hist-preview {
    white-space: pre-wrap;
    word-break: break-word;
    line-height: 1.4;
    max-height: 80px;
    overflow: hidden;
  }

  .tag-add {
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 12px;
    background: transparent;
    border: 1px dashed #34445a;
    color: #5a6774;
    border-radius: 3px;
    cursor: pointer;
    font-family: inherit;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.10em;
    text-transform: uppercase;
    transition: color 0.1s ease, border-color 0.1s ease;
    min-height: 100px;
  }
  .tag-add:hover {
    color: #00e5ff;
    border-color: #00e5ff;
  }

  .tt-warn {
    color: #ffe600;
    font-size: 10px;
    padding: 6px 10px;
    border: 1px solid rgba(255, 230, 0, 0.40);
    border-radius: 2px;
    background: rgba(255, 230, 0, 0.06);
    margin-bottom: 8px;
    line-height: 1.5;
  }
  .tt-warn[hidden] { display: none; }
"""


TT_BODY = r"""
<div id="ttWarn" class="tt-warn" hidden></div>
<div class="row" style="margin-bottom:4px;">
  <button id="ttRefreshBtn" style="flex:1;"
          title="Re-fetch the current slot list from the server.">
    ↻ Refresh state
  </button>
  <button id="ttNewStateBtn" class="accent-red" style="flex:1;"
          title="Clear all slots.  The save file on disk is not touched — use Save state to overwrite it, or Load state to recover.">
    New state
  </button>
</div>
<div class="row tt-primary-actions" style="margin-bottom:4px;">
  <button id="ttSaveBtn" style="flex:1;"
          title="Save the current slot state (including all text) to the default JSON file on disk.">
    Save state
  </button>
  <button id="ttLoadBtn" style="flex:1;"
          title="Load the saved slot state from the default save file.">
    Load state
  </button>
</div>
<div class="row tt-file-actions" style="margin-bottom:8px;">
  <button id="ttSaveFileBtn" style="flex:1;"
          title="Download the current slot state (including all text) as a JSON file to your machine.  Does not touch the default save file.">
    Save to file…
  </button>
  <button id="ttLoadFileBtn" style="flex:1;"
          title="Pick a JSON state file from your filesystem to load (replaces current slots).  Does not read the default save file.">
    Load from file…
  </button>
</div>
<div id="ttGrid" class="tag-grid"></div>
"""