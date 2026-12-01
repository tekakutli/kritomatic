AUTOSYNC_JS = r"""
/* ==========================================================================
   makeAutosync — layer-slot autosync.

   Standard post-success behaviour (all ported playgrounds):
     · flash "layer → <label>" on the ok channel
     · call `draw()` via the playground's `pg_dispatch.js`

   Opts:
     playgroundId            — "magi", "layout", ...
     slotId                  — "@thecharacter", "@thelayout", ...
     fetchActiveState        — async () => {success, data}
     fetchResourceImage      — async (spec) => {success, data_url, hash, width, height}
     applyCanvasImage        — (hash, dataUrl, width, height) => void
     onWarn(msg, level)      — single warn callback; level is "bad" or "warn"
     onImage(img, spec)      — optional extra post-success hook
     enableBatchEnd          — default false
     enableReregister        — default true
     reregisterUrl           — default "/playground_reregister"
     pollIntervalMs          — default 500
     reregisterCooldownMs    — default 2000
     noWorkflowMessage       — default null; warn text when no workflow is resolved
     flashLabel              — default "layer"; prefix for the ok flash

   Returns { start, stop, fetchSelectedLayer, resolveSpec, markPushReceived }.
   ========================================================================== */

import { flashStatus } from "../../pgkit/panel_core.js";

export function makeAutosync(opts) {
  const {
    playgroundId,
    slotId,
    fetchActiveState,
    fetchResourceImage,
    applyCanvasImage,
    onWarn = null,
    onImage = null,
    onPollSuccess = null,
    enableBatchEnd = false,
    enableReregister = true,
    reregisterUrl = "/playground_reregister",
    pollIntervalMs = 500,
    reregisterCooldownMs = 2000,
    /* NEW: no-workflow warn */
    noWorkflowMessage = null,
    /* NEW: flash prefix */
    flashLabel = "layer",
  } = opts;

  let _lastSpec = null;
  let _bootstrapped = false;
  let _running = false;
  let _timer = null;
  let _daemonDownStreak = 0;
  let _lastReregisterAt = 0;
  let _lastActiveBatches = -1;
  let _warnedBackendDown = false;
  let _warnedNotRegistered = false;
  let _warnedNoWorkflow = false;
  let _lastPushAt = 0;

  function _warn(msg, level) {
    if (onWarn) {
      try { onWarn(msg, level || "warn"); } catch (_) {}
    }
  }

  function _draw() {
    import("../../pg_dispatch.js").then(m => m.draw()).catch(() => {});
  }

  function _specFromPlayground(data) {
    const playgrounds = (data && data.playgrounds) || [];
    const entry = playgrounds.find(p => p && p.id === playgroundId);
    if (!entry) return null;
    const slots = entry.layer_slots || [];
    const slot = slots.find(s => s && s.id === slotId);
    if (!slot) return null;
    const sel = slot.selector;
    if (!sel || typeof sel !== "object") return null;
    return {
      source: sel.source || "active",
      layer_name: sel.layer_name || null,
    };
  }

  function _specFromConfig(data) {
    const cfg = (data && data.config) || null;
    const res = (cfg && cfg.resources) || {};
    const sel = res[slotId];
    if (!sel || typeof sel !== "object") return null;
    return {
      source: sel.source || "active",
      layer_name: sel.layer_name || null,
    };
  }

  function resolveSpec(data) {
    return _specFromPlayground(data) || _specFromConfig(data);
  }

  function markPushReceived() {
    _lastPushAt = Date.now();
  }

  async function fetchSelectedLayer(selector) {
    const spec = {
      source: selector.source || "active",
      layer_name: selector.layer_name || null,
    };
    const img = await fetchResourceImage(spec);
    if (!img || !img.success || !img.data_url) {
      _warn(
        "layer refresh failed: " + ((img && img.message) || "unknown"),
        "bad",
      );
      return;
    }
    applyCanvasImage(
      img.hash || ("layer_" + Date.now()),
      img.data_url, img.width, img.height,
    );
    const label = spec.source === "layer" ? spec.layer_name : spec.source;
    flashStatus(flashLabel + " \u2192 " + label, "ok");
    if (onImage) {
      try { onImage(img, spec); } catch (_) {}
    }
    _draw();
  }

  async function _reregisterIfMissing() {
    if (!enableReregister) return;
    const now = Date.now();
    if (now - _lastReregisterAt < reregisterCooldownMs) return;
    _lastReregisterAt = now;
    try {
      await fetch(reregisterUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
    } catch (_) {}
  }

  function _findRegistryEntry(data) {
    const playgrounds = (data && data.playgrounds) || [];
    return playgrounds.find(p => p && p.id === playgroundId) || null;
  }

  async function _poll() {
    _timer = null;
    if (_running) return;
    _running = true;

    try {
      const resp = await fetchActiveState();
      if (!resp || !resp.success) {
        _daemonDownStreak += 1;
        if (!_warnedBackendDown) {
          _warnedBackendDown = true;
          _warn(
            "daemon unreachable \u2014 playground will exit",
            "bad",
          );
        }
        return;
      }
      _warnedBackendDown = false;
      _daemonDownStreak = 0;

      const data = resp.data || null;

      /* Extra per-poll channel.  Fires on every successful poll,
         before the registry-presence and spec-resolution logic, so
         a playground's side channel can stack independent updates
         even when the primary slot is missing.  `resp` is the full
         `/active_state` envelope; `resp.data` is the comfy_status
         body, `resp.last_pasted` (outpaint) and other siblings are
         available as-is. */
      if (onPollSuccess) {
        try { onPollSuccess(resp); } catch (_) {}
      }

      const entry = _findRegistryEntry(data);
      const slotPresent = !!entry
        && (entry.layer_slots || []).some(s => s && s.id === slotId);
      if (!entry || !slotPresent) {
        if (!_warnedNotRegistered) {
          _warnedNotRegistered = true;
          _warn(
            entry
              ? `slot ${slotId} missing from registered entry`
              : "not registered with daemon \u2014 re-registering",
            "warn",
          );
        }
        await _reregisterIfMissing();
        return;
      }
      _warnedNotRegistered = false;

      const spec = resolveSpec(data);
      const specKey = spec === null ? "" : JSON.stringify(spec);
      const activeBatches = (data.active_batches || []).length;

      if (!_bootstrapped) {
        _bootstrapped = true;
        _lastSpec = specKey;
        _lastActiveBatches = activeBatches;
        if (spec !== null) {
          const imageLoaded = await _hasImage();
          if (!imageLoaded) {
            await fetchSelectedLayer(spec);
          }
        } else if (noWorkflowMessage && !_warnedNoWorkflow) {
          _warnedNoWorkflow = true;
          _warn(noWorkflowMessage, "warn");
        }
        return;
      }

      const specChanged = (specKey !== _lastSpec);
      if (specChanged) _lastSpec = specKey;

      const pushedRecently = (Date.now() - _lastPushAt) < 3000;
      const batchEnded = enableBatchEnd
        && (_lastActiveBatches > 0 && activeBatches === 0)
        && !pushedRecently;
      _lastActiveBatches = activeBatches;

      if (spec === null) return;

      if (specChanged || batchEnded) {
        await fetchSelectedLayer(spec);
      }
    } finally {
      _running = false;
      _schedule();
    }
  }

  async function _hasImage() {
    // Best-effort: read the field if the caller exposes it.  All
    // ported playgrounds do; if one doesn't, treat as "no image".
    try {
      const mod = await import("../../pg_state.js");
      return !!(mod.board && mod.board.imageHash);
    } catch (_) {
      return false;
    }
  }

  function _schedule() {
    if (document.visibilityState !== "visible") return;
    if (_timer !== null) clearTimeout(_timer);
    _timer = setTimeout(_poll, pollIntervalMs);
  }

  function start() {
    if (_timer !== null) return;
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState !== "visible") return;
      if (_timer !== null) { clearTimeout(_timer); _timer = null; }
      if (!_running) _poll();
    });
    _timer = setTimeout(_poll, 200);
  }

  function stop() {
    if (_timer !== null) { clearTimeout(_timer); _timer = null; }
  }

  return { start, stop, fetchSelectedLayer, resolveSpec, markPushReceived };
}
"""