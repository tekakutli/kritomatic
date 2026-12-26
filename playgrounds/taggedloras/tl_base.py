"""CSS and panel body for the taggedloras playground.

Shared chrome from `pgruntime.css_tagged` / `pgruntime.html_tagged`.
Lora-specific: grid container, sections, wire rows, LoRA picker,
`.tl-lora-status`, `+ Add group`, history popover.
"""

from pgruntime.css_tagged  import TAGGED_BASE_CSS
from pgruntime.html_tagged import tagged_button_rows

TL_SPECIFIC_CSS = r"""
  .tl-lora-status {
    padding: 5px 10px;
    margin-bottom: 8px;
    border-radius: 2px;
    font-size: 10px;
    letter-spacing: 0.04em;
    border: 1px solid transparent;
    cursor: pointer;
    user-select: none;
    transition: border-color 0.1s ease, background 0.1s ease;
  }
  .tl-lora-status.ok {
    color: #00e5ff;
    border-color: rgba(0,229,255,0.30);
    background: rgba(0,229,255,0.04);
  }
  .tl-lora-status.ok:hover {
    border-color: rgba(0,229,255,0.55);
    background: rgba(0,229,255,0.08);
  }
  .tl-lora-status.bad {
    color: #d48590;
    border-color: rgba(212,133,144,0.40);
    background: rgba(212,133,144,0.05);
  }
  .tl-lora-status.bad:hover {
    border-color: rgba(212,133,144,0.70);
    background: rgba(212,133,144,0.10);
  }

  #tlGrid {
    display: flex;
    flex-direction: column;
    gap: 16px;
    margin-top: 12px;
  }

  .group-section {
    border: 1px solid #223040;
    border-radius: 4px;
    padding: 8px 10px 10px;
    background: #0b1018;
  }
  .group-section.group-unwired {
    border-style: dashed;
    border-color: #34445a;
    background: transparent;
  }

  .group-header {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 8px;
    padding-bottom: 6px;
    border-bottom: 1px solid #1e2836;
    flex-wrap: wrap;
  }

  .group-name {
    background: transparent;
    border: 1px solid transparent;
    color: #00e5ff;
    font-family: inherit;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.06em;
    padding: 3px 6px;
    border-radius: 2px;
    cursor: pointer;
    outline: none;
    transition: border-color 0.1s ease, background 0.1s ease;
  }
  .group-name:hover {
    border-color: #34445a;
    background: rgba(0,229,255,0.04);
  }

  .group-name-edit {
    background: #0a0e14;
    border: 1px solid #00e5ff;
    color: #00e5ff;
    font-family: inherit;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.06em;
    padding: 3px 6px;
    border-radius: 2px;
    outline: none;
    min-width: 120px;
  }

  .group-name-static {
    color: #7b8794;
    font-family: inherit;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.06em;
    padding: 3px 6px;
    font-style: italic;
  }

  .group-count {
    color: #5a6774;
    font-size: 10px;
    letter-spacing: 0.04em;
    white-space: nowrap;
  }

  .group-hint {
    color: #5a6774;
    font-size: 10px;
    font-style: italic;
    letter-spacing: 0.04em;
  }

  .group-add-btn {
    margin-left: auto;
    padding: 3px 10px;
    font-size: 9px;
    letter-spacing: 0.08em;
  }
  #ui .group-add-btn:hover {
    border-color: rgba(0,229,255,0.80);
    background: rgba(0,229,255,0.06);
    color: #b8ecff;
  }

  .group-slots {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
    gap: 12px;
  }

  .tag-cell.drag-over .text-area {
    border-color: rgba(0,229,255,0.55);
  }

  .wire-row {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }

  .tag-cell .drag-grip {
    flex: 0 0 auto;
    width: 14px;
    text-align: center;
    color: #5a6774;
    cursor: grab;
    font-size: 12px;
    line-height: 1;
    user-select: none;
  }
  .tag-cell .drag-grip:hover { color: #b8c4d2; }
  .tag-cell .drag-grip:active { cursor: grabbing; }

  .wire-label {
    flex: 0 0 auto;
    color: #5a6774;
    font-size: 9px;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    font-weight: 700;
  }

  .wire-select {
    flex: 1 1 auto;
    min-width: 0;
    background: #0a0e14;
    border: 1px solid #223040;
    color: #00e5ff;
    font-family: inherit;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.04em;
    padding: 3px 6px;
    border-radius: 2px;
    cursor: pointer;
    outline: none;
    transition: border-color 0.1s ease;
  }
  .wire-select:hover:not(:focus) { border-color: #34445a; }
  .wire-select:focus { border-color: #00e5ff; }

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

  .tl-lora-popover {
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
  .tl-lora-popover::-webkit-scrollbar { width: 4px; }
  .tl-lora-popover::-webkit-scrollbar-thumb {
    background: #1e2836; border-radius: 2px;
  }

  .tl-lora-filter {
    box-sizing: border-box;
    width: 100%;
    background: #0a0e14;
    border: 1px solid #223040;
    border-radius: 2px;
    color: #dce6f2;
    font-family: inherit;
    font-size: 11px;
    padding: 4px 8px;
    outline: none;
    flex: 0 0 auto;
    transition: border-color 0.1s ease;
  }
  .tl-lora-filter::placeholder {
    color: #5a6774;
    font-style: italic;
  }
  .tl-lora-filter:focus { border-color: #00e5ff; }

  .tl-lora-list {
    display: flex;
    flex-direction: column;
    gap: 3px;
    overflow-y: auto;
    min-height: 0;
    overscroll-behavior: contain;
  }
  .tl-lora-list::-webkit-scrollbar { width: 4px; }
  .tl-lora-list::-webkit-scrollbar-thumb {
    background: #1e2836; border-radius: 2px;
  }

  .tl-lora-entry {
    display: block;
    width: 100%;
    box-sizing: border-box;
    padding: 4px 8px;
    border: 1px solid #223040;
    background: #0a0e14;
    color: #dce6f2;
    border-radius: 2px;
    cursor: pointer;
    font-family: inherit;
    font-size: 10px;
    text-align: left;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    transition: border-color 0.1s ease, background 0.1s ease;
    flex: 0 0 auto;
  }
  .tl-lora-entry:hover {
    border-color: #00e5ff;
    background: rgba(0,229,255,0.08);
    color: #b8ecff;
  }

  .tl-lora-empty {
    padding: 8px;
    color: #5a6774;
    font-size: 10px;
    font-style: italic;
    text-align: center;
  }

  .tl-hist-popover {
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
  .tl-hist-popover::-webkit-scrollbar { width: 4px; }
  .tl-hist-popover::-webkit-scrollbar-thumb {
    background: #1e2836; border-radius: 2px;
  }

  .tl-hist-entry {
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
  .tl-hist-entry:hover {
    border-color: #00e5ff;
    background: rgba(0,229,255,0.06);
    color: #b8ecff;
  }

  .tl-hist-preview {
    white-space: pre-wrap;
    word-break: break-word;
    line-height: 1.4;
    max-height: 80px;
    overflow: hidden;
  }
"""

TL_CSS = TAGGED_BASE_CSS + TL_SPECIFIC_CSS

TL_BODY = (
    '<div id="tlWarn" class="tagged-warn" hidden></div>'
    + '<div id="tlLoraStatus" class="tl-lora-status"'
    + '     title="Click to refresh the LoRA list from ComfyUI.">'
    + '  LoRAs: loading…'
    + '</div>'
    + tagged_button_rows("tl", content_noun="all names")
    + '<div class="row" style="margin-bottom:8px;">'
    + '  <button id="tlAddGroupBtn" style="flex:1;"'
    + '          title="Create a new group (a new tag name) with one empty slot.">'
    + '    + Add group'
    + '  </button>'
    + '</div>'
    + '<div id="tlGrid"></div>'
)