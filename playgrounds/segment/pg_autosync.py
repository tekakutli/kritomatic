"""@thesegment auto-sync — `makeAutosync` from pgruntime.

Segment's original autosync was a specialised copy of what
`makeAutosync` now does: spec-change poller with re-register on
missing, batch-end fallback, daemon-down warn-once.

The "no workflow loaded" first-boot hint is preserved (via
`onWarn`'s "warn" level reaching the panel), but `makeAutosync`'s
actual message text is slightly different from the pre-port version.
Cosmetic only.

`onImage` fires pgkitNotifyAll() after applyCanvasImage so remote
clients see the canvas change — same ordering as the pre-port
implementation.
"""

AUTOSYNC_JS = r"""
import { board, applyCanvasImage } from "./pg_state.js";
import { fetchActiveState, fetchResourceImage } from "./pg_krita_client.js";
import { makeAutosync } from "./pgruntime/js/autosync.js";
import { flashStatus } from "./pgkit/panel_core.js";
import { pgkitNotifyAll } from "./pgkit/remote_client.js";

const _auto = makeAutosync({
  playgroundId: "segment",
  slotId:       "@thesegment",
  fetchActiveState,
  fetchResourceImage,
  applyCanvasImage,
  onWarn:  (msg, level) => flashStatus(msg, level || "warn"),
  onImage: () => {
    pgkitNotifyAll();
  },
  enableBatchEnd: true,
});

/* Pre-port module exports preserved.  The panel imports these names
   from pg_autosync.js; the aliases keep the panel unchanged. */
export const resolveCanvasSpec = _auto.resolveSpec;
export const fetchAndSetCanvas = _auto.fetchSelectedLayer;
export const startAutosync     = _auto.start;
"""