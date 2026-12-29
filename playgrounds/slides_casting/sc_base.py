"""
sc_base.py — CSS and panel body for the slides_casting playground.

Clone of sl_base.py with three additions:
  · Fixed left sidebar layout (from kra_inspector) — the panel is pinned
    to the left at a fixed width, always visible, and the rest of the
    page is an empty area on the right.
  · Source dropzone (from watermark) — accepts a .kra or an image, reads
    the document dimensions ("area").
  · A canvas area on the right where the loaded source's canvas is
    drawn (sized and positioned by sc_canvas.js).
  · Selected-slide highlight (.tag-cell.selected) — clicking a card in
    the grid selects it and draws its text-shape overlay on the canvas.
"""

from pgruntime.css_tagged import TAGGED_BASE_CSS

SC_SPECIFIC_CSS = r"""
  /* ============================================================
     SLIDES GRID (from sl_base.py, adapted)
     ============================================================ */

  .tag-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
    gap: 12px;
    margin-top: 12px;
    align-items: start;
  }

  .tag-cell .thumb-wrap {
    position: relative;
    width: 100%;
    background: #0a0e14;
    border: 1px solid #1e2836;
    border-radius: 2px;
    overflow: hidden;
  }

  .tag-cell .thumb-wrap canvas.slot-canvas {
    display: block;
    width: 100%;
    height: auto;
  }

  .tag-cell.error .thumb-wrap {
    border-color: rgba(255, 100, 120, 0.55);
  }

  .tag-cell .slot-header {
    display: flex;
    align-items: baseline;
    gap: 6px;
    margin-bottom: 4px;
    padding: 0 2px;
  }

  .tag-cell .tag-label {
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-family: inherit;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.04em;
    color: #00e5ff;
    cursor: default;
  }

  .tag-cell .slot-info {
    flex: 0 0 auto;
    font-size: 9px;
    color: #5a6774;
    font-style: italic;
    letter-spacing: 0.02em;
  }
  .tag-cell.error .slot-info {
    color: #d48590;
    font-style: normal;
  }

  /* ---- Selected slide highlight ---- */
  .tag-cell {
    cursor: pointer;
  }
  .tag-cell.selected .thumb-wrap {
    border-color: rgba(255, 230, 0, 0.9);
    box-shadow: 0 0 0 1px rgba(255, 230, 0, 0.35),
                0 0 8px rgba(255, 230, 0, 0.25);
  }
  .tag-cell.selected .tag-label {
    color: #ffe600;
  }

  #ui .field input#scDirInput,
  #ui .field input#scFilterInput {
    flex: 1 1 auto;
    min-width: 0;
    background: transparent;
    border: 0;
    border-bottom: 1px solid #223040;
    color: #00e5ff;
    font-family: inherit;
    font-size: 11px;
    font-weight: 700;
    padding: 3px 4px;
    outline: none;
  }
  #ui .field input#scDirInput:focus,
  #ui .field input#scFilterInput:focus {
    border-bottom-color: #00e5ff;
  }

  #ui button#scScanBtn {
    flex: 0 0 auto;
    border-color: rgba(0, 229, 255, 0.72);
    color: #b8ecff;
    font-size: 10px;
    padding: 3px 10px;
  }
  #ui button#scScanBtn:hover:not(:disabled) {
    border-color: rgba(140, 225, 255, 1.0);
    background: rgba(0, 229, 255, 0.10);
    color: #d8f4ff;
  }
  #ui button#scScanBtn:disabled {
    cursor: wait;
    opacity: 0.85;
  }

  @keyframes sc-scan-pulse {
    0%, 100% { box-shadow: 0 0 0 0 rgba(0, 229, 255, 0.45); }
    50%      { box-shadow: 0 0 0 5px rgba(0, 229, 255, 0);    }
  }
  #ui button#scScanBtn.scanning {
    animation: sc-scan-pulse 1.2s ease-in-out infinite;
    border-color: rgba(255, 230, 0, 0.7);
    color: #ffe600;
  }
  #ui .field input#scOutInput {
    flex: 1 1 auto;
    min-width: 0;
    background: transparent;
    border: 0;
    border-bottom: 1px solid #223040;
    color: #00e5ff;
    font-family: inherit;
    font-size: 11px;
    font-weight: 700;
    padding: 3px 4px;
    outline: none;
  }
  #ui .field input#scOutInput:focus {
    border-bottom-color: #00e5ff;
  }

  #ui button#scGenBtn {
    flex: 0 0 auto;
    border-color: rgba(140, 225, 160, 0.72);
    color: #b8f0c8;
    font-size: 10px;
    padding: 3px 10px;
  }
  #ui button#scGenBtn:hover:not(:disabled) {
    border-color: rgba(160, 240, 180, 1.0);
    background: rgba(140, 225, 160, 0.10);
    color: #d8ffe0;
  }
  #ui button#scGenBtn:disabled {
    cursor: wait;
    opacity: 0.85;
  }

  /* ============================================================
     FIXED LEFT SIDEBAR LAYOUT (from kra_inspector)
     ============================================================
     The panel body (#ui) is pinned to the left edge at a fixed
     width, always visible, and scrolls vertically.  The rest of the
     page is pushed right by matching padding on <body> and hosts
     the canvas area (#scCanvasArea, styled below and created by
     sc_canvas.js). */

  html, body {
    margin: 0 !important;
    padding: 0 !important;
    height: 100%;
  }

  body {
    padding-left: 360px !important;
    box-sizing: border-box !important;
  }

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
    width: 360px !important;
    max-width: 360px !important;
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

  [data-toggle="panel"],
  [data-toggle="ui"],
  .panel-toggle,
  .sidebar-toggle {
    display: none !important;
  }

  /* ============================================================
     SOURCE DROPZONE (from watermark's wm_base.py, renamed sc)
     ============================================================ */

  .scDropZone {
    display: flex; align-items: center; gap: 8px;
    padding: 8px 10px; margin-bottom: 6px;
    border: 1px dashed #34445a;
    border-radius: 2px;
    background: #0e1622;
    font-size: 11px;
    cursor: pointer;
    transition: border-color 0.12s, background 0.12s, box-shadow 0.12s;
  }
  .scDropZone.has-result {
    border-color: rgba(0, 229, 255, 0.45);
    border-style: solid;
  }
  .scDropZone.drag-over {
    border-color: #00e5ff;
    background: rgba(0, 229, 255, 0.06);
    box-shadow: 0 0 0 1px rgba(0, 229, 255, 0.35);
  }
  .scDropZone label {
    flex: 0 0 auto;
    color: #5a6774; font-size: 9px; font-weight: 700;
    letter-spacing: 0.14em; text-transform: uppercase;
  }
  .scDropZone .scInfo {
    flex: 1 1 auto; text-align: right; min-width: 0;
    color: #5a6774; font-size: 10px; font-style: italic;
    font-variant-numeric: tabular-nums;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .scDropZone.has-result .scInfo {
    color: #b8ecff; font-style: normal;
  }
  .scDropZone.drag-over .scInfo { color: #00e5ff; }
  .scDropZone .scClear {
    flex: 0 0 auto;
    min-width: 20px; padding: 1px 6px;
    font-size: 12px; font-weight: 700;
    color: #d48590; border: 1px solid #4a2830;
    background: transparent;
    border-radius: 2px;
    cursor: pointer;
  }
  .scDropZone .scClear:hover { border-color: #7a3e4a; color: #e8a0a8; }
  .scDropZone .scClear:disabled { opacity: 0.28; cursor: not-allowed; }

  #ui .field input[type=checkbox] {
    accent-color: #00e5ff;
    width: 14px; height: 14px; margin: 0;
    cursor: pointer;
  }
  #ui .field input[type=checkbox]:disabled {
    cursor: not-allowed;
    opacity: 0.5;
  }

  /* ============================================================
     SOURCE CANVAS AREA (right side)
     ============================================================
     Created by sc_canvas.js via document.createElement and appended
     to <body>.  Fixed position, filling the area to the right of
     the sidebar.  #scSourceCanvas is sized to the source's aspect
     ratio (JS sets width/height attributes + CSS width/height). */

  #scCanvasArea {
    position: fixed;
    left: 360px;
    right: 0;
    top: 0;
    bottom: 0;
    background: #0a0e14;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 24px;
    box-sizing: border-box;
    overflow: hidden;
    z-index: 1;
  }

  #scCanvasEmpty {
    color: #3d4756;
    font-size: 13px;
    font-weight: 700;
    font-family: 'JetBrains Mono', 'Fira Code', monospace;
    text-align: center;
    letter-spacing: 0.04em;
    user-select: none;
  }

  #scSourceCanvas {
    max-width: 100%;
    max-height: 100%;
    background: #0e1622;
    border: 1px dashed #34445a;
    box-shadow: 0 4px 16px rgba(0, 0, 0, 0.5);
    display: none;
  }
  #scSourceCanvas.has-source {
    display: block;
  }
"""

SC_CSS = TAGGED_BASE_CSS + SC_SPECIFIC_CSS

SC_BODY = (
    '<div class="field">'
    +   '<label>Directory</label>'
    +   '<input type="text" id="scDirInput" '
    +     'placeholder="/path/to/kra/files" '
    +     'autocomplete="off" spellcheck="false">'
    +   '<button id="scScanBtn">Scan</button>'
    + '</div>'
    + '<div class="field">'
    +   '<label>Filter</label>'
    +   '<input type="text" id="scFilterInput" '
    +     'placeholder="filename or text" '
    +     'autocomplete="off" spellcheck="false">'
    + '</div>'
    + '<div class="field">'
    +   '<label>Output</label>'
    +   '<input type="text" id="scOutInput" '
    +     'placeholder="/tmp/slide.kra" '
    +     'autocomplete="off" spellcheck="false">'
    +   '<button id="scGenBtn">Generate .kra</button>'
    + '</div>'
    + '<div class="scDropZone" id="scSourceDrop" data-role="source">'
    +   '<label>Source</label>'
    +   '<span class="scInfo" id="scSourceInfo">drop .kra or image</span>'
    +   '<button class="scClear" id="scSourceClear" type="button" '
    +     'disabled title="Clear source">&#x00D7;</button>'
    + '</div>'
    + '<div class="field">'
    +   '<label>Show source</label>'
    +   '<input type="checkbox" id="scShowSource" checked disabled '
    +     'title="Draw the source image as the canvas backdrop. '
    +     'Only available for image sources — .kra files carry '
    +     'dimensions but no decoded pixels.">'
    + '</div>'
    + '<div id="scGrid" class="tag-grid"></div>'
)
