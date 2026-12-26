"""CSS and panel body for the taggedtexts playground.

Shared chrome from `pgruntime.css_tagged` / `pgruntime.html_tagged`.
Text-specific: grid container, `.tag-row` / `.drag-grip` / `.tag-input`
/ `.text-area` / `.tt-hist-popover` / `.tag-add`.
"""

from pgruntime.css_tagged  import TAGGED_BASE_CSS
from pgruntime.html_tagged import tagged_button_rows

TT_SPECIFIC_CSS = r"""
  .tag-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
    gap: 12px;
    margin-top: 12px;
  }

  .tag-cell.drag-over .text-area {
    border-color: rgba(0,229,255,0.55);
  }

  .tag-cell .tag-row {
    display: flex;
    gap: 4px;
    align-items: center;
  }

  .tag-cell .drag-grip {
    flex: 0 0 auto;
    width: 16px;
    text-align: center;
    color: #5a6774;
    cursor: grab;
    font-size: 12px;
    line-height: 1;
    user-select: none;
  }
  .tag-cell .drag-grip:hover { color: #b8c4d2; }
  .tag-cell .drag-grip:active { cursor: grabbing; }

  .tag-cell .tag-input {
    flex: 1 1 auto;
    min-width: 0;
    background: #0a0e14;
    border: 1px solid #223040;
    color: #00e5ff;
    font-family: inherit;
    font-size: 11px;
    font-weight: 700;
    padding: 4px 6px;
    border-radius: 2px;
    outline: none;
    letter-spacing: 0.04em;
  }
  .tag-cell .tag-input:focus { border-color: #00e5ff; }
  .tag-cell .tag-input:hover:not(:focus) { border-color: #34445a; }

  .tag-cell .text-area {
    width: 100%;
    height: 120px;
    box-sizing: border-box;
    background: #050810;
    border: 1px solid #1e2836;
    border-radius: 2px;
    color: #dce6f2;
    font-family: inherit;
    font-size: 11px;
    line-height: 1.5;
    padding: 6px;
    resize: none;
    outline: none;
    letter-spacing: 0.01em;
    transition: border-color 0.1s ease;
  }
  .tag-cell .text-area:focus { border-color: #00e5ff; }
  .tag-cell .text-area:hover:not(:focus) { border-color: #34445a; }
  .tag-cell .text-area::placeholder {
    color: #3d4756;
    font-style: italic;
  }

  .tt-hist-popover {
    box-sizing: border-box;
    z-index: 100;
    background: #0b1018;
    border: 1px solid #223040;
    border-radius: 3px;
    box-shadow: 0 8px 24px rgba(0,0,0,0.65);
    padding: 6px;
    display: flex;
    flex-direction: column;
    gap: 6px;
    overflow-y: auto;
    overscroll-behavior: contain;
  }
  .tt-hist-popover::-webkit-scrollbar { width: 4px; }
  .tt-hist-popover::-webkit-scrollbar-thumb {
    background: #1e2836; border-radius: 2px;
  }

  .tt-hist-entry {
    display: block;
    width: 100%;
    box-sizing: border-box;
    padding: 6px 8px;
    border: 1px solid #223040;
    background: #0a0e14;
    color: #dce6f2;
    border-radius: 2px;
    cursor: pointer;
    font-family: inherit;
    font-size: 10px;
    text-align: left;
    transition: border-color 0.1s ease, background 0.1s ease;
    flex: 0 0 auto;
  }
  .tt-hist-entry:hover {
    border-color: #00e5ff;
    background: rgba(0,229,255,0.06);
    color: #b8ecff;
  }

  .tt-hist-preview {
    white-space: pre-wrap;
    word-break: break-word;
    line-height: 1.4;
    max-height: 80px;
    overflow: hidden;
  }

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
"""

TT_CSS = TAGGED_BASE_CSS + TT_SPECIFIC_CSS

TT_BODY = (
    '<div id="ttWarn" class="tagged-warn" hidden></div>'
    + tagged_button_rows("tt", content_noun="all text")
    + '<div id="ttGrid" class="tag-grid"></div>'
)