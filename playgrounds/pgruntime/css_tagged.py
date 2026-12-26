"""pgruntime.css_tagged — shared CSS chrome for tagged playgrounds.

Covers panel width, collapse button, button-row chrome
(`.tagged-primary-actions`, `.tagged-file-actions`), the warn banner,
the `.tag-cell` skeleton, drag highlight, and the row-actions layout.

Playground-specific CSS (grid container, thumbnails, textareas,
history popovers, LoRA pickers, group sections, wire rows) stays in
each `*_base.py` and is appended after this constant.

Class-name prefixes were standardised to `.tagged-*` so one set of
rules covers all three playgrounds.  The old `.tg-`, `.tt-`, `.tl-`
prefixes are gone.
"""

TAGGED_BASE_CSS = r"""
  #ui {
    width: calc(100vw - 24px) !important;
    max-width: calc(100vw - 24px) !important;
    max-height: calc(100vh - 24px) !important;
  }
  #collapseBtn { display: none !important; }

  #ui .tagged-primary-actions button {
    border-color: rgba(0,229,255,0.55);
    color: #00e5ff;
    padding: 6px 12px;
    font-size: 11px;
    letter-spacing: 0.14em;
  }
  #ui .tagged-primary-actions button:hover:not(:disabled) {
    border-color: rgba(0,229,255,1.00);
    background: rgba(0,229,255,0.08);
    color: #b8ecff;
  }
  #ui .tagged-primary-actions button:active:not(:disabled) {
    background: rgba(0,229,255,0.14);
  }

  .tagged-file-actions {
    margin-top: 2px;
  }
  #ui .tagged-file-actions button {
    font-size: 9px;
    letter-spacing: 0.08em;
    color: #6d7a8a;
    border-color: #1e2836;
    padding: 3px 6px;
  }
  #ui .tagged-file-actions button:hover {
    color: #b8c4d2;
    border-color: #34445a;
    background: rgba(220,230,242,0.03);
  }

  .tagged-warn {
    color: #ffe600;
    font-size: 10px;
    padding: 6px 10px;
    border: 1px solid rgba(255, 230, 0, 0.40);
    border-radius: 2px;
    background: rgba(255, 230, 0, 0.06);
    margin-bottom: 8px;
    line-height: 1.5;
  }
  .tagged-warn[hidden] { display: none; }

  .tag-cell {
    display: flex;
    flex-direction: column;
    border: 1px solid #223040;
    border-radius: 3px;
    padding: 8px;
    background: #0e1622;
    gap: 6px;
    position: relative;
    min-width: 0;
    transition: border-color 0.1s ease, background 0.1s ease,
                box-shadow 0.1s ease, opacity 0.1s ease;
  }
  .tag-cell.drag-source { opacity: 0.45; }

  .tag-cell.drag-over {
    border-color: #00e5ff;
    background: rgba(0,229,255,0.06);
    box-shadow: 0 0 0 1px rgba(0,229,255,0.30);
  }

  .tag-cell .row-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    min-width: 0;
  }
  #ui .tag-cell .row-actions button {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    padding: 3px 6px;
    font-size: 9px;
    letter-spacing: 0.06em;
  }
  #ui .tag-cell .row-actions button[data-action="load"] {
    flex: 1 1 100%;
  }
  #ui .tag-cell .row-actions .hist-btn,
  #ui .tag-cell .row-actions button[data-action="clear"],
  #ui .tag-cell .row-actions button[data-action="add-lora"] {
    flex: 1 1 0;
  }
  #ui .tag-cell .row-actions .hist-btn:disabled,
  #ui .tag-cell .row-actions button[data-action="add-lora"]:disabled {
    opacity: 0.28;
    cursor: not-allowed;
  }
  #ui .tag-cell .row-actions button.del {
    flex: 0 0 auto;
    min-width: 22px;
    padding: 3px 0;
    color: #d48590;
    border-color: #4a2830;
  }
  #ui .tag-cell .row-actions button.del:hover {
    background: rgba(212,133,144,0.10);
    border-color: #7a3e4a;
    color: #e8a0a8;
  }
"""