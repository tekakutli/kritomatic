"""@thecanvas auto-sync.

Two independent update channels share one poll:

  · **Source image** — the standard registry-first spec resolution
    from `makeAutosync`.  Re-fetches `@thecanvas` when inpaint's
    registry selector changes.

  · **Generated image** — `resp.last_pasted`, the most recent
    `outpaint_result` event the server captured.  The factory's
    `onPollSuccess(resp)` hook fires on every successful poll,
    before the registry-presence check, so `last_pasted` is stacked
    even when the source spec is unresolvable.

Both channels are timer-coordinated by the same 500 ms loop, which
is why they can't each run their own `makeAutosync` instance —
that would double the poll rate.
"""

AUTOSYNC_JS = r"""
import { board, applyCanvasImage, pushGeneratedToStack } from "./pg_state.js";
import { fetchActiveState, fetchResourceImage } from "./pg_client.js";
import { makeAutosync } from "./pgruntime/js/autosync.js";
import { flashStatus } from "./pgkit/panel_core.js";

/* ============================================================
   Generated-image channel
   ============================================================
   Track the highest paste timestamp seen.  Uses timestamp, not
   hash: two genuinely-distinct outpaints of the same source could
   produce the same output bytes (deterministic seed), and their
   hashes would collide.  Timestamps never do.

   First observation after bootstrap records the high-water mark
   without pushing — swallows a stale paste that pre-dates this
   playground's startup. */

let _lastPasteTs = -1;
let _lastPasteBootstrapDone = false;

function _maybeStackPaste(lastPasted) {
  if (!_lastPasteBootstrapDone) {
    _lastPasteBootstrapDone = true;
    if (lastPasted && typeof lastPasted.ts === "number") {
      _lastPasteTs = lastPasted.ts;
    }
    return;
  }
  if (!lastPasted || !lastPasted.b64) return;
  const ts = Number(lastPasted.ts) || 0;
  if (ts <= _lastPasteTs) return;
  _lastPasteTs = ts;

  pushGeneratedToStack({
    id:      "gen_" + ts,
    hash:    lastPasted.hash || "",
    b64:     lastPasted.b64,
    dataUrl: "data:image/png;base64," + lastPasted.b64,
    width:   Number(lastPasted.width)  || 0,
    height:  Number(lastPasted.height) || 0,
    ts:      ts,
  });
  flashStatus(
    "outpaint result stored \u2014 "
    + (lastPasted.width || "?") + "\u00d7"
    + (lastPasted.height || "?")
    + " (click thumbnail to preview)",
    "ok",
  );
}

/* ============================================================
   makeAutosync — source channel + last_pasted hook
   ============================================================ */

const _auto = makeAutosync({
  playgroundId: "outpaint",
  slotId:       "@thecanvas",
  fetchActiveState,
  fetchResourceImage,
  applyCanvasImage,
  onWarn: (msg, level) => flashStatus(msg, level || "warn"),
  onPollSuccess: (resp) => _maybeStackPaste(resp.last_pasted),
});

export const fetchSelectedLayer = _auto.fetchSelectedLayer;
export const startAutosync = _auto.start;
"""