"""
sl_base.py — CSS and panel body for the slides playground.

Panel layout:
  · Directory row: label + path input + Scan button
  · Filter row:    label + text input (live-filters the grid as you type)
  · Grid of slot cards

Each card:
  · slot-header: filename (left) + shape count (right) — above canvas
  · thumb-wrap: mini-canvas whose intrinsic aspect ratio matches the
    .kra document

Scan indicator: while a scan is running, the Scan button gets a
`.scanning` class (pulsing ring animation), is disabled, and its label
reads "Scanning…".  Old grid content stays visible until the new
results arrive — no flicker.

Filter: `#slFilterInput` narrows the visible grid to cards whose
filename, full path, or any text-shape content matches the query.
Case-insensitive, live (updates on every keystroke), empty filter shows
all cards.

No warn banner — boot-time cache load fails silently (empty grid).
"""

from pgruntime.css_tagged import TAGGED_BASE_CSS

SL_SPECIFIC_CSS = r"""
  .tag-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
    gap: 12px;
    margin-top: 12px;
    align-items: start;
  }

  /* No aspect-ratio: 1 — the canvas's intrinsic size determines cell
     height so landscape .kra documents give slim cells, portrait ones
     give tall cells. */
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

  /* Header above the canvas: filename on the left, count on the right. */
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

  /* Directory + filter inputs share styling — same row height, same
     text color, same focus underline.  Directory: label + input +
     Scan button.  Filter: label + input only. */
  #ui .field input#slDirInput,
  #ui .field input#slFilterInput {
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
  #ui .field input#slDirInput:focus,
  #ui .field input#slFilterInput:focus {
    border-bottom-color: #00e5ff;
  }

  #ui button#slScanBtn {
    flex: 0 0 auto;
    border-color: rgba(0, 229, 255, 0.72);
    color: #b8ecff;
    font-size: 10px;
    padding: 3px 10px;
  }
  #ui button#slScanBtn:hover:not(:disabled) {
    border-color: rgba(140, 225, 255, 1.0);
    background: rgba(0, 229, 255, 0.10);
    color: #d8f4ff;
  }
  #ui button#slScanBtn:disabled {
    cursor: wait;
    opacity: 0.85;
  }

  /* Pulsing ring around the button while a scan is running. */
  @keyframes sl-scan-pulse {
    0%, 100% { box-shadow: 0 0 0 0 rgba(0, 229, 255, 0.45); }
    50%      { box-shadow: 0 0 0 5px rgba(0, 229, 255, 0);    }
  }
  #ui button#slScanBtn.scanning {
    animation: sl-scan-pulse 1.2s ease-in-out infinite;
    border-color: rgba(255, 230, 0, 0.7);
    color: #ffe600;
  }
"""

SL_CSS = TAGGED_BASE_CSS + SL_SPECIFIC_CSS

SL_BODY = (
    '<div class="field">'
    +   '<label>Directory</label>'
    +   '<input type="text" id="slDirInput" '
    +     'placeholder="/path/to/kra/files" '
    +     'autocomplete="off" spellcheck="false">'
    +   '<button id="slScanBtn">Scan</button>'
    + '</div>'
    + '<div class="field">'
    +   '<label>Filter</label>'
    +   '<input type="text" id="slFilterInput" '
    +     'placeholder="filename or text" '
    +     'autocomplete="off" spellcheck="false">'
    + '</div>'
    + '<div id="slGrid" class="tag-grid"></div>'
)