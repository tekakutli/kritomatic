"""
glyphforge_base.py — Glyphforge's project CSS and panel content.

STATE BUTTONS
=============
Six buttons under a `State` section, matching text_gen's pattern:

  Refresh           re-fetch server state, re-apply
  New               reset working state to empty (disk not touched)
  Save              write server state to data/glyphforge/state.json
  Load              read state from data/glyphforge/state.json
  Save to file      download state as JSON file (client-side)
  Load from file    upload a JSON state file (client-side)
"""

GLYPHFORGE_CSS = r"""
  #ui .field input[type=text],
  #ui .field input[type=number] {
    flex: 1 1 auto;
    min-width: 0;
    background: transparent;
    border: 0;
    border-bottom: 1px solid #223040;
    color: #00e5ff;
    font-family: inherit;
    font-size: 12px;
    font-weight: 700;
    font-variant-numeric: tabular-nums;
    padding: 2px 4px;
    margin: 0;
    outline: none;
  }
  #ui .field input[type=text]:focus,
  #ui .field input[type=number]:focus {
    border-bottom-color: #00e5ff;
  }
  #ui .field input[type=text]:disabled,
  #ui .field input[type=number]:disabled {
    color: #3d4756;
    border-bottom-color: #1e2836;
    cursor: not-allowed;
  }

  #ui textarea {
    width: 100%; box-sizing: border-box;
    background: #0d1219; color: #00e5ff;
    border: 1px solid #223040; border-radius: 2px;
    font-family: inherit; font-size: 12px;
    padding: 4px 6px; margin: 2px 0 6px; outline: none;
    resize: vertical; min-height: 44px;
  }
  #ui textarea:focus { border-color: #00e5ff; }
  #ui textarea:disabled { color: #3d4756; }

  #ui select#docPicker {
    flex: 1 1 auto;
    min-width: 0;
    font-size: 11px;
    color: #00e5ff;
  }

  #ui hr {
    border: 0;
    border-top: 1px solid #223040;
    margin: 8px 0;
    padding: 0;
    height: 0;
    background: transparent;
  }

  .itemList {
    display:flex; flex-direction:column; gap:3px;
    margin:6px 0 0; max-height:180px; overflow-y:auto;
  }
  .itemList::-webkit-scrollbar { width:6px; }
  .itemList::-webkit-scrollbar-thumb {
    background:#1e2836; border-radius:3px;
  }
  .itemList .empty {
    font-size:10px; color:#3d4756;
    font-style:italic; padding:3px 4px;
  }
  .itemRow {
    display:flex; align-items:center; gap:7px;
    padding:3px 6px; border:1px solid #223040;
    border-radius:2px; cursor:pointer;
    font-size:10px; color:#a8b5c4;
    letter-spacing:0.02em;
  }
  .itemRow:hover {
    border-color:#34445a; color:#dce6f2;
    background:rgba(220,230,242,0.03);
  }
  .itemRow.selected {
    border-color:rgba(0,229,255,0.72);
    color:#b8ecff; background:rgba(0,229,255,0.06);
  }
  .itemSwatch {
    width:9px; height:9px; border-radius:1px; flex:0 0 auto;
  }
  .itemText {
    flex:1 1 auto; overflow:hidden;
    text-overflow:ellipsis; white-space:nowrap;
  }
  .itemMeta {
    flex:0 0 auto; font-size:9px; color:#5a6774;
  }

  .item-fmt-sel {
    flex: 0 0 auto;
    background: #0a0e14; color: #00e5ff;
    border: 1px solid #223040; border-radius: 2px;
    font-family: inherit; font-size: 9px;
    padding: 2px 4px; outline: none;
    max-width: 90px;
  }
  .item-fmt-sel:hover { border-color: #34445a; }
  .item-fmt-sel:focus { border-color: #00e5ff; }

  .item-char-badge {
    flex: 0 0 auto;
    padding: 1px 5px;
    border: 1px solid rgba(180, 155, 255, 0.55);
    border-radius: 2px;
    background: rgba(180, 155, 255, 0.10);
    color: #b4a4ff;
    font-size: 8px;
    font-family: 'JetBrains Mono', monospace;
    font-weight: 700;
    letter-spacing: 0.04em;
  }

  #ui button#refreshBtn {
    border-color: rgba(0,229,255,0.72); color:#b8ecff;
  }
  #ui button#refreshBtn:hover {
    border-color:rgba(140,225,255,1.0);
    background:rgba(0,229,255,0.10); color:#d8f4ff;
  }
  #ui button#pushBtn {
    border-color: rgba(140, 225, 160, 0.72);
    color: #b8f0c8;
  }
  #ui button#pushBtn:hover:not(:disabled) {
    border-color: rgba(160, 240, 180, 1.00);
    background: rgba(140, 225, 160, 0.10);
    color: #d8ffe0;
  }
  #ui button.accent-red {
    border-color: rgba(255,105,125,0.80);
    color: #ffb0bc;
    text-shadow: 0 0 4px rgba(255,80,100,0.45);
  }
  #ui button.accent-red:hover {
    border-color: rgba(255,130,150,1.00);
    color: #ffd0d8;
    background: rgba(220,90,110,0.12);
  }
  #ui button#kritaCheckBtn {
    border-color: rgba(140, 225, 160, 0.72);
    color: #b8ecff;
    font-size: 9px;
    padding: 2px 8px;
    width: auto;
  }
  #ui button#kritaCheckBtn:hover:not(:disabled) {
    border-color: rgba(160, 240, 180, 1.00);
    background: rgba(140, 225, 160, 0.10);
    color: #d8ffe0;
  }
  #ui button#rebindDocBtn {
    border-color: rgba(255, 200, 90, 0.72);
    color: #ffd89b;
    font-size: 9px;
    padding: 2px 8px;
    width: auto;
  }
  #ui button#rebindDocBtn:hover:not(:disabled) {
    border-color: rgba(255, 200, 90, 1.00);
    background: rgba(255, 200, 90, 0.10);
    color: #ffe6b8;
  }
  #kritaStatus {
    font-size: 10px;
    color: #5a6774;
    margin-left: 8px;
  }
  #kritaStatus.ok   { color: #00e5ff; }
  #kritaStatus.bad  { color: #d48590; }
  #kritaStatus.warn { color: #ffe600; }

  .cursorRow {
    display:flex; align-items:center; gap:8px;
    margin-top:10px; padding-top:6px;
    border-top:1px solid #1e2836;
    font-size:10px;
  }
  .cursorRow .label {
    flex:0 0 auto;
    font-size:9px; color:#5a6774;
    letter-spacing:0.14em; text-transform:uppercase;
    font-weight:700;
  }
  .cursorRow .doc {
    flex:1 1 auto;
    text-align:left; color:#7b8794;
    overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
  }
  .cursorRow .pos {
    flex:0 0 90px;
    text-align:right; color:#00e5ff;
    font-variant-numeric: tabular-nums;
  }

  .fmt-list {
    display:flex; flex-direction:column; gap:3px;
    margin:6px 0 8px;
  }
  .fmt-list .empty {
    font-size:10px; color:#3d4756;
    font-style:italic; padding:3px 4px;
  }
  .fmt-row {
    display:flex; align-items:center; gap:6px;
    padding:3px 6px; border:1px solid #223040;
    border-radius:2px; cursor:pointer;
    font-size:10px; color:#a8b5c4;
    user-select:none;
  }
  .fmt-row:hover { border-color:#34445a; color:#dce6f2; }
  .fmt-row.selected {
    border-color:rgba(0,229,255,0.72);
    color:#b8ecff; background:rgba(0,229,255,0.06);
  }
  .fmt-row .fmt-badge {
    flex:0 0 auto; font-size:8px; color:#5a6774;
    font-family:'JetBrains Mono', monospace;
    letter-spacing:0.04em;
  }
  .fmt-row .fmt-name {
    flex:1 1 auto; overflow:hidden;
    text-overflow:ellipsis; white-space:nowrap;
  }

  .fmt-editor {
    border-top:1px solid #1e2836;
    margin-top:8px; padding-top:8px;
  }
  .fmt-grid-single {
    display:flex; flex-direction:column; gap:6px;
  }
  .fmt-field {
    display:flex; align-items:center; gap:4px;
    min-width:0; font-size:10px;
  }
  .fmt-field label {
    flex:0 0 auto;
    min-width:52px;
    display:flex; align-items:center;
    color:#5a6774;
    font-size:9px; text-transform:uppercase;
    letter-spacing:0.06em; font-weight:700;
  }
  .fmt-field label::before {
    content:"";
    display:inline-block;
    width:5px; height:5px;
    border-radius:50%;
    background:#223040;
    margin-right:5px;
    flex:0 0 auto;
  }
  .fmt-field.is-set label { color:#00e5ff; }
  .fmt-field.is-set label::before {
    background:#00e5ff;
    box-shadow:0 0 6px rgba(0,229,255,0.75);
  }

  .fmt-field input[type=text],
  .fmt-field input[type=number] {
    flex:1 1 auto; min-width:0;
    background:transparent; border:0;
    border-bottom:1px solid #223040;
    color:#00e5ff; font-family:inherit;
    font-size:11px; font-weight:700;
    padding:2px 4px; outline:none;
  }
  .fmt-field input[type=text]:focus,
  .fmt-field input[type=number]:focus {
    border-bottom-color:#00e5ff;
  }
  .fmt-field input[type=text]::placeholder {
    color:#3d4756; font-weight:400; font-style:italic;
  }
  .fmt-field select {
    flex:1 1 auto; min-width:0;
    background:transparent; border:0;
    border-bottom:1px solid #223040;
    color:#00e5ff; font-family:inherit;
    font-size:11px; font-weight:700;
    padding:2px 4px; outline:none;
  }
  .fmt-field select:focus { border-bottom-color:#00e5ff; }
  .fmt-field input.scrubInput {
    cursor:ew-resize;
  }

  .fmt-field input[type=color] {
    flex:0 0 24px;
    width:24px; height:18px;
    padding:0; margin:0;
    border:1px solid #223040;
    border-radius:2px;
    background:transparent;
    cursor:pointer;
  }
  .fmt-field input[type=color]:hover { border-color:#00e5ff; }
  .fmt-field input[type=color]::-webkit-color-swatch-wrapper { padding:0; }
  .fmt-field input[type=color]::-webkit-color-swatch {
    border:0; border-radius:1px;
  }
  .fmt-field input[type=color]::-moz-color-swatch {
    border:0; border-radius:1px;
  }

  .fmt-browse {
    flex:0 0 auto;
    padding:2px 6px;
    font-size:9px;
    width:auto;
    min-width:0;
  }

  .fmt-clear {
    flex:0 0 auto;
    width:16px; height:16px;
    padding:0; margin:0;
    background:transparent;
    border:1px solid #223040;
    border-radius:2px;
    color:#5a6774;
    font-size:10px; line-height:1;
    cursor:pointer;
    display:none;
    align-items:center;
    justify-content:center;
  }
  .fmt-field.is-set .fmt-clear { display:flex; }
  .fmt-clear:hover {
    border-color:#ff697d;
    color:#ffb0bc;
  }

  .fmt-hint {
    margin-top:6px;
    padding:4px 6px;
    font-size:9px;
    color:#5a6774;
    font-style:italic;
    text-align:center;
    border:1px dashed #223040;
    border-radius:2px;
  }

  /* Format bundle type indicators */
  .fmt-row { position: relative; }
  .fmt-row-para::before,
  .fmt-row-char::before {
    content: "";
    position: absolute;
    left: 0; top: 0; bottom: 0;
    width: 3px;
    border-radius: 2px 0 0 2px;
    pointer-events: none;
  }
  .fmt-row-para::before { background: #00e5ff; }
  .fmt-row-char::before { background: #b4a4ff; }

  .fmt-row .fmt-badge-paragraph { color: #00e5ff; }
  .fmt-row .fmt-badge-character { color: #b4a4ff; }
"""


GLYPHFORGE_PANEL_BODY = r"""
    <div class="field">
      <label>Document</label>
      <select id="docPicker">
        <option value="">(loading…)</option>
      </select>
    </div>

    <details class="section" open>
      <summary>Format bundles</summary>
      <div class="section-body" id="formatBundles"></div>
    </details>

    <div class="row">
      <button id="refreshBtn" title="Ask the daemon for every text shape (R)">
        Refresh from Krita
      </button>
    </div>

    <div class="row" style="margin-top:4px;">
      <button id="pushBtn"
              title="Push every playground edit to Krita: pending text edits plus any card position changes. Font, size, color, alignment and rotation are already auto-flushed; this button forces the flush and pushes position deltas.">
        ⟶ Push to Krita
      </button>
    </div>

    <div class="row" style="margin-top:4px;">
      <button id="kritaCheckBtn">Check Krita</button>
      <button id="rebindDocBtn"
              title="Re-pin Glyphforge to whatever document is currently active in Krita.  Use this if another playground or command stole activeDocument() while Glyphforge was open.">
        ⟲ Rebind doc
      </button>
      <span id="kritaStatus">not checked</span>
    </div>

    <div class="row">
      <button id="gridBtn" title="Rearrange cards into a grid (G)">Arrange grid</button>
      <button id="fitBtn"  title="Fit every card in view (F)">Fit</button>
    </div>

    <div class="row">
      <button id="resetBtn" title="Reset zoom and pan">Reset view</button>
      <button id="groupBtn" title="Recolour and regroup cards by their formatting signature">
        Group by format
      </button>
    </div>

    <hr>

    <div class="field">
      <label>Card width</label>
      <input type="range" id="cardWSlider"
             min="120" max="720" step="10" value="320">
      <span class="val" id="cardWVal">320</span>
    </div>

    <div class="field">
      <label>Word boxes</label>
      <input type="checkbox" id="wordBoxToggle" checked>
    </div>

    <hr>

    <div class="field">
      <label>Selected</label>
      <span id="selLabel" style="font-size:10px; color:#7b8794;">—</span>
    </div>

    <textarea id="editText" disabled placeholder="select a card"
              spellcheck="false"></textarea>

    <div class="field">
      <label>Font</label>
      <input type="text" id="editFont" disabled autocomplete="off"
             spellcheck="false">
      <label style="flex:0 0 42px;">Size</label>
      <input type="text" id="editSize" disabled autocomplete="off"
             spellcheck="false">
    </div>

    <div class="field">
      <label>Color</label>
      <input type="text" id="editColor" disabled autocomplete="off"
             spellcheck="false">
      <label style="flex:0 0 42px;">Align</label>
      <select id="editAlign" disabled>
        <option value="left">left</option>
        <option value="center">center</option>
        <option value="right">right</option>
      </select>
    </div>

    <div class="field">
      <label>Rot°</label>
      <input type="text" id="editRot" disabled autocomplete="off"
             spellcheck="false">
      <span style="font-size:9px; color:#3d4756;">+CW</span>
    </div>

    <hr>

    <div class="field" style="margin-bottom:2px;">
      <label>Items</label>
      <span id="itemCount" style="font-size:10px; color:#5a6774;">0</span>
      <button id="clearBtn"
              style="flex:0 0 auto;"
              title="Empty the board (does not touch Krita).">Clear</button>
    </div>
    <div id="itemList" class="itemList"></div>

    <div class="cursorRow">
      <span class="label">Cursor</span>
      <span id="cursorDoc" class="doc">—</span>
      <span id="cursorPos" class="pos">—</span>
    </div>

    <hr>

    <details class="section" open>
      <summary>State</summary>
      <div class="section-body">
        <div class="row">
          <button id="gfRefreshStateBtn" style="flex:1;">Refresh</button>
          <button id="gfNewStateBtn" class="accent-red" style="flex:1;">New</button>
        </div>
        <div class="row">
          <button id="gfSaveStateBtn" style="flex:1;">Save</button>
          <button id="gfLoadStateBtn" style="flex:1;">Load</button>
        </div>
        <div class="row">
          <button id="gfSaveFileBtn" style="flex:1;">Save to file</button>
          <button id="gfLoadFileBtn" style="flex:1;">Load from file</button>
        </div>
      </div>
    </details>

    <hr>

    <div class="row">
      <button id="exportJsonBtn"
              title="Download a JSON dump of every canvas object, with document, board, and screen coordinates">
        Export canvas JSON
      </button>
    </div>
"""