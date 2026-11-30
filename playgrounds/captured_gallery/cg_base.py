"""captured_gallery CSS and HTML body.

Not a pgkit-shell page — no sidebar, no canvas.  Just a top bar with
a title and refresh button, an optional error banner, and a scrolling
grid container that stacks generation cards vertically.

Visual separation between generations comes from `.generation`, which
draws a bordered card with its own header (workflow, timestamp, short
id, capture count).  Each capture inside a generation is its own
small bordered tile with a thumbnail, dimension label, and Send /
Delete buttons that mirror the interceptor's own captured-grid
interface.

CSS variables mirror the interceptor / remote_panel palette so the
gallery feels like the same family of tool.  Uses flex column on the
body so the grid container gets `flex: 1 1 auto` and fills the
viewport below the top bar and (when visible) the error banner.
"""

CSS = r"""
  :root {
    --bg:        #0a0e14;
    --bg-panel:  #0b1018;
    --bg-card:   #0e1622;
    --border:    #1e2836;
    --border-2:  #223040;
    --border-3:  #34445a;
    --text:      #dce6f2;
    --text-dim:  #a8b5c4;
    --text-mute: #5a6774;
    --text-faint:#3d4756;
    --accent:    #00e5ff;
    --accent-2:  #b8ecff;
    --danger:    #d48590;
    --danger-b:  #ffb0bc;
    --danger-a:  #ff5a69;
    --warn:      #ffe600;
    --mono: 'JetBrains Mono', 'Fira Code', 'Consolas',
            'SF Mono', monospace;
  }

  * { box-sizing: border-box; }

  html, body {
    margin: 0; padding: 0; height: 100%; overflow: hidden;
    background: var(--bg); color: var(--text);
    font-family: var(--mono);
    font-size: 12px;
    font-variant-numeric: tabular-nums;
  }

  body {
    display: flex;
    flex-direction: column;
    height: 100vh;
  }

  #topbar {
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 10px 16px;
    background: var(--bg-panel);
    border-bottom: 1px solid var(--border);
    flex: 0 0 auto;
  }
  #topbar .title {
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.16em;
    text-transform: uppercase;
    color: var(--text);
    white-space: nowrap;
  }
  #topbar .spacer { flex: 1 1 auto; }
  #topbar button {
    padding: 5px 12px;
    cursor: pointer;
    border: 1px solid var(--border-2);
    background: transparent;
    color: var(--text-dim);
    border-radius: 2px;
    font-family: var(--mono);
    font-size: 10px;
    letter-spacing: 0.10em;
    text-transform: uppercase;
    font-weight: 700;
    transition: background 0.08s ease, border-color 0.08s ease;
  }
  #topbar button:hover {
    border-color: var(--border-3);
    color: var(--text);
    background: rgba(220,230,242,0.03);
  }

  #errorBanner {
    display: none;
    flex: 0 0 auto;
    padding: 8px 16px;
    background: rgba(212,133,144,0.08);
    border-bottom: 1px solid var(--danger);
    color: var(--danger-b);
    font-size: 11px;
    letter-spacing: 0.02em;
  }

  #gridContainer {
    flex: 1 1 auto;
    overflow-y: auto;
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 16px;
  }
  #gridContainer::-webkit-scrollbar { width: 10px; }
  #gridContainer::-webkit-scrollbar-track { background: transparent; }
  #gridContainer::-webkit-scrollbar-thumb {
    background: var(--border-3);
    border-radius: 5px;
  }
  #gridContainer .empty {
    padding: 60px 20px;
    text-align: center;
    color: var(--text-faint);
    font-style: italic;
    font-size: 12px;
    letter-spacing: 0.04em;
  }

  .generation {
    background: var(--bg-card);
    border: 1px solid var(--border-2);
    border-radius: 4px;
    padding: 14px 16px;
    box-shadow: 0 2px 8px rgba(0,0,0,0.35);
  }

  .generation-header {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 8px;
    padding-bottom: 10px;
    margin-bottom: 12px;
    border-bottom: 1px solid var(--border);
  }
  .generation-title {
    font-size: 12px;
    font-weight: 700;
    color: var(--accent);
    letter-spacing: 0.10em;
    text-transform: uppercase;
  }
  .generation-meta {
    font-size: 10px;
    color: var(--text-mute);
    font-variant-numeric: tabular-nums;
  }

  .capture-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
    gap: 12px;
  }

  .capture {
    display: flex;
    flex-direction: column;
    gap: 6px;
    border: 1px solid var(--border);
    border-radius: 3px;
    padding: 6px;
    background: rgba(220,230,242,0.015);
    transition: border-color 0.12s ease;
  }
  .capture:hover { border-color: var(--border-3); }

  .capture-imgwrap {
    aspect-ratio: 1 / 1;
    display: flex;
    align-items: center;
    justify-content: center;
    background: #050810;
    border-radius: 2px;
    overflow: hidden;
  }
  .capture-img {
    width: 100%;
    height: 100%;
    object-fit: contain;
    display: block;
    pointer-events: none;
  }

  .capture-label {
    font-size: 10px;
    color: var(--text-mute);
    text-align: center;
    font-variant-numeric: tabular-nums;
  }

  .capture-actions {
    display: flex;
    gap: 4px;
  }
  .capture-actions button {
    flex: 1 1 auto;
    padding: 3px 0;
    border: 1px solid var(--border-2);
    background: transparent;
    color: var(--text-dim);
    border-radius: 2px;
    font-family: var(--mono);
    font-size: 12px;
    font-weight: 700;
    line-height: 1;
    cursor: pointer;
    transition: background 0.08s ease, border-color 0.08s ease;
  }
  .capture-actions .btn-send {
    border-color: rgba(255,220,120,0.55);
    color: #ffe4b8;
  }
  .capture-actions .btn-send:hover:not(:disabled) {
    border-color: rgba(255,230,140,0.90);
    background: rgba(255,220,120,0.08);
    color: #fff2d8;
  }
  .capture-actions .btn-delete {
    border-color: rgba(255,105,125,0.55);
    color: var(--danger-b);
  }
  .capture-actions .btn-delete:hover:not(:disabled) {
    border-color: var(--danger-a);
    background: rgba(220,90,110,0.08);
    color: #ffd0d8;
  }
  .capture-actions button:disabled {
    opacity: 0.4;
    cursor: not-allowed;
  }

  #status {
    position: fixed;
    bottom: 12px;
    right: 16px;
    padding: 6px 12px;
    background: var(--bg-panel);
    border: 1px solid var(--border-2);
    border-radius: 3px;
    font-size: 10px;
    color: var(--text-mute);
    max-width: 60vw;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    box-shadow: 0 6px 28px rgba(0,0,0,0.65);
    z-index: 10;
  }
  #status.ok  { color: var(--accent); border-color: rgba(0,229,255,0.40); }
  #status.bad { color: var(--danger); border-color: rgba(212,133,144,0.50); }
"""


BODY = r"""
<div id="topbar">
  <div class="title">Captured Gallery</div>
  <div class="spacer"></div>
  <button id="refreshBtn">Refresh</button>
</div>
<div id="errorBanner"></div>
<div id="gridContainer"></div>
<div id="status">loading…</div>
"""