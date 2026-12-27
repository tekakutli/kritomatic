"""
pgen_base.py — CSS and panel body for the pattern_gen playground.

Panel sections, in order:

    Mode       dropdown
    Images     slots 0/1/2 (drop targets, thumbnails, clear buttons)
    Layout     repeatX, repeatY, offset
    Spacing    verticalGap, horizontalGap (%, + = gap, − = overlap)
    Transform  scale (global), indented per-image scale #1..3,
               globalRotation (global), indented per-image Δrot #1..3,
               BG color (text + native picker)
    Variations numVariations, imageMode, seed (hidden unless variations)
    Canvas Fit dim-probe dropzone + target W×H + Min repeat +
               "Fit to canvas" button + result info box
    State      6 buttons (Refresh, New, Save, Load, Save-file, Load-file)
    Export     exportScale, Fit, Export PNG

The `dimSlot` in Canvas Fit is a slim dropzone that reads an image's OR
a .kra file's dimensions and writes them into canvasFitW/H.  Nothing is
stored, cached, or persisted — the file is decoded transiently and
discarded.

`Min repeat` (bound to cfg.minRepeat) is the fit algorithm's floor —
the minimum number of tiles in either axis.  Fit will not pick fewer
than this.  Default 4 matches the historical REPEAT_X=REPEAT_Y=4 from
img2pattern*.py.  Set to 1 to restore the old best-fit behaviour.
"""

PATTERN_GEN_CSS = r"""
  /* ---- image slot: row with thumbnail + controls ---- */
  .imgSlot {
    display: flex; align-items: center; gap: 8px;
    padding: 6px; margin-bottom: 6px;
    border: 1px solid #223040; border-radius: 2px;
    background: #0e1622;
    transition: border-color 0.12s, background 0.12s,
                box-shadow 0.12s, opacity 0.12s;
    font-size: 10px;
  }
  .imgSlot.has-image { border-color: rgba(0, 229, 255, 0.45); }
  .imgSlot.disabled  { opacity: 0.45; }
  .imgSlot.drag-over {
    border-color: #00e5ff;
    background: rgba(0, 229, 255, 0.06);
    box-shadow: 0 0 0 1px rgba(0, 229, 255, 0.35);
  }
  .imgSlot.drag-source { opacity: 0.45; }

  .slot-thumb-wrap {
    flex: 0 0 48px;
    width: 48px; height: 48px;
    background: #050810;
    border: 1px solid #1e2836;
    border-radius: 2px;
    display: flex; align-items: center; justify-content: center;
    overflow: hidden;
  }
  .imgSlot.drag-over .slot-thumb-wrap { border-color: #00e5ff; }
  .slot-thumb-wrap canvas,
  .slot-thumb-wrap img {
    display: block;
    max-width: 100%; max-height: 100%;
    object-fit: contain;
    cursor: grab;
  }
  .slot-placeholder {
    color: #3d4756; font-size: 9px; font-style: italic;
    text-align: center; line-height: 1.2;
    padding: 2px; pointer-events: none;
  }
  .imgSlot.drag-over .slot-placeholder { color: #00e5ff; }

  .slot-info {
    flex: 1 1 auto; min-width: 0;
    display: flex; flex-direction: column; gap: 4px;
  }
  .slot-top { display: flex; align-items: center; gap: 6px; min-width: 0; }
  .imgSlot label {
    flex: 0 0 auto;
    color: #5a6774; font-size: 9px; font-weight: 700;
    letter-spacing: 0.14em; text-transform: uppercase;
  }
  .slot-name {
    flex: 1 1 auto; min-width: 0;
    color: #5a6774; font-size: 9px;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .imgSlot.has-image .slot-name { color: #b8ecff; }

  #ui .imgSlot .slot-clear {
    flex: 0 0 auto; min-width: 20px; padding: 1px 4px;
    font-size: 12px; font-weight: 700;
    color: #d48590; border-color: #4a2830;
    background: transparent;
  }
  #ui .imgSlot .slot-clear:hover:not(:disabled) {
    background: rgba(212,133,144,0.10);
    border-color: #7a3e4a; color: #e8a0a8;
  }
  #ui .imgSlot .slot-clear:disabled { opacity: 0.28; cursor: not-allowed; }

  .slot-controls input[type=file] {
    flex: 1 1 auto; min-width: 0; max-width: 100%;
    font-size: 9px; color: #7b8794;
    background: transparent; border: 0; padding: 0;
    cursor: pointer;
  }
  .slot-controls input[type=file]::file-selector-button {
    background: transparent; color: #b8ecff;
    border: 1px solid #34445a; border-radius: 2px;
    padding: 2px 6px; font-family: inherit; font-size: 9px;
    cursor: pointer; margin-right: 4px;
  }
  .slot-controls input[type=file]::file-selector-button:hover {
    border-color: #00e5ff; color: #d8f4ff;
  }

  /* ---- slim dimension-probe dropzone (Canvas Fit section) ---- */
  .dimSlot {
    display: flex; align-items: center; gap: 6px;
    padding: 4px 8px;
    margin-bottom: 6px;
    border: 1px dashed #34445a;
    border-radius: 2px;
    background: transparent;
    font-size: 10px;
    transition: border-color 0.12s, background 0.12s,
                color 0.12s, box-shadow 0.12s;
    cursor: default;
  }
  .dimSlot label {
    flex: 0 0 auto;
    color: #5a6774; font-size: 9px; font-weight: 700;
    letter-spacing: 0.14em; text-transform: uppercase;
  }
  .dimSlot .dimInfo {
    flex: 1 1 auto; text-align: right; min-width: 0;
    color: #5a6774; font-size: 10px; font-style: italic;
    font-variant-numeric: tabular-nums;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .dimSlot.has-result .dimInfo {
    color: #b8ecff; font-style: normal;
  }
  .dimSlot.drag-over {
    border-color: #00e5ff;
    border-style: solid;
    background: rgba(0, 229, 255, 0.06);
    box-shadow: 0 0 0 1px rgba(0, 229, 255, 0.35);
  }
  .dimSlot.drag-over .dimInfo { color: #00e5ff; }

  /* ---- indented field (secondary controls under a global parent) ---- */
  .field.indent {
    padding-left: 16px;
    position: relative;
  }
  .field.indent::before {
    content: "";
    position: absolute;
    left: 5px;
    top: 4px;
    bottom: 4px;
    width: 1px;
    background: #223040;
  }
  .field.indent label {
    color: #6d7a8a;
    font-size: 10px;
  }

  /* ---- numeric / text config fields ---- */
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

  /* ---- background color picker (native <input type="color">) ---- */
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

  /* ---- canvas-fit result info box ---- */
  .canvas-fit-info {
    margin-top: 6px;
    padding: 6px 8px;
    background: #0e1622;
    border: 1px solid #223040;
    border-radius: 2px;
    color: #7b8794;
    font-size: 10px;
    font-family: inherit;
    font-variant-numeric: tabular-nums;
    line-height: 1.5;
    white-space: pre-wrap;
  }
  .canvas-fit-info[hidden] { display: none; }
  .canvas-fit-info .hl { color: #00e5ff; font-weight: 700; }
  .canvas-fit-info .ok { color: #b8ecff; }
  .canvas-fit-info .warn { color: #ffe600; }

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
"""

PATTERN_GEN_PANEL_BODY = r"""
    <details class="section" open>
      <summary>Mode</summary>
      <div class="section-body">
        <div class="field">
          <label>Mode</label>
          <select id="modeSel">
            <option value="single">Single image</option>
            <option value="pair">Pair (2 images)</option>
            <option value="variations">Variations</option>
            <option value="interleaved">Interleaved (3 images)</option>
          </select>
        </div>
      </div>
    </details>

    <details class="section" open>
      <summary>Images</summary>
      <div class="section-body">
        <div class="imgSlot" id="imgSlot0" data-slot="0">
          <div class="slot-thumb-wrap" id="imgThumb0"></div>
          <div class="slot-info">
            <div class="slot-top">
              <label>#1</label>
              <span class="slot-name" id="imgName0">none</span>
              <button class="slot-clear" id="imgClear0" type="button"
                      disabled title="Clear image">&#x00D7;</button>
            </div>
            <div class="slot-controls">
              <input type="file" id="imgFile0" accept="image/*">
            </div>
          </div>
        </div>
        <div class="imgSlot" id="imgSlot1" data-slot="1">
          <div class="slot-thumb-wrap" id="imgThumb1"></div>
          <div class="slot-info">
            <div class="slot-top">
              <label>#2</label>
              <span class="slot-name" id="imgName1">none</span>
              <button class="slot-clear" id="imgClear1" type="button"
                      disabled title="Clear image">&#x00D7;</button>
            </div>
            <div class="slot-controls">
              <input type="file" id="imgFile1" accept="image/*">
            </div>
          </div>
        </div>
        <div class="imgSlot" id="imgSlot2" data-slot="2">
          <div class="slot-thumb-wrap" id="imgThumb2"></div>
          <div class="slot-info">
            <div class="slot-top">
              <label>#3</label>
              <span class="slot-name" id="imgName2">none</span>
              <button class="slot-clear" id="imgClear2" type="button"
                      disabled title="Clear image">&#x00D7;</button>
            </div>
            <div class="slot-controls">
              <input type="file" id="imgFile2" accept="image/*">
            </div>
          </div>
        </div>
      </div>
    </details>

    <details class="section" open>
      <summary>Layout</summary>
      <div class="section-body">
        <div class="field"><label>Repeat X</label>
          <input type="text" id="repeatX" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Horizontal repeats (1–32). Drag or type."></div>
        <div class="field"><label>Repeat Y</label>
          <input type="text" id="repeatY" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Vertical repeats (1–32). Drag or type."></div>
        <div class="field"><label>Offset</label>
          <input type="text" id="offset" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Horizontal offset per row, in pixels. Continuous per-row offset (no wrap). Drag or type."></div>
      </div>
    </details>

    <details class="section" open>
      <summary>Spacing</summary>
      <div class="section-body">
        <div class="field"><label>V gap %</label>
          <input type="text" id="vGap" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Vertical spacing as % of tile height. Positive = gap, negative = overlap. Drag or type."></div>
        <div class="field"><label>H gap %</label>
          <input type="text" id="hGap" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Horizontal spacing as % of tile width. Positive = gap, negative = overlap. Drag or type."></div>
      </div>
    </details>

    <details class="section" open>
      <summary>Transform</summary>
      <div class="section-body">
        <div class="field"><label>Scale %</label>
          <input type="text" id="scale" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Global scale for all images. Positive = grow, negative = shrink. 0 = neutral. factor = 1 + pct/100. Drag or type."></div>
        <div class="field indent"><label>Scale #1</label>
          <input type="text" id="perImageScale0" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Secondary scale for image #1 (applied after global scale). Positive = grow, negative = shrink. Drag or type."></div>
        <div class="field indent"><label>Scale #2</label>
          <input type="text" id="perImageScale1" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Secondary scale for image #2. Drag or type."></div>
        <div class="field indent"><label>Scale #3</label>
          <input type="text" id="perImageScale2" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Secondary scale for image #3. Drag or type."></div>

        <div class="field"><label>Global rot°</label>
          <input type="text" id="globalRotation" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Global rotation added to every image's per-image rotation (−360 to 360). Drag or type."></div>
        <div class="field indent"><label>&#x0394;rot° #1</label>
          <input type="text" id="rotation0" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Per-image rotation for #1, additive on global rotation (−360 to 360). Drag or type."></div>
        <div class="field indent"><label>&#x0394;rot° #2</label>
          <input type="text" id="rotation1" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Per-image rotation for #2, additive on global rotation. Drag or type."></div>
        <div class="field indent"><label>&#x0394;rot° #3</label>
          <input type="text" id="rotation2" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Per-image rotation for #3, additive on global rotation. Drag or type."></div>

        <div class="field"><label>BG color</label>
          <input type="text" id="background" placeholder="transparent"
                 autocomplete="off" spellcheck="false"
                 title="CSS color: hex (#RRGGBB or bare RRGGBB), rgb(...), or common name (red, white, ...). Empty = transparent.">
          <input type="color" id="backgroundPicker"
                 title="Click to pick a color — syncs with the text field."></div>
      </div>
    </details>

    <details class="section hidden" id="variationsSection" open>
      <summary>Variations</summary>
      <div class="section-body">
        <div class="field"><label>Count</label>
          <input type="text" id="numVariations" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Number of rotated variations (1–32). Drag or type."></div>
        <div class="field">
          <label>Select</label>
          <select id="imageMode">
            <option value="sequential">sequential</option>
            <option value="random">random</option>
          </select>
        </div>
        <div class="field"><label>Seed</label>
          <input type="text" id="seed" placeholder="random"
                 autocomplete="off" spellcheck="false"
                 title="Optional integer seed for 'random' mode."></div>
      </div>
    </details>

    <details class="section" open>
      <summary>Canvas Fit</summary>
      <div class="section-body">
        <div class="dimSlot" id="dimSlot" data-role="dim-probe"
             title="Drop an image or .kra file here to read its dimensions into W/H. Nothing is stored.">
          <label>Probe</label>
          <span class="dimInfo" id="dimInfo">drop image or .kra to read dims</span>
        </div>
        <div class="field"><label>Width</label>
          <input type="text" id="canvasFitW" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Target canvas width in pixels. Drag or type."></div>
        <div class="field"><label>Height</label>
          <input type="text" id="canvasFitH" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Target canvas height in pixels. Drag or type."></div>
        <div class="field"><label>Min repeat</label>
          <input type="text" id="canvasFitMinRepeat" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Minimum tiles per axis for the Fit algorithm. Fit will not pick fewer than this in either axis. Higher = more instances, smaller tiles. Default 4. Set to 1 to restore best-fit (may give 1×1). Drag or type."></div>
        <div class="row">
          <button id="canvasFitBtn" style="flex:1;">Fit to canvas</button>
        </div>
        <div id="canvasFitInfo" class="canvas-fit-info" hidden></div>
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

    <details class="section" open>
      <summary>Export</summary>
      <div class="section-body">
        <div class="field"><label>Scale</label>
          <input type="text" id="exportScale" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Export resolution multiplier (0.1–4). Drag or type."></div>
        <div class="row">
          <button id="fitBtn">Fit</button>
          <button id="exportBtn" class="accent-red">Export PNG</button>
        </div>
      </div>
    </details>
"""
