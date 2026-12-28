"""CSS and panel body for the kra_inspector playground."""

KI_CSS = r"""
  /* ============================================================
     CONTROLS (unchanged)
     ============================================================ */

  #ui .field input[type=text] {
    flex: 1 1 auto;
    min-width: 0;
    background: transparent;
    border: 0;
    border-bottom: 1px solid #223040;
    color: #00e5ff;
    font-family: inherit;
    font-size: 12px;
    font-weight: 700;
    padding: 2px 4px;
    margin: 0;
    outline: none;
  }
  #ui .field input[type=text]:focus { border-bottom-color: #00e5ff; }

  #ui button.accent-red {
    border-color: rgba(255, 105, 125, 0.8);
    color: #ffb0bc;
    text-shadow: 0 0 4px rgba(255, 80, 100, 0.45);
  }
  #ui button.accent-red:hover {
    border-color: rgba(255, 130, 150, 1.0);
    color: #ffd0d8;
    background: rgba(220, 90, 110, 0.12);
  }

  /* ============================================================
     CELLS + GRID (single column now)
     ============================================================ */

  .ki-grid {
    display: grid;
    grid-template-columns: 1fr;
    gap: 8px;
    margin-top: 8px;
  }

  .ki-cell {
    background: #0b1018;
    border: 1px solid #223040;
    border-radius: 3px;
    padding: 6px;
    display: flex;
    flex-direction: column;
    gap: 4px;
    transition: border-color 0.1s ease;
  }
  .ki-cell:hover { border-color: #34445a; }
  .ki-cell.error {
    border-color: rgba(255, 100, 120, 0.55);
    background: rgba(40, 20, 25, 0.35);
  }

  .ki-cell .ki-header {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 9px;
    font-weight: 700;
    color: #b8ecff;
    letter-spacing: 0.04em;
  }
  .ki-cell .ki-name {
    flex: 1 1 auto;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .ki-cell .ki-meta {
    flex: 0 0 auto;
    color: #5a6774;
    font-size: 9px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
  }

  .ki-cell .ki-canvas-wrap {
    width: 100%;
    background: #050810;
    border: 1px solid #1e2836;
    border-radius: 2px;
    overflow: hidden;
  }
  .ki-cell canvas {
    display: block;
    width: 100%;
    height: auto;
  }

  .ki-empty {
    padding: 16px;
    text-align: center;
    color: #5a6774;
    font-size: 11px;
    font-style: italic;
  }
  .ki-empty .ki-empty-hint {
    display: block;
    margin-top: 4px;
    color: #3d4756;
    font-size: 10px;
  }

  #kiSummary {
    font-size: 9px;
    color: #5a6774;
    margin-top: 6px;
    font-variant-numeric: tabular-nums;
  }

  /* ============================================================
     FIXED LEFT SIDEBAR LAYOUT
     ============================================================

     Overrides the pgkit shell's togglable panel: the panel body
     (#ui) is pinned to the left edge at a fixed width, always
     visible, and scrolls vertically inside itself.  The rest of
     the page (the "empty space") is pushed right by matching
     padding on <body>.

     If the shell wraps #ui in a togglable parent and the toggle
     still works, the parent's transform must also be neutralised —
     see the note in the response body. */

  html, body {
    margin: 0 !important;
    padding: 0 !important;
    height: 100%;
  }

  body {
    padding-left: 340px !important;
    box-sizing: border-box !important;
  }

  /* Force #ui — and any toggled variants of it — to be a fixed
     left sidebar, always visible. */
  #ui,
  #ui[hidden],
  #ui.collapsed,
  #ui.closed,
  #ui.hidden,
  #ui.inactive {
    position: fixed !important;
    top: 0 !important;
    left: 0 !important;
    bottom: 0 !important;
    width: 340px !important;
    max-width: 340px !important;
    height: 100vh !important;
    transform: translateX(0) !important;
    translate: 0 0 !important;
    transition: none !important;
    visibility: visible !important;
    opacity: 1 !important;
    display: flex !important;
    flex-direction: column !important;
    z-index: 2147483000 !important;
    background: #0a0e14 !important;
    border-right: 1px solid #223040 !important;
    overflow-y: auto !important;
    overflow-x: hidden !important;
    padding: 12px !important;
    box-sizing: border-box !important;
    pointer-events: auto !important;
  }

  /* Hide any toggle affordance the shell may render — the sidebar
     is no longer togglable.  Best-effort: covers common patterns. */
  [data-toggle="panel"],
  [data-toggle="ui"],
  .panel-toggle,
  .sidebar-toggle {
    display: none !important;
  }
"""

KI_BODY = r"""
    <div class="field">
      <label>Directory</label>
      <input type="text" id="kiDir" placeholder="/path/to/kra/files"
             spellcheck="false" autocomplete="off">
    </div>
    <div class="row">
      <button id="kiScanBtn" class="accent-red">Scan directory</button>
    </div>
    <div class="row" style="margin-top:4px;">
      <button id="kiSaveBtn">Save</button>
      <button id="kiLoadBtn">Load</button>
      <button id="kiNewBtn">New</button>
    </div>
    <div id="kiSummary"></div>
    <div id="kiGrid" class="ki-grid"></div>
"""