"""
sl_base.py — CSS and panel body for the slides playground.

Shared chrome from `pgruntime.css_tagged` / `pgruntime.html_tagged`.
Slides-specific: directory input + scan/reload buttons, canvas wrapper
for the mini-canvas visualization, slot-info line.
"""

from pgruntime.css_tagged  import TAGGED_BASE_CSS
from pgruntime.html_tagged import tagged_button_rows

SL_SPECIFIC_CSS = r"""
  .tag-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
    gap: 12px;
    margin-top: 12px;
  }

  .tag-cell .thumb-wrap {
    position: relative;
    width: 100%;
    aspect-ratio: 1;
    background: #0a0e14;
    border: 1px solid #1e2836;
    border-radius: 2px;
    display: flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
  }

  .tag-cell .thumb-wrap canvas.slot-canvas {
    display: block;
    width: 100%;
    height: 100%;
  }

  .tag-cell.error .thumb-wrap {
    border-color: rgba(255, 100, 120, 0.55);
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
    margin-top: 4px;
  }
  .tag-cell .tag-input:focus { border-color: #00e5ff; }
  .tag-cell .tag-input:hover:not(:focus) { border-color: #34445a; }

  .tag-cell .slot-info {
    font-size: 9px;
    color: #5a6774;
    font-style: italic;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    margin-top: 2px;
    margin-bottom: 4px;
    letter-spacing: 0.02em;
  }
  .tag-cell.error .slot-info {
    color: #d48590;
    font-style: normal;
  }

  #ui input#slDirInput {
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
  #ui input#slDirInput:focus { border-bottom-color: #00e5ff; }

  #ui button#slScanBtn {
    border-color: rgba(0, 229, 255, 0.72);
    color: #b8ecff;
  }
  #ui button#slScanBtn:hover:not(:disabled) {
    border-color: rgba(140, 225, 255, 1.0);
    background: rgba(0, 229, 255, 0.10);
    color: #d8f4ff;
  }
"""

SL_CSS = TAGGED_BASE_CSS + SL_SPECIFIC_CSS

SL_BODY = (
    '<div id="slWarn" class="tagged-warn" hidden></div>'
    + '<div class="field">'
    +   '<label>Directory</label>'
    +   '<input type="text" id="slDirInput" '
    +     'placeholder="/path/to/kra/files" '
    +     'autocomplete="off" spellcheck="false">'
    + '</div>'
    + '<div class="row">'
    +   '<button id="slScanBtn" style="flex:1;">Scan directory</button>'
    +   '<button id="slReloadBtn" style="flex:1;">Reload files</button>'
    + '</div>'
    + tagged_button_rows("sl", content_noun="slides")
    + '<div id="slGrid" class="tag-grid"></div>'
)