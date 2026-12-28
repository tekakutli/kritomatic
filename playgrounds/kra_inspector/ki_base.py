"""CSS and panel body for the kra_inspector playground."""

KI_CSS = r"""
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

  .ki-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
    gap: 12px;
    margin-top: 12px;
  }

  .ki-cell {
    background: #0b1018;
    border: 1px solid #223040;
    border-radius: 3px;
    padding: 8px;
    display: flex;
    flex-direction: column;
    gap: 6px;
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
    font-size: 10px;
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
    grid-column: 1 / -1;
    padding: 24px;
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
    font-size: 10px;
    color: #5a6774;
    margin-top: 8px;
    font-variant-numeric: tabular-nums;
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