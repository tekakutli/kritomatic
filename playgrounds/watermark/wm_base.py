"""
wm_base.py — CSS and panel body for the watermark playground.

Panel sections, in order:

    Source     dropzone for a .kra or image, Show-source toggle
    Watermark  dropzone for a watermark image
    Placement  anchor dropdown + X/Y unit (px/0..1) + X + Y +
               Snap-to-center + Snap-to-boundaries
    Size       sizeMode, sizeReference, sizeValue
    Transform  rotation select (0/90/180/270), flipH, flipV
    Appearance opacity %
    Output     embed mode dropdown, output path text input
    Actions    Fit, Generate .kra
    State      6 buttons (Refresh, New, Save, Load, Save-file, Load-file)

PLACEMENT MODEL
===============
`cfg.anchor` selects one of nine corners/edges:

    top_left      top_center      top_right
    left_center   center          right_center
    bottom_left   bottom_center   bottom_right

`cfg.marginX` / `cfg.marginY` hold the watermark's distance from the
anchor's edges.  Their interpretation is chosen by `cfg.marginMode`:

    "absolute" — pixels.  marginX = N means N pixels from the anchor's
                 horizontal edge.

    "percent"  — fraction (0..1) of AVAILABLE TRAVEL.  The travel is
                 the free space along the axis: W - wmW for horizontal,
                 H - wmH for vertical.  marginX = 0 → flush at the
                 anchor edge; 0.5 → centered; 1 → flush at the opposite
                 edge ("kissing" the opposite boundary).  The watermark
                 is always fully contained — the value can never push
                 it off-canvas.

This follows the industry-standard semantics for percentage-based
positioning (CSS `background-position` / `object-position`, Figma
constraints, Photoshop percent guides): percentage is of the space
the object can actually travel, not of the container's full extent.

Middle-of-image anchoring is the 0.5 case for free — no separate
"middle anchor" mode is needed.  Off-canvas placement stays available
via absolute mode with a negative/large value.

Position resolution (both modes, after the unit is interpreted):

    anchor = "top_left"     → x = mx,                y = my
    anchor = "top_right"    → x = W - wmW - mx,      y = my
    anchor = "bottom_right" → x = W - wmW - mx,      y = H - wmH - my
    anchor = "center"       → margins ignored (auto-center)

Dragging the chrome on the canvas updates anchor + margins on release
via a zone test (which zone of the canvas the watermark's center lands
in).  See wm_view.py's `positionToAnchorMargins`.

SNAP TO CENTER
==============
`cfg.snapToCenter` (default true) controls TWO things:

    1. Visual guide lines drawn at x = W/2 and y = H/2 in the canvas
       preview — shown when snap is on, hidden when off.
    2. The release-time anchor conversion: with snap on, the 3×3 zone
       test picks center-type anchors when the watermark's center lands
       in the middle third — which auto-centers that axis (the
       "magnetic pull" the user perceives).  With snap off, the
       conversion falls to a simple quadrant split (corner anchors
       only), so margins are measured from a corner and the exact
       dropped position is preserved — no auto-centering.

SNAP TO BOUNDARIES
==================
`cfg.snapToBoundaries` (default true) controls a SEPARATE snap:

    · In the release-time anchor conversion, if a watermark edge is
      within T = max(40, axis * 0.03) of the canvas boundary, the
      anchor is set to the corresponding left/right/top/bottom and
      the margin for that axis becomes 0 — the watermark visually
      snaps flush to the boundary.

    · Priority: boundary > center > corner.  If a boundary is within
      threshold, that wins; otherwise the center zone test is
      consulted; otherwise the corner is picked from the sign of
      center-vs-middle.

    · Turning snap-to-boundaries off means the drop position is
      preserved exactly (subject to whatever snap-to-center picks for
      the anchor).

`Show source` is enabled only when `state.sourceKind === "image"` —
`.kra` sources have dimensions but no decoded pixels, so there's
nothing to display.  The toggle is session-only (the source image
itself is session-only — see wm_core.py, SESSION-ONLY FIELDS).
"""

WM_CSS = r"""
  .wmDropZone {
    display: flex; align-items: center; gap: 8px;
    padding: 8px 10px; margin-bottom: 6px;
    border: 1px dashed #34445a;
    border-radius: 2px;
    background: #0e1622;
    font-size: 11px;
    cursor: pointer;
    transition: border-color 0.12s, background 0.12s, box-shadow 0.12s;
  }
  .wmDropZone.has-result {
    border-color: rgba(0, 229, 255, 0.45);
    border-style: solid;
  }
  .wmDropZone.drag-over {
    border-color: #00e5ff;
    background: rgba(0, 229, 255, 0.06);
    box-shadow: 0 0 0 1px rgba(0, 229, 255, 0.35);
  }
  .wmDropZone label {
    flex: 0 0 auto;
    color: #5a6774; font-size: 9px; font-weight: 700;
    letter-spacing: 0.14em; text-transform: uppercase;
  }
  .wmDropZone .wmInfo {
    flex: 1 1 auto; text-align: right; min-width: 0;
    color: #5a6774; font-size: 10px; font-style: italic;
    font-variant-numeric: tabular-nums;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .wmDropZone.has-result .wmInfo {
    color: #b8ecff; font-style: normal;
  }
  .wmDropZone.drag-over .wmInfo { color: #00e5ff; }
  .wmDropZone .wmClear {
    flex: 0 0 auto;
    min-width: 20px; padding: 1px 6px;
    font-size: 12px; font-weight: 700;
    color: #d48590; border: 1px solid #4a2830;
    background: transparent;
    border-radius: 2px;
    cursor: pointer;
  }
  .wmDropZone .wmClear:hover { border-color: #7a3e4a; color: #e8a0a8; }
  .wmDropZone .wmClear:disabled { opacity: 0.28; cursor: not-allowed; }

  #ui .field input[type=checkbox] {
    accent-color: #00e5ff;
    width: 14px; height: 14px; margin: 0;
    cursor: pointer;
  }
  #ui .field input[type=checkbox]:disabled {
    cursor: not-allowed;
    opacity: 0.5;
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

  /* ---- unit suffix next to X/Y fields ---- */
  #ui .field .margin-unit {
    flex: 0 0 auto;
    font-size: 9px;
    font-weight: 700;
    color: #5a6774;
    min-width: 28px;
    text-align: right;
    font-family: 'JetBrains Mono', 'Fira Code', monospace;
    letter-spacing: 0.05em;
    user-select: none;
  }

  .margin-hint {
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
  }
  .margin-hint .hl { color: #00e5ff; font-weight: 700; }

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
  #ui button.accent-red:disabled {
    opacity: 0.4;
    cursor: not-allowed;
  }
  #ui details.hidden { display: none; }
  #ui select { max-width: 100%; }

  .wm-hint {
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
  }
  .wm-hint[hidden] { display: none; }
  .wm-hint .hl { color: #00e5ff; font-weight: 700; }
  .wm-hint .warn { color: #ffe600; }
"""

WM_PANEL_BODY = r"""
    <details class="section" open>
      <summary>Source</summary>
      <div class="section-body">
        <div class="wmDropZone" id="sourceDrop" data-role="source">
          <label>Source</label>
          <span class="wmInfo" id="sourceInfo">drop .kra or image</span>
          <button class="wmClear" id="sourceClear" type="button"
                  disabled title="Clear source">&#x00D7;</button>
        </div>
        <div class="field">
          <label>Show source</label>
          <input type="checkbox" id="showSourceImage" checked disabled
                 title="Show the source image as a backdrop on the canvas.  Only available for image sources — .kra files carry dimensions but no decoded pixels.">
        </div>
      </div>
    </details>

    <details class="section" open>
      <summary>Watermark</summary>
      <div class="section-body">
        <div class="wmDropZone" id="watermarkDrop" data-role="watermark">
          <label>Image</label>
          <span class="wmInfo" id="watermarkInfo">drop watermark image</span>
          <button class="wmClear" id="watermarkClear" type="button"
                  disabled title="Clear watermark">&#x00D7;</button>
        </div>
      </div>
    </details>

    <details class="section" open>
      <summary>Placement</summary>
      <div class="section-body">
        <div class="field">
          <label>Anchor</label>
          <select id="anchorSel"
                  title="Which corner/edge the watermark hugs.  X / Y are measured from that anchor's edges toward the watermark.">
            <option value="top_left">top-left</option>
            <option value="top_center">top-center</option>
            <option value="top_right">top-right</option>
            <option value="left_center">mid-left</option>
            <option value="center">center</option>
            <option value="right_center">mid-right</option>
            <option value="bottom_left">bottom-left</option>
            <option value="bottom_center">bottom-center</option>
            <option value="bottom_right">bottom-right</option>
          </select>
        </div>
        <div class="field">
          <label>X/Y unit</label>
          <select id="marginModeSel"
                  title="How X and Y are interpreted.  px: pixel distance from the anchor's edge.  0..1: fraction of available travel — 0 = flush at anchor, 0.5 = centered, 1 = flush at opposite.  Percent is of travel (canvas minus watermark), so the watermark is always fully contained.">
            <option value="absolute">px</option>
            <option value="percent">0..1 (travel)</option>
          </select>
        </div>
        <div class="field"><label>X</label>
          <input type="text" id="marginX" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Horizontal position value.  Units: px from the anchor edge (absolute), or fraction of travel 0..1 (percent).  Ignored for center anchors.  Drag or type.">
          <span class="margin-unit" id="marginXUnit">px</span></div>
        <div class="field"><label>Y</label>
          <input type="text" id="marginY" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Vertical position value.  Units: px from the anchor edge (absolute), or fraction of travel 0..1 (percent).  Ignored for center anchors.  Drag or type.">
          <span class="margin-unit" id="marginYUnit">px</span></div>
        <div class="margin-hint" id="marginHint">
          Pixel distance from the anchor's edge.
        </div>
        <div class="field">
          <label>Snap to center</label>
          <input type="checkbox" id="snapToCenter" checked
                 title="Show guide lines at the center of the canvas (x = W/2, y = H/2) and snap the watermark to them when dropped nearby.">
        </div>
        <div class="field">
          <label>Snap to bounds</label>
          <input type="checkbox" id="snapToBoundaries" checked
                 title="Snap the watermark flush against the canvas boundary when its edge is dropped within a small distance.  Independent of snap-to-center.">
        </div>
      </div>
    </details>

    <details class="section" open>
      <summary>Size</summary>
      <div class="section-body">
        <div class="field">
          <label>Mode</label>
          <select id="sizeModeSel">
            <option value="relative">relative</option>
            <option value="absolute">absolute</option>
          </select>
        </div>
        <div class="field">
          <label>Reference</label>
          <select id="sizeRefSel">
            <option value="width">width</option>
            <option value="height">height</option>
            <option value="longest">longest</option>
            <option value="shortest">shortest</option>
          </select>
        </div>
        <div class="field"><label>Value</label>
          <input type="text" id="sizeValue" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Fraction (relative mode) or pixels (absolute mode). Drag or type."></div>
      </div>
    </details>

    <details class="section" open>
      <summary>Transform</summary>
      <div class="section-body">
        <div class="field">
          <label>Rotation</label>
          <select id="rotationSel"
                  title="Cardinal rotations only — 0/90/180/270.  Size stays constant across rotations.">
            <option value="0">0°</option>
            <option value="90">90° CW</option>
            <option value="180">180°</option>
            <option value="270">270° CW</option>
          </select>
        </div>
        <div class="field">
          <label>Flip H</label>
          <input type="checkbox" id="flipH">
        </div>
        <div class="field">
          <label>Flip V</label>
          <input type="checkbox" id="flipV">
        </div>
      </div>
    </details>

    <details class="section" open>
      <summary>Appearance</summary>
      <div class="section-body">
        <div class="field"><label>Opacity %</label>
          <input type="text" id="opacity" class="scrubInput"
                 autocomplete="off" spellcheck="false"
                 title="Watermark opacity, 0-100. Drag or type."></div>
      </div>
    </details>

    <details class="section" open>
      <summary>Output</summary>
      <div class="section-body">
        <div class="field">
          <label>Embed</label>
          <select id="embedModeSel">
            <option value="kra_group">kra group</option>
            <option value="baked_png">baked PNG</option>
          </select>
        </div>
        <div class="field"><label>Path</label>
          <input type="text" id="outputPath"
                 autocomplete="off" spellcheck="false"
                 title="Output .kra path on the server's filesystem."></div>
        <div class="wm-hint" id="generateHint" hidden></div>
      </div>
    </details>

    <details class="section" open>
      <summary>Actions</summary>
      <div class="section-body">
        <div class="row">
          <button id="fitBtn" style="flex:1;">Fit</button>
          <button id="generateBtn" class="accent-red" style="flex:1;">Generate .kra</button>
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