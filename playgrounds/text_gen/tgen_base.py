"""
tgen_base.py — CSS and panel body for the text_gen playground.

Panel sections, in order:

    Font       search box, recent-fonts dropdown, font dropdown, meta
    Text       textarea (multiline via newlines)
    Typography fontSize, lineSpacing, letterSpacing, textAlign
    Colors     textColor, bgColor (with transparent support)
    Opacity    bgOpacity, overallOpacity (both 0–100%)
    Effects    strokeColor + strokeWidth, shadow toggle + offset + color
    Layout     padding
    Export     exportScale, Fit, Export PNG, Copy
    State      6 buttons (Refresh, New, Save, Load, Save-file, Load-file)
"""

TGEN_CSS = r"""
  .font-meta {
    margin-top: 6px;
    padding: 6px 8px;
    background: #0e1622;
    border: 1px solid #223040;
    border-radius: 2px;
    color: #7b8794;
    font-size: 10px;
    font-family: inherit;
    line-height: 1.5;
    white-space: pre-wrap;
    word-break: break-word;
  }
  .font-meta .hl { color: #00e5ff; font-weight: 700; }
  .font-meta .warn { color: #ffe600; }

  #ui textarea {
    width: 100%;
    box-sizing: border-box;
    background: #0e1622;
    border: 1px solid #223040;
    border-radius: 2px;
    color: #b8ecff;
    font-family: inherit;
    font-size: 11px;
    padding: 6px 8px;
    resize: vertical;
    min-height: 60px;
    outline: none;
    line-height: 1.4;
  }
  #ui textarea:focus { border-color: #00e5ff; }
  #ui textarea::placeholder { color: #3d4756; font-style: italic; }

  #ui .field input[type=checkbox] {
    flex: 0 0 auto;
    width: 14px; height: 14px;
    margin: 0 0 0 4px;
    accent-color: #00e5ff;
    cursor: pointer;
  }

  #ui .field input[type=color] {
    flex: 0 0 28px;
    width: 28px; height: 22px;
    padding: 0; margin: 0 0 0 4px;
    border: 1px solid #223040;
    border-radius: 2px;
    background: transparent;
    cursor: pointer;
  }
  #ui .field input[type=color]:hover { border-color: #00e5ff; }
  #ui .field input[type=color]::-webkit-color-swatch-wrapper { padding: 0; }
  #ui .field input[type=color]::-webkit-color-swatch {
    border: 0; border-radius: 1px;
  }
  #ui .field input[type=color]::-moz-color-swatch {
    border: 0; border-radius: 1px;
  }

  #ui .field input[type=number],
  #ui .field input[type=text] {
    flex: 1 1 auto; min-width: 0;
    background: transparent; border: 0;
    border-bottom: 1px solid #223040;
    color: #00e5ff;
    font-family: inherit; font-size: 12px; font-weight: 700;
    font-variant-numeric: tabular-nums;
    padding: 2px 4px; margin: 0; outline: none;
  }
  #ui .field input[type=number]:focus,
  #ui .field input[type=text]:focus { border-bottom-color: #00e5ff; }
  #ui .field input[type=text]::placeholder {
    color: #3d4756; font-weight: 400; font-style: italic;
  }

  .field.indent {
    padding-left: 16px;
    position: relative;
  }
  .field.indent::before {
    content: "";
    position: absolute;
    left: 5px; top: 4px; bottom: 4px;
    width: 1px;
    background: #223040;
  }
  .field.indent label {
    color: #6d7a8a;
    font-size: 10px;
  }

  #ui button.accent-red {
    border-color: rgba(255, 105, 125, 0.8);
    color: #ffb0bc;
    text-shadow: 0 0 4px rgba(255, 80, 100, 0.45);
  }
  #ui button.accent-red:hover {
    border-color: rgba(255, 130, 150, 1);
    color: #ffd0d8;
    background: rgba(220, 90, 110, 0.12);
  }
  #ui details.hidden { display: none; }

  #ui select { max-width: 100%; }

  /* ---- recent-fonts custom dropdown ---- */
  .recent-dropdown {
    position: relative;
    margin-bottom: 8px;
  }
  #ui button.recent-trigger {
    width: 100%;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 6px 10px;
    background: #0e1622;
    border: 1px solid #223040;
    border-radius: 2px;
    color: #b8ecff;
    font-family: inherit;
    font-size: 13px;
    line-height: 1.3;
    cursor: pointer;
    text-align: left;
    text-shadow: none;
    text-transform: none;
    letter-spacing: 0;
    min-height: 28px;
  }
  #ui button.recent-trigger:hover {
    border-color: #00e5ff;
  }
  #ui button.recent-trigger .recent-arrow {
    flex: 0 0 auto;
    color: #5a6774;
    font-size: 10px;
    transition: transform 0.12s;
    font-family: 'JetBrains Mono', monospace;
  }
  #ui .recent-dropdown.open .recent-trigger {
    border-color: #00e5ff;
  }
  #ui .recent-dropdown.open .recent-trigger .recent-arrow {
    transform: rotate(180deg);
    color: #00e5ff;
  }
  #ui button.recent-trigger .recent-trigger-label {
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  #ui button.recent-trigger .recent-trigger-label.placeholder {
    color: #5a6774;
    font-style: italic;
    font-family: 'JetBrains Mono', monospace;
    font-size: 10px;
  }
  .recent-menu {
    position: absolute;
    top: 100%;
    left: 0;
    right: 0;
    margin-top: 4px;
    background: #0a0e14;
    border: 1px solid #223040;
    border-radius: 2px;
    box-shadow: 0 6px 18px rgba(0, 0, 0, 0.55);
    z-index: 100;
    max-height: 320px;
    overflow-y: auto;
    padding: 4px;
  }
  .recent-menu[hidden] { display: none; }
  #ui button.recent-item {
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
    padding: 7px 10px;
    background: transparent;
    border: 0;
    border-radius: 2px;
    color: #b8ecff;
    font-size: 15px;
    font-weight: 400;
    line-height: 1.25;
    text-align: left;
    cursor: pointer;
    text-shadow: none;
    text-transform: none;
    letter-spacing: 0;
    min-height: 32px;
  }
  #ui button.recent-item:hover {
    background: rgba(0, 229, 255, 0.10);
    color: #d8f4ff;
  }
  #ui button.recent-item.current {
    background: rgba(0, 229, 255, 0.14);
    color: #00e5ff;
  }
  #ui button.recent-item .recent-item-name {
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  #ui button.recent-item .recent-item-meta {
    flex: 0 0 auto;
    font-family: 'JetBrains Mono', monospace;
    font-size: 9px;
    font-weight: 400;
    color: #5a6774;
    letter-spacing: 0;
  }
  #ui button.recent-item.current .recent-item-meta {
    color: #00e5ff;
  }
  .recent-empty {
    padding: 10px;
    color: #5d6774;
    font-size: 10px;
    font-style: italic;
    text-align: center;
    font-family: 'JetBrains Mono', monospace;
  }
"""

TGEN_PANEL_BODY = r"""
    <details class="section" open>
      <summary>Font</summary>
      <div class="section-body">
        <div class="field">
          <label>Search</label>
          <input type="text" id="fontSearch" placeholder="filter fonts..."
                 autocomplete="off" spellcheck="false">
        </div>
        <div class="recent-dropdown" id="recentDropdown">
          <button type="button" class="recent-trigger" id="recentTrigger">
            <span class="recent-trigger-label placeholder"
                  id="recentTriggerLabel">Recent fonts</span>
            <span class="recent-arrow">&#x25BE;</span>
          </button>
          <div class="recent-menu" id="recentMenu" hidden></div>
        </div>
        <div class="field">
          <label>Font</label>
          <select id="fontSel"></select>
        </div>
        <div class="font-meta" id="fontMeta">loading fonts…</div>
      </div>
    </details>

    <details class="section" open>
      <summary>Text</summary>
      <div class="section-body">
        <div class="field">
          <textarea id="textInput" rows="3"
                    placeholder="Enter text here (newlines create multiple lines)"
                    autocomplete="off" spellcheck="false"></textarea>
        </div>
      </div>
    </details>

    <details class="section" open>
      <summary>Typography</summary>
      <div class="section-body">
        <div class="field">
          <label>Size</label>
          <input type="text" id="fontSize" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Font size in pixels (8–1000). Drag or type."></div>
        <div class="field">
          <label>Line height</label>
          <input type="text" id="lineSpacing" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Line spacing multiplier (1.0 = tight, 1.5 = loose). Drag or type."></div>
        <div class="field">
          <label>Letter sp.</label>
          <input type="text" id="letterSpacing" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Extra letter spacing in pixels. Drag or type."></div>
        <div class="field">
          <label>Align</label>
          <select id="textAlign">
            <option value="left">Left</option>
            <option value="center">Center</option>
            <option value="right">Right</option>
          </select>
        </div>
      </div>
    </details>

    <details class="section" open>
      <summary>Colors</summary>
      <div class="section-body">
        <div class="field">
          <label>Text</label>
          <input type="text" id="textColor" autocomplete="off" spellcheck="false"
                 placeholder="#000000" title="Text color: hex, rgb(...), or name">
          <input type="color" id="textColorPicker" title="Pick text color">
        </div>
        <div class="field">
          <label>BG</label>
          <input type="text" id="bgColor" autocomplete="off" spellcheck="false"
                 placeholder="transparent"
                 title="Background: 'transparent' or a color. Empty = transparent.">
          <input type="color" id="bgColorPicker" title="Pick background color">
        </div>
      </div>
    </details>

    <details class="section" open>
      <summary>Opacity</summary>
      <div class="section-body">
        <div class="field">
          <label>BG %</label>
          <input type="text" id="bgOpacity" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Background opacity 0–100. Ignored when BG color is 'transparent'. Drag or type."></div>
        <div class="field">
          <label>Overall %</label>
          <input type="text" id="overallOpacity" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Whole-image opacity 0–100 — applied to the entire image uniformly (text + bg + effects). Drag or type."></div>
      </div>
    </details>

    <details class="section" open>
      <summary>Effects</summary>
      <div class="section-body">
        <div class="field">
          <label>Stroke</label>
          <input type="text" id="strokeColor" autocomplete="off" spellcheck="false"
                 placeholder="none" title="Stroke color, or empty for no stroke">
          <input type="color" id="strokeColorPicker" title="Pick stroke color">
        </div>
        <div class="field indent">
          <label>Width</label>
          <input type="text" id="strokeWidth" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Stroke width in pixels (0 = no stroke). Drag or type."></div>
        <div class="field">
          <label>Shadow</label>
          <input type="checkbox" id="shadowEnabled"
                 title="Enable drop shadow">
        </div>
        <div class="field indent">
          <label>Offset X</label>
          <input type="text" id="shadowOffsetX" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Shadow horizontal offset in pixels. Drag or type."></div>
        <div class="field indent">
          <label>Offset Y</label>
          <input type="text" id="shadowOffsetY" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Shadow vertical offset in pixels. Drag or type."></div>
        <div class="field indent">
          <label>Color</label>
          <input type="text" id="shadowColor" autocomplete="off" spellcheck="false"
                 placeholder="rgba(0,0,0,0.5)"
                 title="Shadow color: hex, rgb(...), rgba(...), or name">
          <input type="color" id="shadowColorPicker" title="Pick shadow color">
        </div>
      </div>
    </details>

    <details class="section" open>
      <summary>Layout</summary>
      <div class="section-body">
        <div class="field">
          <label>Padding</label>
          <input type="text" id="padding" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Padding around the text in pixels (0 = tight fit). Drag or type."></div>
      </div>
    </details>

    <details class="section" open>
      <summary>Export</summary>
      <div class="section-body">
        <div class="field">
          <label>Scale</label>
          <input type="text" id="exportScale" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Export resolution multiplier (0.1–4). Drag or type."></div>
        <div class="row">
          <button id="fitBtn">Fit</button>
          <button id="exportBtn" class="accent-red">Export PNG</button>
        </div>
        <div class="row">
          <button id="copyBtn">Copy</button>
        </div>
      </div>
    </details>

    <details class="section" open>
      <summary>State</summary>
      <div class="section-body">
        <div class="row">
          <button id="pgnRefreshStateBtn" style="flex:1;">Refresh</button>
          <button id="pgnNewStateBtn" class="accent-red" style="flex:1;">New</button>
        </div>
        <div class="row">
          <button id="pgnSaveStateBtn" style="flex:1;">Save</button>
          <button id="pgnLoadStateBtn" style="flex:1;">Load</button>
        </div>
        <div class="row">
          <button id="pgnSaveFileBtn" style="flex:1;">Save to file</button>
          <button id="pgnLoadFileBtn" style="flex:1;">Load from file</button>
        </div>
      </div>
    </details>
"""