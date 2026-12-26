"""CSS and panel body for the taggedimages playground.

Shared chrome (panel width, button rows, warn banner, `.tag-cell`
skeleton, row-actions) comes from `pgruntime.css_tagged` and
`pgruntime.html_tagged`.  Only image-specific CSS (thumbnail wrapper,
history popover, `+ Add slot` button) lives here.
"""

from pgruntime.css_tagged  import TAGGED_BASE_CSS
from pgruntime.html_tagged import tagged_button_rows

TG_SPECIFIC_CSS = r"""
  .tag-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
    gap: 12px;
    margin-top: 12px;
  }

  .tag-cell.missing {
    border-color: rgba(255, 100, 120, 0.55);
    box-shadow: 0 0 0 1px rgba(255, 100, 120, 0.20);
  }

  .tag-cell.drag-over .thumb-wrap {
    border-color: rgba(0,229,255,0.55);
  }
  .tag-cell.drag-over .thumb-wrap .placeholder {
    color: #00e5ff;
  }

  .tag-cell .thumb-wrap {
    position: relative;
    width: 100%;
    aspect-ratio: 1;
    background: #050810;
    border: 1px solid #1e2836;
    border-radius: 2px;
    display: flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
    transition: border-color 0.1s ease;
  }
  .tag-cell .thumb-wrap img {
    max-width: 100%;
    max-height: 100%;
    display: block;
    object-fit: contain;
    cursor: grab;
  }
  .tag-cell .thumb-wrap img:active { cursor: grabbing; }
  .tag-cell .thumb-wrap .placeholder {
    color: #3d4756;
    font-size: 10px;
    font-style: italic;
    text-align: center;
    padding: 8px;
    line-height: 1.5;
    transition: color 0.1s ease;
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
  }
  .tag-cell .tag-input:focus { border-color: #00e5ff; }
  .tag-cell .tag-input:hover:not(:focus) { border-color: #34445a; }

  .hist-popover {
    box-sizing: border-box;
    z-index: 100;
    background: #0b1018;
    border: 1px solid #223040;
    border-radius: 3px;
    box-shadow: 0 8px 24px rgba(0,0,0,0.65);
    padding: 6px;
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    overflow-y: auto;
    overscroll-behavior: contain;
  }
  .hist-popover::-webkit-scrollbar { width: 4px; }
  .hist-popover::-webkit-scrollbar-thumb {
    background: #1e2836; border-radius: 2px;
  }

  .hist-thumb {
    width: 56px;
    height: 56px;
    padding: 0;
    border: 1px solid #223040;
    background: #050810;
    border-radius: 2px;
    cursor: pointer;
    overflow: hidden;
    display: flex;
    align-items: center;
    justify-content: center;
    transition: border-color 0.1s ease;
    flex: 0 0 auto;
  }
  .hist-thumb:hover { border-color: #00e5ff; }
  .hist-thumb img {
    max-width: 100%;
    max-height: 100%;
    display: block;
    object-fit: contain;
  }
  .hist-thumb .placeholder {
    color: #5a6774;
    font-size: 9px;
    font-style: italic;
  }
  .hist-thumb.missing {
    opacity: 0.4;
    cursor: not-allowed;
  }
  .hist-thumb.missing:hover { border-color: #4a2830; }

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

TG_CSS = TAGGED_BASE_CSS + TG_SPECIFIC_CSS

TG_BODY = (
    '<div id="tgWarn" class="tagged-warn" hidden></div>'
    + tagged_button_rows("tg", content_noun="images")
    + '<div id="tgGrid" class="tag-grid"></div>'
)