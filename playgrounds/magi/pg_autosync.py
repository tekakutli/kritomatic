"""@thecharacter auto-sync.

Layer-slot autosync delegated to `makeAutosync` from pgruntime.
Magi-specific parts:

  · slot is `@thecharacter`, playground is `magi`
  · `refreshCharacterCanvas()` — post-analyze refresh, exported for
    the panel to call after a successful analyze

Everything else (spec resolution, daemon-down detection, re-register
on missing, batch-end fallback if enabled) is in the factory.
"""

AUTOSYNC_JS = r"""
import { applyCanvasImage } from "./pg_state.js";
import { fetchActiveState, fetchResourceImage } from "./pg_client.js";
import { makeAutosync } from "./pgruntime/js/autosync.js";
import { flashStatus } from "./pgkit/panel_core.js";

const PLAYGROUND_ID = "magi";
const SLOT_ID       = "@thecharacter";

const _auto = makeAutosync({
  playgroundId: "magi",
  slotId:       "@thecharacter",
  fetchActiveState,
  fetchResourceImage,
  applyCanvasImage,
  onWarn: (msg, level) => flashStatus(msg, level || "warn"),
});

export const fetchSelectedLayer = _auto.fetchSelectedLayer;
export const startAutosync = _auto.start;

/* Refresh the @thecharacter canvas from Krita.  Called after a
   successful analyze so the user sees the current reference image.
   Silently fails if the daemon is unreachable. */
export async function refreshCharacterCanvas() {
  try {
    const state = await fetchActiveState();
    if (!state || state.daemon_reachable === false) return;
    const playgrounds = (state.data && state.data.playgrounds) || [];
    const entry = playgrounds.find(p => p.id === PLAYGROUND_ID);
    const slots = (entry && entry.layer_slots) || [];
    const slot = slots.find(s => s.id === SLOT_ID);
    if (!slot) return;
    const selector = slot.selector || { source: "active", layer_name: null };
    await _auto.fetchSelectedLayer(selector);
  } catch (e) {
    console.warn("Auto-refresh after analyze failed:", e);
  }
}
"""