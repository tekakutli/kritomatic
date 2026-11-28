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
   whenever `playgrounds` changes (via `_hubManageModal.render()` in
   the onPlaygrounds callback).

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
   See the module docstring, RECOVERY / wbStartAndOpen.  Unchanged. */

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

/* ============ HUB-STATE BANNER ============ */

function wbRenderHubState() {
  const el = document.getElementById("wbHubBanner");
  if (!el) return;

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
    if (_hubManageModal) _hubManageModal.render();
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
    if (_hubManageModal) _hubManageModal.render();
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
}

function wbActivateTab(name) {
  if (!_wb.tabs.has(name)) return;
  for (const [n, t] of _wb.tabs) {
    t.tabEl.classList.toggle("active", n === name);
    t.iframeEl.style.display = (n === name) ? "block" : "none";
  }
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

async function wbRefreshCatalog() {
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

function wbRefreshStartButton() {
  const btn = document.getElementById("wbStartBtn");
  if (!btn) return;
  btn.disabled = false;
  if (_wb.hubState === "connected") {
    btn.title = "Start a playground and open it here";
  } else if (_wb.hubState === "shutting_down") {
    btn.title = "Start a playground \u2014 this will spawn a new hub";
  } else {
    btn.title = "Start a playground \u2014 this will bring the hub back up";
  }
}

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
  const names = wbAvailableNames();
  if (names.length === 0) {
    const empty = document.createElement("div");
    empty.className = "wb-start-empty";
    empty.textContent = hubCtrl.isConnected()
      ? "No playgrounds available to start."
      : "Hub not connected \u2014 no playgrounds to start.";
    pop.appendChild(empty);
  } else {
    for (const name of names) {
      const row = document.createElement("button");
      row.className = "wb-start-item";
      row.textContent = name;
      row.title = "Start " + name + " and open it in the workbench.";
      row.addEventListener("click", () => {
        pop.hidden = true;
        wbStartAndOpen(name);
      });
      pop.appendChild(row);
    }
  }

  const dismiss = () => {
    pop.hidden = true;
    document.removeEventListener("mousedown", onMouse, true);
    document.removeEventListener("keydown", onKey, true);
  };
  const onMouse = (ev) => {
    if (pop.contains(ev.target)) return;
    if (ev.target && ev.target.id === "wbStartBtn") return;
    dismiss();
  };
  const onKey = (ev) => { if (ev.key === "Escape") dismiss(); };
  setTimeout(() => {
    document.addEventListener("mousedown", onMouse, true);
    document.addEventListener("keydown", onKey, true);
  }, 0);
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
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
"""