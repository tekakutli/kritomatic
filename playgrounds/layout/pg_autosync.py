"""Layer-slot autosync — preserves viewer + bboxes on layer refresh.

Layer-slot autosync delegated to `makeAutosync` from pgruntime.
Layout-specific parts:

  · slot is `@thelayout`, playground is `layout`
  · `refreshLayoutCanvas()` — post-generate refresh, exported for
    `pg_generate.js` to call after a successful generation
"""

AUTOSYNC_JS = r"""
import { applyCanvasImage } from "./pg_state.js";
import { fetchActiveState, fetchResourceImage } from "./pg_client.js";
import { makeAutosync } from "./pgruntime/js/autosync.js";
import { flashStatus } from "./pgkit/panel_core.js";

const PLAYGROUND_ID = "layout";
const SLOT_ID       = "@thelayout";

const _auto = makeAutosync({
  playgroundId: "layout",
  slotId:       "@thelayout",
  fetchActiveState,
  fetchResourceImage,
  applyCanvasImage,
  onWarn: (msg, level) => flashStatus(msg, level || "warn"),
});

export const fetchSelectedLayer = _auto.fetchSelectedLayer;
export const startAutosync = _auto.start;

/* Refresh the @thelayout canvas from Krita.  Used after a successful
   generation so the user sees the pasted result.  Silently fails. */
export async function refreshLayoutCanvas() {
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
    console.warn("Auto-refresh after generation failed:", e);
  }
}
"""