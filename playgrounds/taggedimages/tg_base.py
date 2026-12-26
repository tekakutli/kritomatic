"""CSS and panel body for the taggedimages playground."""

TG_CSS = r"""
  #ui {
    width: calc(100vw - 24px) !important;
    max-width: calc(100vw - 24px) !important;
    max-height: calc(100vh - 24px) !important;
  }
  #collapseBtn { display: none !important; }

  /* Primary state row: Save state / Load state.  The `#ui` prefix is
     REQUIRED — pgkit/styles.py's base rule is `#ui button` (an ID
     selector, specificity 1,0,1).  A bare `.tg-primary-actions
     button` (class selector, specificity 0,1,1) LOSES to it, and the
     buttons keep the neutral default styling.  Adding `#ui` brings
     our selector to 1,1,1 which matches the base rule's specificity
     and then exceeds it via the extra class. */
  #ui .tg-primary-actions button {
    border-color: rgba(0,229,255,0.55);
    color: #00e5ff;
    padding: 6px 12px;
    font-size: 11px;
    letter-spacing: 0.14em;
  }
  #ui .tg-primary-actions button:hover:not(:disabled) {
    border-color: rgba(0,229,255,1.00);
    background: rgba(0,229,255,0.08);
    color: #b8ecff;
  }
  #ui .tg-primary-actions button:active:not(:disabled) {
    background: rgba(0,229,255,0.14);
  }

  /* Secondary state row: Save to file… / Load from file….  Same
     specificity fix applies here. */
  .tg-file-actions {
    margin-top: 2px;
  }
  #ui .tg-file-actions button {
    font-size: 9px;
    letter-spacing: 0.08em;
    color: #6d7a8a;
    border-color: #1e2836;
    padding: 3px 6px;
  }
  #ui .tg-file-actions button:hover {
    color: #b8c4d2;
    border-color: #34445a;
    background: rgba(220,230,242,0.03);
  }

  .tag-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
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
  .tag-cell.missing {
    border-color: rgba(255, 100, 120, 0.55);
    box-shadow: 0 0 0 1px rgba(255, 100, 120, 0.20);
  }
  .tag-cell.drag-source { opacity: 0.45; }

  .tag-cell.drag-over {
    border-color: #00e5ff;
    background: rgba(0,229,255,0.06);
    box-shadow: 0 0 0 1px rgba(0,229,255,0.30);
  }
  .tag-cell.drag-over .thumb-wrap {
    border-color: rgba(0,229,255,0.55);
  }
  .tag-cell.drag-over .thumb-wrap .placeholder {
    color: #00e5ff;
  }

  .tag-cell .thumb-wrap {
    position: relative;
    width: 100%;
    aspect-ratio: 1;
    background: #050810;
    border: 1px solid #1e2836;
    border-radius: 2px;
    display: flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
    transition: border-color 0.1s ease;
  }
  .tag-cell .thumb-wrap img {
    max-width: 100%;
    max-height: 100%;
    display: block;
    object-fit: contain;
    cursor: grab;
  }
  .tag-cell .thumb-wrap img:active { cursor: grabbing; }
  .tag-cell .thumb-wrap .placeholder {
    color: #3d4756;
    font-size: 10px;
    font-style: italic;
    text-align: center;
    padding: 8px;
    line-height: 1.5;
    transition: color 0.1s ease;
  }

  .tag-cell .tag-input {
    background: #0a0e14;
    border: 1px solid #223040;
    color: #00e5ff;
    font-family: inherit;
    font-size: 11px;
    font-weight: 700;
    padding: 4px 6px;
    border-radius: 2px;
    width: 100%;
    box-sizing: border-box;
    outline: none;
    letter-spacing: 0.04em;
  }
  .tag-cell .tag-input:focus { border-color: #00e5ff; }
  .tag-cell .tag-input:hover:not(:focus) { border-color: #34445a; }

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

  .hist-popover {
    box-sizing: border-box;
    z-index: 100;
    background: #0b1018;
    border: 1px solid #223040;
    border-radius: 3px;
    box-shadow: 0 8px 24px rgba(0,0,0,0.65);
    padding: 6px;
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    overflow-y: auto;
    /* Stop wheel/touch scroll from chaining to the page once the
       popover hits its top/bottom.  Without this, an over-scroll
       fires a `scroll` event on the page, which the popover's
       capture-phase listener sees and reacts to by closing. */
    overscroll-behavior: contain;
  }
  .hist-popover::-webkit-scrollbar { width: 4px; }
  .hist-popover::-webkit-scrollbar-thumb {
    background: #1e2836; border-radius: 2px;
  }

  .hist-thumb {
    width: 56px;
    height: 56px;
    padding: 0;
    border: 1px solid #223040;
    background: #050810;
    border-radius: 2px;
    cursor: pointer;
    overflow: hidden;
    display: flex;
    align-items: center;
    justify-content: center;
    transition: border-color 0.1s ease;
    flex: 0 0 auto;
  }
  .hist-thumb:hover { border-color: #00e5ff; }
  .hist-thumb img {
    max-width: 100%;
    max-height: 100%;
    display: block;
    object-fit: contain;
  }
  .hist-thumb .placeholder {
    color: #5a6774;
    font-size: 9px;
    font-style: italic;
  }
  .hist-thumb.missing {
    opacity: 0.4;
    cursor: not-allowed;
  }
  .hist-thumb.missing:hover { border-color: #4a2830; }

  #ui .tag-add,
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
  #ui .tag-add:hover,
  .tag-add:hover {
    color: #00e5ff;
    border-color: #00e5ff;
  }

  .tg-warn {
    color: #ffe600;
    font-size: 10px;
    padding: 6px 10px;
    border: 1px solid rgba(255, 230, 0, 0.40);
    border-radius: 2px;
    background: rgba(255, 230, 0, 0.06);
    margin-bottom: 8px;
    line-height: 1.5;
  }
  .tg-warn[hidden] { display: none; }
"""


TG_BODY = r"""
<div id="tgWarn" class="tg-warn" hidden></div>
<div class="row" style="margin-bottom:4px;">
  <button id="tgRefreshBtn" style="flex:1;"
          title="Re-fetch the current slot list from the server.">
    ↻ Refresh state
  </button>
  <button id="tgNewStateBtn" class="accent-red" style="flex:1;"
          title="Clear all slots.  The save file on disk is not touched — use Save state to overwrite it, or Load state to recover.">
    New state
  </button>
</div>
<div class="row tg-primary-actions" style="margin-bottom:4px;">
  <button id="tgSaveBtn" style="flex:1;"
          title="Save the current slot state (including images) to the default JSON file on disk.">
    Save state
  </button>
  <button id="tgLoadBtn" style="flex:1;"
          title="Load the saved slot state from the default save file.">
    Load state
  </button>
</div>
<div class="row tg-file-actions" style="margin-bottom:8px;">
  <button id="tgSaveFileBtn" style="flex:1;"
          title="Download the current slot state (including images) as a JSON file to your machine.  Does not touch the default save file.">
    Save to file…
  </button>
  <button id="tgLoadFileBtn" style="flex:1;"
          title="Pick a JSON state file from your filesystem to load (replaces current slots).  Does not read the default save file.">
    Load from file…
  </button>
</div>
<div id="tgGrid" class="tag-grid"></div>
"""