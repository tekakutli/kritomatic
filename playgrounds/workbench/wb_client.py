# workbench/wb_client.py
WB_CLIENT_JS = r"""
/* workbench client — hub listener + iframe tab manager + catalog launcher.

   Runs at http://hub:8780/workbench/workbench.html (proxied from
   the workbench's own port by the hub).

   No role="remote" connections; each iframe's own
   pgkit/remote_client.js handles that with role="browser".  This
   page is purely a container.

   The hub WS is opened by the shared `createHubControl` factory from
   pgruntime/hub_control.py — same snippet used by the remote panel.
   This file wires its callbacks into the tab manager, the
   "+ Start & Open" popup, and the hub-state banner.

   THE ⚙ BUTTON — SHARED MANAGE MODAL
   ==================================
   The ⚙ button in the tab row opens the same "Manage playgrounds"
   modal that the remote panel exposes.  The modal's DOM, CSS, and
   rendering logic live in pgruntime/hub_manage_ui.py
   (createHubManageUI).  This file constructs one instance, wires
   the ⚙ button to `_hubManageModal.open()`, and refreshes the modal
   whenever `playgrounds` changes — but only while the modal is
   visible (see OPTIMIZATIONS below).

   HUB-STATE BANNER
   ================
   `_wb.hubState` is a four-valued enum driving the top-of-page
   banner (`#wbHubBanner`, styled in wb_base.py):

       "connected"      — banner hidden.  Normal running state.
       "shutting_down"  — hub acknowledged shutdown; playgrounds
                          are being told to exit.  Amber banner.
                          Set from `onShutdownAck`.
       "reconnecting"   — the WS dropped and we're trying to
                          re-establish.  Amber banner.  Entered
                          from `onDisconnected` (any cause other
                          than our own shutdown_ack) or from
                          `onError` when the socket is already
                          known to be closed.  Cleared immediately
                          by `onConnected`.
       "offline"        — hub is gone and reconnect is not
                          succeeding.  Red banner, call-to-action
                          text.  Entered two ways:

                            (a) from "shutting_down" after the
                                hub's own 0.5 s exit window (3 s
                                here for margin), OR
                            (b) from "reconnecting" after 8 s
                                without a successful reconnect.

                          Path (b) is the "killed from shell" case:
                          no shutdown_ack was received, so we start
                          in "reconnecting", then the 8 s timer
                          fires and we escalate to "offline".  The
                          user finally sees a clear red "hub is
                          not running" message instead of an amber
                          "reconnecting…" that never resolves.

   The banner is never dismissible.  The situations it reports are
   transient by design — either the user starts a playground (which
   brings a new hub up; see RECOVERY) or they close the workbench
   tab.

   RECOVERY — why starting a playground reloads the page
   ====================================================
   After a clean hub shutdown, `createHubControl` sets
   `state.shuttingDown = true` and stops reconnecting.  This is
   correct for the remote_panel (the panel and the hub are both
   about to disappear) but wrong for the workbench (the workbench
   process survives; the user can bring a new hub back up by
   starting a playground).

   Clicking + → picking a name POSTs `/start`, which spawns the
   playground subprocess.  That subprocess's own `hub_client`
   detects the dead hub and spawns a fresh one.  But the
   workbench's WS is dead and won't retry — hub_control made its
   "no more reconnects" decision already.

   Rather than change hub_control's contract for the workbench (which
   would need a new opt-in option and complicate the shutdown-
   semantics story across three consumers), `wbStartAndOpen`
   shortcuts: if `_wb.hubState !== "connected"` when a start
   succeeds, schedule `location.reload()` after 3 s — long enough
   for the new playground to spawn the hub and register, short
   enough to feel responsive.  The reloaded page's fresh WS connects
   to the new hub, `onConnected` fires, `playgrounds` broadcast
   arrives, tabs appear.

   During the reload window, `_wbShowBanner` (the existing bottom
   transient banner) shows "Started <name> — bringing hub back
   up…".  If the hub never comes up, the reloaded page shows the
   banner again, and the user can try a different playground or
   check the terminal for errors.

   START & OPEN — TWO LAYERS
   =========================
   The catalog of *available* playgrounds lives on the workbench's
   own HTTP server at POST /catalog, not in the hub's `playgrounds`
   broadcast.  Reason: `playgrounds` only reflects what is
   currently registered.  If the user is running playgrounds
   individually (`python outpaint/outpaint_playground.py`) — the
   common case — there is no launcher registration, so
   `launcher.available` is empty and the "+" button has nothing to
   offer.  `/catalog` is served by the workbench itself via
   `pkgutil.iter_modules` over `playgrounds/`, so it always lists
   every playground that can be started.

   Clicking a name in the "+" popup POSTs to `/start`, which spawns
   `python <entry>` as a subprocess, detached (`start_new_session`).
   The subprocess registers with the hub independently, the hub
   broadcasts a new `playgrounds` event, and this page's tab
   manager picks it up — no further action from wbStartAndOpen
   beyond waiting for the broadcast to arrive.

   The hub's `playgrounds` list is still used to filter the catalog
   down to *not-yet-running* names, and to detect that a just-
   spawned subprocess has finished registering.

   START POPUP — FILTER + KEYBOARD
   ================================
   `wbOpenStartPopup` builds a filter input (`.wb-start-filter`) on
   top of a scrollable list (`.wb-start-list`) of clickable
   `.wb-start-item` buttons.  Typing in the input narrows the list
   (case-insensitive substring match against each playground name);
   ArrowUp/ArrowDown moves the "active" row (class `.active`) up
   and down the narrowed list; Enter starts the active row.  The
   input is auto-focused when the popup opens, so keyboard-only
   users can type a fragment and press Enter without touching the
   mouse.

   Mouse hover on a row also updates the active index, so there is
   always at most one highlight visible — the "this is what Enter
   selects" row — regardless of whether the user is driving with
   the keyboard or the mouse.  A click on a row is still a direct
   "start this" action, same as before.

   THE `+` BUTTON IS NOT GATED ON HUB CONNECTIVITY
   ================================================
   The `/start` route is served by the workbench's own HTTP server —
   it does not touch the hub.  Spawning a playground succeeds with
   the hub down; the newly-started playground's own hub_client will
   spawn the hub if needed.  When the hub comes up, this page's
   `onConnected` fires, `playgrounds` broadcast arrives, and the
   tab appears.

   Gating the `+` button on `hubCtrl.isConnected()` used to make the
   button dead for the first 1–3 seconds of every fresh session
   (hub has to spawn).  That looked like the workbench "not being
   ready".  Removed: the button is always clickable.  If the user
   clicks it while the hub is still down, `wbStartAndOpen` spawns
   the subprocess normally and its 20 s poll window is enough for
   the hub to come up and broadcast the registration.

   PER-TAB CLOSE BUTTON
   ====================
   Each tab carries a × button.  Clicking it does exactly what the
   Manage modal's Kill button does: `hubCtrl.killPlayground(name,
   false)`.  The hub sends a cooperative `shutdown` to the
   playground, the playground's hub_client replies `shutdown_ack`
   and then `os._exit(0)`, the WS drops, the hub deregisters and
   broadcasts a new `playgrounds` event, and `wbSyncTabs` calls
   `wbRemoveTab` on this playground.

   GROUP GUARD
   ===========
   Playgrounds spawned by the workbench `+` button are standalone:
   their own `main()` registers with the hub with `group=None`.  For
   those, × closes with a single click and no dialog.

   Playgrounds started some other way (typically `python
   run_all.py`) are in a named group, and killing any member of a
   group kills the whole launcher process — every sibling dies too.
   For those, `wbCloseTab` prompts `confirm()` first.

   POLL INTERVAL — WHY 80 MS
   =========================
   See the module docstring, RECOVERY / wbStartAndOpen.  Unchanged.

   STARTUP PLAYGROUNDS (--auto-open)
   =================================
   workbench_playground.py's `--auto-open` flag reads
   `startup_playgrounds.txt` (next to the workbench files) and
   embeds the listed names in the served HTML as
   `window.__wbStartupPlaygrounds`.  On load, `start()` hands the
   list to `wbProcessStartupPlaygrounds`, which waits briefly for
   the hub WS to connect and then calls the same `wbStartAndOpen`
   the + button uses for each name, in file order.  Idempotent for
   already-running names, so page reloads converge to the same set
   of tabs.  See that function for the details.

   EMPTY STATE
   ===========
   When there are zero open tabs the `#wbFrameContainer` region
   would otherwise be blank.  `#wbEmptyState` (defined in wb_base.py
   WB_BODY, styled in WB_CSS) renders a large, faint "kritomatic"
   word plus a hint line over that region.  It is visible by default
   (no `hidden` attribute in the markup), so it appears immediately
   on first paint before the hub even connects — which is the case
   the empty state is for.

   `wbUpdateEmptyState()` toggles its `hidden` attribute based on
   `_wb.tabs.size`.  It is called from `wbCreateTab` and
   `wbRemoveTab` — the only two places the tab count changes — so
   the empty state stays in sync with the actual tab set without a
   separate broadcast hook or a per-broadcast recompute.

   OPTIMIZATIONS
   =============
   Five changes, all behaviour-preserving.  They target the hot
   paths that fire on every hub `playgrounds` broadcast — which the
   hub sends on every registration, deregistration, kill result,
   and launcher result — and on every tab click.

     · `_hubManageModal.render()` is only called when the modal is
       actually visible (`#hubManageModal[hidden]` is false).  The
       shared render() tears down and rebuilds its entire DOM tree
       on every call: `innerHTML = ""` on the list container,
       fresh createElement() for each row, style strings on each
       button.  For a session with 10 running playgrounds and a
       handful of launchers, that's ~50 DOM nodes destroyed and
       recreated per broadcast.  When the modal is closed this is
       entirely invisible.  `_hubManageModal.open()` calls
       `render()` itself, so opening always sees fresh data — the
       gate only removes *background* rebuilds.  Gated at both
       workbench call sites (`onPlaygrounds`, `onDisconnected`).

     · `wbRenderHubState()` skips the DOM writes when
       `_wb.hubState` matches `_lastRenderedHubState`.  Called from
       `onConnected`, `onDisconnected`, `onShutdownAck`, and two
       setTimeout timers; every call rewrites `el.hidden`,
       `el.className`, `el.textContent`.  Most calls come from
       repeat broadcasts that didn't change state.

     · `wbRefreshStartButton()` writes `btn.title` only when the
       computed title actually differs from the current one.
       Called on every broadcast; the title string only changes on
       hubState transitions.

     · `wbActivateTab()` is O(1): it toggles only the previously
       active tab and the new one, instead of iterating every tab
       and re-writing `style.display` on tabs that are already
       "none".  Also early-returns when the target tab is already
       active — a common case for rapid tab clicks and for
       `hashchange` events that re-fire on the current tab.

     · `wbRefreshCatalog()` gains a 5 s TTL cache, so rapid
       open → close → open on the `+` popup does not refetch
       `/catalog`.  Real catalog changes (adding or removing a
       playground package on disk) are rare enough that 5 s of
       staleness is imperceptible.

   No CSS changes were made: iframes are already isolated layout
   contexts, the only transitions are sub-100 ms on paint-only
   properties, and there is no continuous animation to hint with
   `will-change`.  `contain:` / `content-visibility:` would be
   no-ops on iframes and marginal elsewhere. */

const _wb = {
  playgrounds: [],       // populated from onPlaygrounds
  tabs:        new Map(),   // name -> { tabEl, iframeEl, url }
  activeTab:   null,
  catalog:     [],       // populated from POST /catalog
  /* See the module docstring, HUB-STATE BANNER, for the state
     machine.  Values: "connected" | "shutting_down" | "offline"
     | "reconnecting". */
  hubState:    "connected",
};

/* How long we tolerate "reconnecting" before treating the hub as
   truly offline.  See HUB-STATE BANNER, path (b): the kill-from-
   shell case.  Short enough to feel responsive (8 s), long enough
   to ride out a transient reconnect failure on a healthy hub. */
const RECONNECT_OFFLINE_TIMEOUT_MS = 8000;

/* Timer handle for the reconnect→offline escalation.  Cleared on
   every successful `onConnected` and on `onShutdownAck` (which has
   its own shutdown→offline timer). */
let _reconnectTimeoutId = null;

/* Handle to the shared Manage-playgrounds modal.  Populated in the
   install IIFE at the bottom; declared here so `onPlaygrounds` can
   safely call `.render()` even before the IIFE runs. */
let _hubManageModal = null;

/* See the module docstring, OPTIMIZATIONS:
     · _lastRenderedHubState — last value of _wb.hubState that
       actually reached the DOM.  wbRenderHubState() early-returns
       when the two match.
     · _lastCatalogFetchMs — wall-clock ms of the last successful
       /catalog fetch.  wbRefreshCatalog() skips the fetch if it
       completed within CATALOG_TTL_MS. */
let _lastRenderedHubState = null;
let _lastCatalogFetchMs   = 0;

/* 5 s TTL — long enough to make open → close → open a no-op, short
   enough that a package added on disk gets picked up on the next
   popup open in ordinary usage.  See wbRefreshCatalog(). */
const CATALOG_TTL_MS = 5000;

/* ============ HUB-STATE BANNER ============ */

function wbRenderHubState() {
  const el = document.getElementById("wbHubBanner");
  if (!el) return;

  /* Skip if the state hasn't changed since the last render.  See
     the module docstring, OPTIMIZATIONS.  This is the very common
     case: onConnected fires with "connected" on every reconnect
     attempt, onPlaygrounds fires on every broadcast, and neither
     changes the banner from what it already shows. */
  if (_wb.hubState === _lastRenderedHubState) return;
  _lastRenderedHubState = _wb.hubState;

  if (_wb.hubState === "connected") {
    el.hidden = true;
    el.className = "wb-hub-banner";
    el.textContent = "";
    return;
  }

  el.hidden = false;
  if (_wb.hubState === "shutting_down") {
    el.className = "wb-hub-banner warning";
    el.textContent =
      "\u26a0 Hub is shutting down.  Start a playground with + to "
      + "bring a new hub up; this page will reload automatically.";
  } else if (_wb.hubState === "offline") {
    el.className = "wb-hub-banner error";
    el.textContent =
      "\u26a0 Hub is not running.  Start a playground with + to "
      + "bring it back up; this page will reload automatically.";
  } else if (_wb.hubState === "reconnecting") {
    el.className = "wb-hub-banner warning";
    el.textContent =
      "\u26a0 Hub disconnected \u2014 attempting to reconnect\u2026";
  }
}

/* ============ HUB CONTROL ============ */

const hubCtrl = createHubControl({
  onPlaygrounds: function (list) {
    _wb.playgrounds = list;
    wbSyncTabs();
    wbRefreshStartButton();
    /* Only re-render the manage modal when it's visible.  See the
       module docstring, OPTIMIZATIONS — _hubManageModal.render()
       rebuilds the entire modal DOM tree on every call, and
       `playgrounds` fires on every hub event.  `open()` calls
       `render()` itself, so opening always sees fresh data. */
    const modal = document.getElementById("hubManageModal");
    if (_hubManageModal && modal && !modal.hidden) {
      _hubManageModal.render();
    }
  },
  onConnected: function () {
    wbRefreshStartButton();
    if (_reconnectTimeoutId) {
      clearTimeout(_reconnectTimeoutId);
      _reconnectTimeoutId = null;
    }
    _wb.hubState = "connected";
    wbRenderHubState();
  },
  onDisconnected: function () {
    _wb.playgrounds = [];
    wbRefreshStartButton();
    const pop = document.getElementById("wbStartPopup");
    if (pop) pop.hidden = true;
    const modal = document.getElementById("hubManageModal");
    if (_hubManageModal && modal && !modal.hidden) {
      _hubManageModal.render();
    }
    /* If we are already in "shutting_down", this is the expected
       transition (our own shutdown_ack caused the close).  Don't
       downgrade to "reconnecting" — the hub is not coming back on
       its own.  The scheduled transition to "offline" (from the
       shutdown_ack handler) will fire instead. */
    if (_wb.hubState !== "shutting_down") {
      _wb.hubState = "reconnecting";
      wbRenderHubState();
      try {
        console.warn("[wb hub] disconnected, attempting to reconnect\u2026");
      } catch (_) {}
      if (_reconnectTimeoutId) {
        clearTimeout(_reconnectTimeoutId);
      }
      _reconnectTimeoutId = setTimeout(function () {
        _reconnectTimeoutId = null;
        if (_wb.hubState === "reconnecting") {
          _wb.hubState = "offline";
          wbRenderHubState();
          try {
            console.error(
              "[wb hub] reconnect failed for "
              + RECONNECT_OFFLINE_TIMEOUT_MS
              + "ms; hub is offline"
            );
          } catch (_) {}
        }
      }, RECONNECT_OFFLINE_TIMEOUT_MS);
    }
  },
  onShutdownAck: function () {
    if (_reconnectTimeoutId) {
      clearTimeout(_reconnectTimeoutId);
      _reconnectTimeoutId = null;
    }
    _wb.hubState = "shutting_down";
    wbRenderHubState();
    /* The hub's _shutdown_hub has a 0.5 s notify-then-exit window
       (see pgkit/hub.py).  3 s gives it margin on a loaded machine;
       if the hub is already gone by then the transition is just
       cosmetic. */
    setTimeout(function () {
      if (_wb.hubState === "shutting_down") {
        _wb.hubState = "offline";
        wbRenderHubState();
      }
    }, 3000);
  },
  onError: function (msg) {
    try { console.error("[wb hub]", msg); } catch (_) {}
    /* Defensive: some browsers/firewalls emit `error` and then take
       several seconds to emit the matching `close`.  If the socket
       is already known dead, don't wait for `close` to flip the
       state — the user is staring at a stale UI right now.  This
       also catches the case where `close` never fires at all (rare
       but documented for some proxy-mediated WebSocket stacks). */
    if (!hubCtrl.isConnected() && _wb.hubState === "connected") {
      _wb.hubState = "reconnecting";
      wbRenderHubState();
      if (_reconnectTimeoutId) clearTimeout(_reconnectTimeoutId);
      _reconnectTimeoutId = setTimeout(function () {
        _reconnectTimeoutId = null;
        if (_wb.hubState === "reconnecting") {
          _wb.hubState = "offline";
          wbRenderHubState();
        }
      }, RECONNECT_OFFLINE_TIMEOUT_MS);
    }
  },
});

/* ============ TAB LIFECYCLE ============ */

function wbSyncTabs() {
  const base = hubCtrl.hubHttpBase();
  if (!base) return;

  const active = new Set();
  for (const p of _wb.playgrounds) {
    if (p.role !== "playground") continue;
    active.add(p.name);
    if (!_wb.tabs.has(p.name)) wbCreateTab(p, base);
  }
  for (const name of Array.from(_wb.tabs.keys())) {
    if (!active.has(name)) wbRemoveTab(name);
  }

  /* Activate the hash-named tab, creating it if a matching
     playground is now registered but has no tab yet.  This is what
     allows remote_panel's "Open in workbench" link (hash only) to
     deliver a playground into an already-open workbench without a
     reload — the hash fires, wbSyncTabs runs, and if the tab did
     not exist yet we create it here. */
  const hashName = (location.hash || "").slice(1);
  if (hashName && wbActivateOrCreateTab(hashName)) return;

  if (!_wb.activeTab && _wb.tabs.size > 0) {
    wbActivateTab(Array.from(_wb.tabs.keys()).sort()[0]);
  }
}

function wbActivateOrCreateTab(name) {
  if (!name) return false;
  if (_wb.tabs.has(name)) {
    if (_wb.activeTab !== name) wbActivateTab(name);
    return true;
  }
  const base = hubCtrl.hubHttpBase();
  if (!base) return false;
  const pg = _wb.playgrounds.find(
    p => p.name === name && p.role === "playground"
  );
  if (!pg) return false;
  wbCreateTab(pg, base);
  wbActivateTab(name);
  return true;
}

function wbCreateTab(pg, base) {
  const name = pg.name;
  const html = pg.html_file || (name + "_playground.html");
  const url = base + "/" + name + "/" + html;

  const tabEl = document.createElement("div");
  tabEl.className = "wb-tab";
  tabEl.dataset.name = name;
  tabEl.title = url;

  const labelEl = document.createElement("span");
  labelEl.className = "wb-tab-label";
  labelEl.textContent = name;
  labelEl.setAttribute("role", "button");
  labelEl.setAttribute("tabindex", "0");
  labelEl.addEventListener("click", () => wbActivateTab(name));
  labelEl.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" || ev.key === " ") {
      ev.preventDefault();
      wbActivateTab(name);
    }
  });
  tabEl.appendChild(labelEl);

  const closeEl = document.createElement("button");
  closeEl.type = "button";
  closeEl.className = "wb-tab-close";
  closeEl.textContent = "\u00d7";
  closeEl.title = pg.group
    ? "Close " + name + " (kills its whole group)"
    : "Close " + name;
  closeEl.addEventListener("click", (ev) => {
    ev.stopPropagation();
    wbCloseTab(name, closeEl);
  });
  tabEl.appendChild(closeEl);

  const iframeEl = document.createElement("iframe");
  iframeEl.className = "wb-frame";
  iframeEl.src = url;
  iframeEl.style.display = "none";
  iframeEl.dataset.name = name;

  document.getElementById("wbTabBar").appendChild(tabEl);
  document.getElementById("wbFrameContainer").appendChild(iframeEl);

  _wb.tabs.set(name, { tabEl, iframeEl, url });

  if ((location.hash || "").slice(1) === name) wbActivateTab(name);

  wbUpdateEmptyState();
}

function wbRemoveTab(name) {
  const t = _wb.tabs.get(name);
  if (!t) return;
  try { t.iframeEl.src = "about:blank"; } catch (e) {}
  try { t.iframeEl.remove(); } catch (e) {}
  try { t.tabEl.remove(); } catch (e) {}
  _wb.tabs.delete(name);
  if (_wb.activeTab === name) {
    _wb.activeTab = null;
    if (_wb.tabs.size > 0) {
      wbActivateTab(Array.from(_wb.tabs.keys()).sort()[0]);
    }
  }

  wbUpdateEmptyState();
}

/* ============ EMPTY STATE ============ */

/* Shown inside #wbFrameContainer when there are zero open tabs.
   The #wbEmptyState element lives in the HTML (WB_BODY, wb_base.py)
   and is visible by default.  wbCreateTab and wbRemoveTab call this
   after every tab mutation so the empty state stays in sync with
   _wb.tabs.size without a separate broadcast hook. */
function wbUpdateEmptyState() {
  const el = document.getElementById("wbEmptyState");
  if (!el) return;
  el.hidden = _wb.tabs.size > 0;
}

/* Activate a tab.  See the module docstring, OPTIMIZATIONS: this
   is O(1) — it toggles only the previously active tab and the new
   one, instead of iterating every tab and re-writing style.display
   on tabs that are already "none".  The early return when the
   target is already active is a common case (rapid tab clicks, a
   hashchange that fires on the current tab). */
function wbActivateTab(name) {
  if (!_wb.tabs.has(name)) return;
  if (_wb.activeTab === name) return;

  const prev = _wb.activeTab;
  if (prev && _wb.tabs.has(prev)) {
    const p = _wb.tabs.get(prev);
    p.tabEl.classList.remove("active");
    p.iframeEl.style.display = "none";
  }

  const t = _wb.tabs.get(name);
  t.tabEl.classList.add("active");
  t.iframeEl.style.display = "block";

  _wb.activeTab = name;
  try { history.replaceState(null, "", "#" + name); } catch (e) {}
}

window.addEventListener("hashchange", () => {
  const name = (location.hash || "").slice(1);
  wbActivateOrCreateTab(name);
});

/* ============ TAB CLOSE (per-tab ×) ============ */

async function wbCloseTab(name, closeEl) {
  const pg = hubCtrl.findPlayground(name);
  if (!pg) {
    return;
  }

  if (pg.group) {
    if (!confirm(
      "Close " + name + "?\n\n"
      + "This playground is in group '" + pg.group + "'.  Closing it "
      + "shuts down every playground in that group."
    )) {
      return;
    }
  }

  if (closeEl) closeEl.disabled = true;

  let res;
  try {
    res = await hubCtrl.killPlayground(name, false);
  } catch (e) {
    res = { success: false, message: String(e) };
  }

  if (!res || !res.success) {
    if (closeEl) closeEl.disabled = false;
    _wbShowBanner(
      "Close " + name + " failed: "
      + ((res && res.message) || "unknown")
    );
    return;
  }
}

/* ============ BANNER (transient error reporting, bottom) ============ */

function _wbShowBanner(text, cls) {
  const banner = document.getElementById("wbBanner");
  if (!banner) return;
  banner.textContent = text;
  banner.className = "wb-banner visible" + (cls ? " " + cls : "");
  setTimeout(() => banner.classList.remove("visible"), 6000);
}

/* ============ START & OPEN ============ */

/* Fetch the catalog with a 5 s TTL.  See the module docstring,
   OPTIMIZATIONS.  A second open of the "+" popup within 5 s of the
   first is a no-op — no HTTP round-trip, no `pkgutil.iter_modules`
   walk on the workbench's own server.  Failures do NOT update the
   timestamp, so a failed fetch is retried on the next open. */
async function wbRefreshCatalog() {
  const now = Date.now();
  if (_lastCatalogFetchMs
      && (now - _lastCatalogFetchMs) < CATALOG_TTL_MS) {
    return;
  }
  try {
    const res = await fetch("./catalog", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    if (!res.ok) return;
    const data = await res.json();
    if (data && data.success) {
      _wb.catalog = data.playgrounds || [];
      _lastCatalogFetchMs = Date.now();
    }
  } catch (e) {
    try { console.error("[wb catalog]", e); } catch (_) {}
  }
}

function wbAvailableNames() {
  const running = new Set();
  for (const p of _wb.playgrounds) {
    if (p.role === "playground") running.add(p.name);
  }
  const out = [];
  for (const d of _wb.catalog) {
    if (!running.has(d.name)) out.push(d.name);
  }
  return out.sort();
}

/* Called on every broadcast and every hubState transition; the
   title write is skipped unless the computed title actually differs
   from the current one.  See the module docstring, OPTIMIZATIONS. */
function wbRefreshStartButton() {
  const btn = document.getElementById("wbStartBtn");
  if (!btn) return;
  btn.disabled = false;
  let title;
  if (_wb.hubState === "connected") {
    title = "Start a playground and open it here";
  } else if (_wb.hubState === "shutting_down") {
    title = "Start a playground \u2014 this will spawn a new hub";
  } else {
    title = "Start a playground \u2014 this will bring the hub back up";
  }
  if (btn.title !== title) btn.title = title;
}

/* Start popup: filter input + narrowed list.

   Builds a `.wb-start-filter` text input on top of a
   `.wb-start-list` container.  The list is populated from
   `wbAvailableNames()` at open time (the catalog does not change
   while the popup is up — see the module docstring, START POPUP —
   FILTER + KEYBOARD).

   Interaction state, captured in the closure:

     · `allNames`     — the unfiltered name list at open time.
     · `visibleNames` — the subset that matches the current filter.
     · `activeIdx`    — index into `visibleNames` of the row Enter
                        will pick.  Initialised to 0 so a popup with
                        one obvious match can be committed with a
                        single Enter, and re-set to 0 on every
                        filter change so the top match is always
                        pre-selected.
     · `rowEls`       — parallel array of the <button> elements in
                        `visibleNames` order, for O(1) highlight
                        updates and scroll-into-view.

   The `pop` keydown handler is removed by `dismiss()` so a second
   open does not stack a stale listener (which would have closed
   over the previous invocation's `rowEls`, `visibleNames`, etc. —
   a subtle bug that showed up in an earlier iteration of this
   popup). */
async function wbOpenStartPopup() {
  const pop = document.getElementById("wbStartPopup");
  if (!pop) return;
  if (!pop.hidden) { pop.hidden = true; return; }

  pop.innerHTML = "";
  const loading = document.createElement("div");
  loading.className = "wb-start-empty";
  loading.textContent = "Loading\u2026";
  pop.appendChild(loading);
  pop.hidden = false;

  await wbRefreshCatalog();

  pop.innerHTML = "";

  const inputEl = document.createElement("input");
  inputEl.type = "text";
  inputEl.className = "wb-start-filter";
  inputEl.placeholder = "Filter playgrounds\u2026";
  inputEl.autocomplete = "off";
  inputEl.spellcheck = false;
  pop.appendChild(inputEl);

  const listEl = document.createElement("div");
  listEl.className = "wb-start-list";
  pop.appendChild(listEl);

  const allNames = wbAvailableNames();
  let visibleNames = allNames.slice();
  let activeIdx = -1;
  let rowEls = [];

  function renderList() {
    listEl.innerHTML = "";
    rowEls = [];
    if (visibleNames.length === 0) {
      const empty = document.createElement("div");
      empty.className = "wb-start-empty";
      if (allNames.length === 0) {
        empty.textContent = hubCtrl.isConnected()
          ? "No playgrounds available to start."
          : "Hub not connected \u2014 no playgrounds to start.";
      } else {
        empty.textContent = "No matches.";
      }
      listEl.appendChild(empty);
      activeIdx = -1;
      return;
    }
    if (activeIdx < 0) activeIdx = 0;
    if (activeIdx >= visibleNames.length) {
      activeIdx = visibleNames.length - 1;
    }
    for (let i = 0; i < visibleNames.length; i++) {
      const name = visibleNames[i];
      const row = document.createElement("button");
      row.className = "wb-start-item";
      row.type = "button";
      row.textContent = name;
      row.title = "Start " + name + " and open it in the workbench.";
      row.addEventListener("click", () => {
        dismiss();
        wbStartAndOpen(name);
      });
      /* Sync the keyboard-active row to whatever the mouse is over,
         so there is never more than one highlight visible.  See
         the module docstring, START POPUP — FILTER + KEYBOARD. */
      row.addEventListener("mouseenter", () => {
        if (activeIdx === i) return;
        activeIdx = i;
        updateActiveRow();
      });
      listEl.appendChild(row);
      rowEls.push(row);
    }
    updateActiveRow();
  }

  function updateActiveRow() {
    for (let i = 0; i < rowEls.length; i++) {
      if (i === activeIdx) rowEls[i].classList.add("active");
      else rowEls[i].classList.remove("active");
    }
    if (activeIdx >= 0 && rowEls[activeIdx]) {
      rowEls[activeIdx].scrollIntoView({ block: "nearest" });
    }
  }

  function applyFilter() {
    const q = inputEl.value.trim().toLowerCase();
    if (!q) visibleNames = allNames.slice();
    else visibleNames = allNames.filter(
      (n) => n.toLowerCase().indexOf(q) !== -1
    );
    activeIdx = visibleNames.length > 0 ? 0 : -1;
    renderList();
  }

  function chooseActive() {
    if (activeIdx < 0 || activeIdx >= visibleNames.length) return;
    const name = visibleNames[activeIdx];
    dismiss();
    wbStartAndOpen(name);
  }

  function dismiss() {
    pop.hidden = true;
    pop.removeEventListener("keydown", onKeyDown);
    document.removeEventListener("mousedown", onMouse, true);
    document.removeEventListener("keydown", onKey, true);
  }

  function onMouse(ev) {
    if (pop.contains(ev.target)) return;
    if (ev.target && ev.target.id === "wbStartBtn") return;
    dismiss();
  }

  function onKey(ev) {
    if (ev.key === "Escape") dismiss();
  }

  /* Enter is only intercepted when the event did not originate from
     a focused <button>: a button's native Enter-to-click already
     calls wbStartAndOpen via its click handler, and intercepting
     here would double-invoke.  Arrow keys are always intercepted
     because nothing else in the popup uses them. */
  function onKeyDown(ev) {
    const isFromButton = ev.target && ev.target.tagName === "BUTTON";
    if (ev.key === "ArrowDown") {
      ev.preventDefault();
      if (visibleNames.length === 0) return;
      activeIdx = Math.min(activeIdx + 1, visibleNames.length - 1);
      updateActiveRow();
    } else if (ev.key === "ArrowUp") {
      ev.preventDefault();
      if (visibleNames.length === 0) return;
      activeIdx = Math.max(activeIdx - 1, 0);
      updateActiveRow();
    } else if (ev.key === "Enter" && !isFromButton) {
      ev.preventDefault();
      chooseActive();
    }
  }

  inputEl.addEventListener("input", applyFilter);
  pop.addEventListener("keydown", onKeyDown);

  setTimeout(() => {
    document.addEventListener("mousedown", onMouse, true);
    document.addEventListener("keydown", onKey, true);
  }, 0);

  renderList();
  try { inputEl.focus(); } catch (_) {}
}

async function wbStartAndOpen(name) {
  const existing = hubCtrl.findPlayground(name);
  if (existing) {
    if (_wb.tabs.has(existing.name)) wbActivateTab(existing.name);
    else {
      const base = hubCtrl.hubHttpBase();
      if (base) { wbCreateTab(existing, base); wbActivateTab(existing.name); }
    }
    return;
  }

  let data;
  try {
    const res = await fetch("./start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    data = await res.json();
  } catch (e) {
    _wbShowBanner("Start " + name + " failed: " + (e.message || e));
    return;
  }
  if (!data || !data.success) {
    const detail = data
      ? (data.message || data.error || "unknown")
      : "no response";
    _wbShowBanner("Start " + name + " failed: " + detail);
    if (data && data.stderr) {
      try { console.error("[wb start stderr]", data.stderr); } catch (_) {}
    }
    return;
  }

  /* If the hub is not connected right now, we cannot observe the
     new playground's registration — our WS is dead and
     hub_control won't reconnect (it decided "shutting down" the
     moment we clicked Shut Down Hub, or the reconnect loop has
     already exhausted its retries on the offline path).  The
     newly-started playground's hub_client *will* spawn a fresh
     hub; we just can't see it from here.  Reload the page.  See
     the module docstring, RECOVERY. */
  if (_wb.hubState !== "connected") {
    _wbShowBanner("Started " + name + " \u2014 bringing hub back up\u2026");
    setTimeout(() => { location.reload(); }, 3000);
    return;
  }

  /* Normal path: hub is up, wait for the broadcast.  See the
     module docstring, POLL INTERVAL — WHY 80 MS. */
  const deadline = Date.now() + 20000;
  while (Date.now() < deadline) {
    const pg = hubCtrl.findPlayground(name);
    if (pg) {
      if (!_wb.tabs.has(pg.name)) {
        const base = hubCtrl.hubHttpBase();
        if (base) wbCreateTab(pg, base);
      }
      if (_wb.tabs.has(pg.name)) wbActivateTab(pg.name);
      return;
    }
    await new Promise((r) => setTimeout(r, 80));
  }
  _wbShowBanner("Start " + name + " timed out waiting for registration");
}

/* ============ STARTUP PLAYGROUNDS (--auto-open) ============ */

/* Process `window.__wbStartupPlaygrounds` — the names listed in
   startup_playgrounds.txt and enabled via the workbench CLI's
   --auto-open flag.  Called once per page load from the install
   IIFE, after the hub-control object exists.

   · Waits up to 3 s for the hub WS to connect before processing, so
     the common case takes wbStartAndOpen's normal path (start +
     activate tab) instead of its offline reload path.  If the hub
     doesn't connect within that window, proceed anyway — the reload
     path is the fallback, and on the reloaded page this function
     runs again with the same list, now with the hub connected.

   · Processes names sequentially so tab creation order matches the
     file's line order.  Parallel calls would let the last
     playground win the "newly active tab" race, which is
     surprising.

   · Each wbStartAndOpen is idempotent: already-running playgrounds
     get their tab activated, not restarted.  Unknown / failing names
     are reported through the existing banner and console.error (which
     the head mirror forwards to the terminal) and do not abort the
     remaining names. */
async function wbProcessStartupPlaygrounds(names) {
  if (!Array.isArray(names) || names.length === 0) return;

  const clean = names.filter(
    (n) => typeof n === "string" && n.trim().length > 0
  );
  if (clean.length === 0) return;

  try {
    console.warn(
      "[wb startup] processing " + clean.length
      + " startup playground(s): " + clean.join(", ")
    );
  } catch (_) {}

  const waitUntil = Date.now() + 3000;
  while (!hubCtrl.isConnected() && Date.now() < waitUntil) {
    await new Promise((r) => setTimeout(r, 100));
  }

  for (const name of clean) {
    try {
      await wbStartAndOpen(name);
    } catch (e) {
      /* wbStartAndOpen normally reports failures via _wbShowBanner
         instead of throwing, but a rejected fetch or a programming
         error can still throw.  Catch per-name so one bad name does
         not abort the rest. */
      try { console.error("[wb startup]", name, e); } catch (_) {}
      _wbShowBanner(
        "Startup: failed to open " + name + ": "
        + (e && e.message ? e.message : String(e))
      );
    }
  }
}

/* ============ INSTALL ============ */

(function wbInstall() {
  function start() {
    wbRefreshStartButton();
    /* Render the initial hub-state, in case the WS failed before
       the DOM was ready and the banner element didn't exist yet
       when `onDisconnected` first tried to draw. */
    wbRenderHubState();

    const btn = document.getElementById("wbStartBtn");
    if (btn) btn.addEventListener("click", () => { wbOpenStartPopup(); });

    _hubManageModal = createHubManageUI(hubCtrl, {
      logFn: function (kind, text) {
        if (kind === "error")      { try { console.error("[wb-mgmt]", text); } catch (_) {} }
        else if (kind === "warn")  { try { console.warn ("[wb-mgmt]", text); } catch (_) {} }
      },
      preferWorkbench: true,
    });
    const manageBtn = document.getElementById("wbManageBtn");
    if (manageBtn) {
      manageBtn.addEventListener("click", () => _hubManageModal.open());
    }

    /* Process startup names from --auto-open.  See
       wbProcessStartupPlaygrounds.  Runs once per page load; a
       reload (hub-recovery, or the tab reanimating after a
       workbench restart) re-processes the same list, which is safe
       because wbStartAndOpen is idempotent for already-running
       playgrounds. */
    wbProcessStartupPlaygrounds(window.__wbStartupPlaygrounds || []);
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
"""