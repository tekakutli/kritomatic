# workbench/wb_base.py
"""
wb_base.py — the workbench's CSS and HTML structure.

WB_CSS styles the topbar (tab bar, +, ⚙), the iframe container, the
start popup, the transient error banner (bottom), and the new
hub-state banner (top).

HUB-STATE BANNER
================
`#wbHubBanner` sits above the tab row.  It is normally hidden
(`[hidden]`).  `wb_client.py` shows it when the hub enters a
non-connected state — see that file's HUB-STATE BANNER section for
the state machine.  Two visual variants:

    .wb-hub-banner.warning   amber — hub shutting down, or
                             reconnecting after an unexpected
                             disconnect.
    .wb-hub-banner.error     red — hub is not running at all; the
                             user must start a playground to bring
                             it back.

Both are non-dismissible (no × button) because the situation is
transient: either the user acts on it (starts a playground, which
also reloads the page to reconnect) or they close the workbench tab.
A dismissible banner would be one more piece of state to reconcile
with the underlying WS status.

The banner participates in the body's flex column layout, so showing
or hiding it pushes the tab row and iframe down cleanly — no
overlay, no z-index games.

TAB STRUCTURE — LABEL + CLOSE
=============================
Each tab is a `<div class="wb-tab">` containing two interactive
children:

    <span class="wb-tab-label">name</span>
    <button class="wb-tab-close">×</button>

The `<div>` wrapper replaces the old `<button class="wb-tab">` so
that the × can be a real `<button>` (button-inside-button is invalid
HTML and produces unpredictable focus/click behaviour across
browsers).  The label handles click-to-activate and Enter/Space for
keyboard accessibility.  The × handles close (which delegates to the
hub's kill flow — see wb_client.py's `wbCloseTab`).

The outer div carries the hover/active background and color
transitions so both children inherit the tab's visual state.  The
`.wb-tab-close` button stays semi-transparent (opacity 0.55) until
hovered so the × is discoverable without competing with the name for
attention.  On the active tab it inherits the accent colour; on
inactive tabs it's the same dim grey as the label.

START POPUP — FILTER + LIST
===========================
The `+` popup (`#wbStartPopup`, opened by `wbStartBtn`) contains a
filter input (`#wbStartPopup input.wb-start-filter`) followed by a
scrollable list (`.wb-start-list`) of playable playground names.
Typing narrows the list; ArrowUp/Down moves the keyboard-active row;
Enter starts the active playground.  See wb_client.py's
`wbOpenStartPopup` for the interaction logic.

The `.active` class on a `.wb-start-item` is the keyboard-active
row — the one Enter will pick.  It is stronger than `:hover` so
that when both apply (mouse over the keyboard-active row) the
"this is what Enter selects" signal still reads clearly.
"""

WB_CSS = """
  html, body {
    margin: 0; padding: 0; height: 100%; overflow: hidden;
    background: #0a0e14; color: #dce6f2;
    font-family: 'JetBrains Mono','Fira Code','Consolas','SF Mono',monospace;
    font-size: 11px;
  }
  body { display: flex; flex-direction: column; height: 100vh; }

  /* ---- Hub-state banner (top of page, above tab row) ----------- *
   * Normally hidden; wb_client.py toggles the [hidden] attribute.  *
   * See wb_base.py docstring, HUB-STATE BANNER.                    *
   * ------------------------------------------------------------- */
  #wbHubBanner {
    flex: 0 0 auto;
    padding: 8px 16px;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.04em;
    line-height: 1.5;
    text-align: center;
  }
  #wbHubBanner[hidden] { display: none; }
  #wbHubBanner.warning {
    background: #33280a;
    color: #ffd060;
    border-bottom: 1px solid #7a5f1a;
  }
  #wbHubBanner.error {
    background: #330a10;
    color: #ffb0b0;
    border-bottom: 1px solid #7a1a26;
  }

  #wbTabRow {
    display: flex;
    align-items: stretch;
    background: #0b1018;
    border-bottom: 1px solid #1e2836;
    position: relative;
    min-height: 34px;
    flex: 0 0 auto;
  }
  #wbTabBar {
    display: flex;
    flex: 1 1 auto;
    overflow-x: auto;
    overflow-y: hidden;
    white-space: nowrap;
  }
  #wbTabBar::-webkit-scrollbar { height: 4px; }
  #wbTabBar::-webkit-scrollbar-thumb { background: #1e2836; border-radius: 2px; }

  /* Tab container: label + close button.  No padding on the outer
     element — the label and the close button each own their own
     horizontal padding so their hit targets don't overlap. */
  .wb-tab {
    display: flex;
    align-items: center;
    margin: 0;
    border-right: 1px solid #1e2836;
    background: transparent;
    color: #7b8794;
    font-family: inherit;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 0.10em;
    text-transform: uppercase;
    flex: 0 0 auto;
    transition: color 0.08s ease, background 0.08s ease;
  }
  .wb-tab:hover { color: #dce6f2; background: rgba(220,230,242,0.03); }
  .wb-tab.active {
    color: #00e5ff; background: #0e1622;
    border-bottom: 2px solid #00e5ff; margin-bottom: -1px;
  }

  /* Label — the click target that activates the tab.  Padding is
     asymmetric (14px left, 8px right) to preserve the pre-close-button
     gap between the tab's left edge and the label text; the × picks
     up the remaining right-side padding. */
  .wb-tab-label {
    padding: 8px 8px 8px 14px;
    cursor: pointer;
    outline: none;
    user-select: none;
  }
  .wb-tab-label:focus-visible {
    outline: 1px solid rgba(0,229,255,0.55);
    outline-offset: -2px;
  }

  /* Close button — visually a ×, semantically a small danger button
     that kills the playground (via the hub).  Kept quiet by default
     so it doesn't visually dominate short tab labels; brightens to
     danger-red on hover so the destructive action is announced. */
  .wb-tab-close {
    padding: 8px 10px 8px 4px;
    border: 0;
    background: transparent;
    color: inherit;
    font-family: inherit;
    font-size: 14px;
    font-weight: 400;
    line-height: 1;
    letter-spacing: 0;
    text-transform: none;
    cursor: pointer;
    opacity: 0.55;
    transition: opacity 0.08s ease, color 0.08s ease;
  }
  .wb-tab-close:hover:not(:disabled) {
    opacity: 1;
    color: #ff5a69;
  }
  .wb-tab-close:disabled {
    opacity: 0.25;
    cursor: not-allowed;
  }

  .wb-start-btn {
    flex: 0 0 auto;
    padding: 0 16px;
    min-width: 44px;
    border: 0;
    border-left: 1px solid #1e2836;
    background: transparent;
    color: #00e5ff;
    font-family: inherit;
    font-size: 14px;
    font-weight: 700;
    cursor: pointer;
    transition: background 0.08s ease;
  }
  .wb-start-btn:hover:not(:disabled) { background: rgba(0,229,255,0.08); }
  .wb-start-btn:disabled { color: #3d4756; cursor: not-allowed; }

  /* The ⚙ button uses a slightly smaller glyph size than the + button
     so both read as peers rather than the gear dominating. */
  #wbManageBtn {
    font-size: 15px;
    padding: 0 14px;
  }

  #wbStartPopup {
    position: absolute;
    top: 100%;
    right: 0;
    min-width: 220px;
    background: #0b1018;
    border: 1px solid #223040;
    border-top: 0;
    border-radius: 0 0 3px 3px;
    box-shadow: 0 8px 24px rgba(0,0,0,0.65);
    padding: 0;
    z-index: 100;
  }
  #wbStartPopup[hidden] { display: none; }

  /* Filter input — narrows the list below by name.  A slightly
     lighter background than the popup body makes it read as a
     distinct "type here" area.  Focus is signalled by an accent
     bottom border rather than a default outline, matching the rest
     of the page's sub-100 ms paint-only transitions. */
  .wb-start-filter {
    box-sizing: border-box;
    display: block;
    width: 100%;
    padding: 8px 12px;
    border: 0;
    border-bottom: 1px solid #1e2836;
    background: #0e1622;
    color: #dce6f2;
    font-family: inherit;
    font-size: 11px;
    outline: none;
  }
  .wb-start-filter::placeholder {
    color: #5a6774;
    font-style: italic;
  }
  .wb-start-filter:focus {
    border-bottom-color: rgba(0,229,255,0.55);
  }

  /* Scrollable list.  Capped so a long catalog (or a very specific
     filter that still matches many names) does not push the popup
     past the viewport; anything beyond scrolls inside. */
  .wb-start-list {
    max-height: 240px;
    overflow-y: auto;
  }
  .wb-start-list::-webkit-scrollbar { width: 4px; }
  .wb-start-list::-webkit-scrollbar-thumb {
    background: #1e2836;
    border-radius: 2px;
  }

  .wb-start-item {
    display: block;
    width: 100%;
    padding: 6px 12px;
    border: 0;
    background: transparent;
    color: #dce6f2;
    text-align: left;
    font-family: inherit;
    font-size: 11px;
    cursor: pointer;
  }
  .wb-start-item:hover {
    background: rgba(0,229,255,0.08);
    color: #b8ecff;
  }
  /* Keyboard-active row — what Enter will pick.  Deliberately a
     stronger highlight than :hover so that, when the mouse happens
     to rest on the keyboard-active row, the "Enter selects this"
     signal still reads clearly.  See the module docstring,
     START POPUP — FILTER + LIST. */
  .wb-start-item.active,
  .wb-start-item.active:hover {
    background: rgba(0,229,255,0.16);
    color: #b8ecff;
  }

  .wb-start-empty {
    padding: 10px 12px;
    color: #5a6774;
    font-size: 10px;
    font-style: italic;
  }

  #wbFrameContainer {
    flex: 1 1 auto; position: relative; overflow: hidden;
    background: #0a0e14;
  }
  .wb-frame {
    position: absolute; inset: 0;
    width: 100%; height: 100%; border: 0;
  }

  /* ---- Empty state — shown when there are zero open tabs --------- *
   * See wb_client.py, wbUpdateEmptyState().  The element lives in  *
   * WB_BODY (below) with no `hidden` attribute, so it is visible   *
   * by default when the page loads; wbCreateTab / wbRemoveTab      *
   * toggle it as the tab count changes.                            *
   * -------------------------------------------------------------- */
  #wbEmptyState {
    position: absolute;
    inset: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 24px;
    pointer-events: none;
    user-select: none;
    overflow: hidden;
    padding: 20px;
  }
  #wbEmptyState[hidden] { display: none; }

  #wbEmptyState .wb-empty-word {
    font-family: 'JetBrains Mono', 'Fira Code', 'Consolas', 'SF Mono', monospace;
    font-weight: 700;
    font-size: clamp(16px, min(18vmin, 10vw), 280px);
    letter-spacing: 0.10em;
    text-transform: lowercase;
    color: rgba(0, 229, 255, 0.025);
    text-shadow:
      0 0 40px rgba(0, 229, 255, 0.04),
      0 0 100px rgba(0, 229, 255, 0.02),
      0 0 180px rgba(0, 229, 255, 0.01);
    white-space: nowrap;
    line-height: 1;
    /* Compensate for trailing letter-spacing so the word appears
       centered rather than shifted right by one letter-spacing. */
    padding-left: 0.10em;
  }

  #wbEmptyState .wb-empty-hint {
    font-family: 'JetBrains Mono', 'Fira Code', 'Consolas', 'SF Mono', monospace;
    font-size: 10px;
    letter-spacing: 0.18em;
    text-transform: uppercase;
    font-weight: 700;
    color: #3d4756;
    text-align: center;
    line-height: 1.6;
  }
  #wbEmptyState .wb-empty-hint .plus {
    color: #00e5ff;
    font-size: 13px;
    font-weight: 700;
  }

  .wb-banner {
    position: fixed;
    left: 50%;
    bottom: 24px;
    transform: translateX(-50%);
    background: #1a0a0e;
    color: #ffb0b0;
    border: 1px solid #d48590;
    border-radius: 3px;
    padding: 8px 16px;
    font-size: 11px;
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.2s;
    z-index: 200;
  }
  .wb-banner.visible { opacity: 1; pointer-events: auto; }
"""

WB_BODY = """
<div id="wbHubBanner" hidden></div>
<div id="wbTabRow">
  <div id="wbTabBar"></div>
  <button id="wbStartBtn" class="wb-start-btn"
          title="Start a playground and open it here"
          disabled>+</button>
  <button id="wbManageBtn" class="wb-start-btn"
          title="Manage playgrounds (running + available to start)">&#9881;</button>
  <div id="wbStartPopup" hidden></div>
</div>
<div id="wbFrameContainer">
  <div id="wbEmptyState">
    <div class="wb-empty-word">kritomatic</div>
    <div class="wb-empty-hint">no playgrounds open &mdash; press <span class="plus">+</span> to start one</div>
  </div>
</div>
<div id="wbBanner" class="wb-banner"></div>
"""
