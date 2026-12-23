"""CSS and panel body for the taggedloras playground."""

TL_CSS = r"""
  #ui {
    width: calc(100vw - 24px) !important;
    max-width: calc(100vw - 24px) !important;
    max-height: calc(100vh - 24px) !important;
  }
  #collapseBtn { display: none !important; }

  #ui .tl-primary-actions button {
    border-color: rgba(0,229,255,0.55);
    color: #00e5ff;
    padding: 6px 12px;
    font-size: 11px;
    letter-spacing: 0.14em;
  }
  #ui .tl-primary-actions button:hover:not(:disabled) {
    border-color: rgba(0,229,255,1.00);
    background: rgba(0,229,255,0.08);
    color: #b8ecff;
  }
  #ui .tl-primary-actions button:active:not(:disabled) {
    background: rgba(0,229,255,0.14);
  }

  .tl-file-actions {
    margin-top: 2px;
  }
  #ui .tl-file-actions button {
    font-size: 9px;
    letter-spacing: 0.08em;
    color: #6d7a8a;
    border-color: #1e2836;
    padding: 3px 6px;
  }
  #ui .tl-file-actions button:hover {
    color: #b8c4d2;
    border-color: #34445a;
    background: rgba(220,230,242,0.03);
  }

  /* ---- Sections ---- */

  #tlGrid {
    display: flex;
    flex-direction: column;
    gap: 16px;
    margin-top: 12px;
  }

  .group-section {
    border: 1px solid #223040;
    border-radius: 4px;
    padding: 8px 10px 10px;
    background: #0b1018;
  }
  .group-section.group-unwired {
    border-style: dashed;
    border-color: #34445a;
    background: transparent;
  }

  .group-header {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 8px;
    padding-bottom: 6px;
    border-bottom: 1px solid #1e2836;
    flex-wrap: wrap;
  }

  .group-name {
    background: transparent;
    border: 1px solid transparent;
    color: #00e5ff;
    font-family: inherit;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.06em;
    padding: 3px 6px;
    border-radius: 2px;
    cursor: pointer;
    outline: none;
    transition: border-color 0.1s ease, background 0.1s ease;
  }
  .group-name:hover {
    border-color: #34445a;
    background: rgba(0,229,255,0.04);
  }

  .group-name-edit {
    background: #0a0e14;
    border: 1px solid #00e5ff;
    color: #00e5ff;
    font-family: inherit;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.06em;
    padding: 3px 6px;
    border-radius: 2px;
    outline: none;
    min-width: 120px;
  }

  .group-name-static {
    color: #7b8794;
    font-family: inherit;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.06em;
    padding: 3px 6px;
    font-style: italic;
  }

  .group-count {
    color: #5a6774;
    font-size: 10px;
    letter-spacing: 0.04em;
    white-space: nowrap;
  }

  .group-hint {
    color: #5a6774;
    font-size: 10px;
    font-style: italic;
    letter-spacing: 0.04em;
  }

  .group-add-btn {
    margin-left: auto;
    padding: 3px 10px;
    font-size: 9px;
    letter-spacing: 0.08em;
  }
  #ui .group-add-btn:hover {
    border-color: rgba(0,229,255,0.80);
    background: rgba(0,229,255,0.06);
    color: #b8ecff;
  }

  .group-slots {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
    gap: 12px;
  }

  /* ---- Slot cells ---- */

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

  /* ---- Wire-to row (replaces the old tag input) ---- */

  .wire-row {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }

  .tag-cell .drag-grip {
    flex: 0 0 auto;
    width: 14px;
    text-align: center;
    color: #5a6774;
    cursor: grab;
    font-size: 12px;
    line-height: 1;
    user-select: none;
  }
  .tag-cell .drag-grip:hover { color: #b8c4d2; }
  .tag-cell .drag-grip:active { cursor: grabbing; }

  .wire-label {
    flex: 0 0 auto;
    color: #5a6774;
    font-size: 9px;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    font-weight: 700;
  }

  .wire-select {
    flex: 1 1 auto;
    min-width: 0;
    background: #0a0e14;
    border: 1px solid #223040;
    color: #00e5ff;
    font-family: inherit;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.04em;
    padding: 3px 6px;
    border-radius: 2px;
    cursor: pointer;
    outline: none;
    transition: border-color 0.1s ease;
  }
  .wire-select:hover:not(:focus) { border-color: #34445a; }
  .wire-select:focus { border-color: #00e5ff; }

  /* ---- Textarea + actions (unchanged from taggedtexts) ---- */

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

  /* ---- History popover ---- */

  .tl-hist-popover {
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
  .tl-hist-popover::-webkit-scrollbar { width: 4px; }
  .tl-hist-popover::-webkit-scrollbar-thumb {
    background: #1e2836; border-radius: 2px;
  }

  .tl-hist-entry {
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
  .tl-hist-entry:hover {
    border-color: #00e5ff;
    background: rgba(0,229,255,0.06);
    color: #b8ecff;
  }

  .tl-hist-preview {
    white-space: pre-wrap;
    word-break: break-word;
    line-height: 1.4;
    max-height: 80px;
    overflow: hidden;
  }

  .tl-warn {
    color: #ffe600;
    font-size: 10px;
    padding: 6px 10px;
    border: 1px solid rgba(255, 230, 0, 0.40);
    border-radius: 2px;
    background: rgba(255, 230, 0, 0.06);
    margin-bottom: 8px;
    line-height: 1.5;
  }
  .tl-warn[hidden] { display: none; }
"""


TL_BODY = r"""
<div id="tlWarn" class="tl-warn" hidden></div>
<div class="row" style="margin-bottom:4px;">
  <button id="tlRefreshBtn" style="flex:1;"
          title="Re-fetch the current slot list from the server.">
    ↻ Refresh state
  </button>
</div>
<div class="row tl-primary-actions" style="margin-bottom:4px;">
  <button id="tlSaveBtn" style="flex:1;"
          title="Save the current slot state (including all text) to the default JSON file on disk.">
    Save state
  </button>
  <button id="tlLoadBtn" style="flex:1;"
          title="Load the saved slot state from the default save file.">
    Load state
  </button>
</div>
<div class="row tl-file-actions" style="margin-bottom:4px;">
  <button id="tlSaveFileBtn" style="flex:1;"
          title="Download the current slot state as a JSON file to your machine.">
    Save to file…
  </button>
  <button id="tlLoadFileBtn" style="flex:1;"
          title="Pick a JSON state file from your filesystem to load.">
    Load from file…
  </button>
</div>
<div class="row" style="margin-bottom:8px;">
  <button id="tlAddGroupBtn" style="flex:1;"
          title="Create a new group (a new tag name) with one empty slot.">
    + Add group
  </button>
</div>
<div id="tlGrid"></div>
"""