"""@thecanvas auto-sync.

Delegated to `makeAutosync` from pgruntime — the same factory
inpaint uses.  rmbg-specific parts:

  · slot is `@thecanvas`, playground is `rmbg`
  · batch-end fallback enabled (same rationale as inpaint)
  · `markPushReceived()` called from `applyPushedCanvas` and
    `applyPastedCanvas` so the batch-end fallback skips its
    re-fetch when a push already handled the update
  · `noWorkflowMessage` flashes once on boot when no workflow is
    loaded and no image is present
  · `flashLabel: "@thecanvas"` — flash messages read
    `@thecanvas → <label>`

PUSH HANDLERS
=============
The push handlers themselves (`applyPushedCanvas`,
`applyPastedCanvas`) stay local: they consume daemon payloads with
bytes, not fetch-based results, and their dedup / paste-composite
logic is rmbg-specific.  In particular, the paste composite runs
against `board.fullImageEl` at `fullImageWidth × fullImageHeight`
dims — NOT `board.imageEl` / boundary dims — because the daemon
pastes at full-image coordinates and the boundary is recomputed by
`applyCanvasImage` from the composited result.

Dual-image note: `applyCanvasImage` here is rmbg's override in
`pg_state.js`, which recomputes the alpha boundary from the pasted
full image.  Inpaint's equivalent uses `board.imageWidth/Height`
because it has no dual-image model — rmbg's paste path is
necessarily different."""

AUTOSYNC_JS = r"""
import { board, applyCanvasImage } from "./pg_state.js";
import { fetchActiveState, fetchResourceImage } from "./pg_krita_client.js";
import { makeAutosync } from "./pgruntime/js/autosync.js";
import { flashStatus } from "./pgkit/panel_core.js";
import { pgkitNotifyAll } from "./pgkit/remote_client.js";
import { scheduleSync } from "./pg_sync.js";

const _auto = makeAutosync({
  playgroundId: "rmbg",
  slotId:       "@thecanvas",
  fetchActiveState,
  fetchResourceImage,
  applyCanvasImage,
  onWarn: (msg, level) => flashStatus(msg, level || "warn"),
  enableBatchEnd:    true,
  enableReregister:  true,
  flashLabel: "@thecanvas",
  noWorkflowMessage:
    "autosync: no workflow loaded \u2014 load one in the docker "
    + "to pull @thecanvas",
});

export const startAutosync = _auto.start;
export const resolveCanvasSpec = _auto.resolveSpec;

/* `fetchAndSetCanvas` wraps `_auto.fetchSelectedLayer`.  The
 * wrapper exists so callers (`pg_panel_bindings.js`) keep their
 * existing import surface. */
export async function fetchAndSetCanvas(spec) {
  await _auto.fetchSelectedLayer(spec);
}

/* ============================================================
   Push-channel handlers
   ============================================================ */

export function applyPushedCanvas(data) {
  if (!data || typeof data !== "object") return;
  const h = data.hash;
  if (!h) return;
  if (h === board.imageHash) return;
  if (!data.b64) return;

  _auto.markPushReceived();

  applyCanvasImage(
    h,
    "data:image/png;base64," + data.b64,
    data.width || board.fullImageWidth,
    data.height || board.fullImageHeight,
  );
  scheduleSync();
  flashStatus("@thecanvas \u2192 pushed", "ok");
  import("./pg_dispatch.js").then(m => m.draw()).catch(() => {});
}

export function applyPastedCanvas(data) {
  if (!data || typeof data !== "object") return;
  const h = data.hash;
  const b64 = data.b64;
  if (!h || !b64) return;
  if (h === board.imageHash) return;

  _auto.markPushReceived();

  const pasteX = Math.round(data.paste_x || 0);
  const pasteY = Math.round(data.paste_y || 0);
  const W = board.fullImageWidth;
  const H = board.fullImageHeight;
  const pW = Math.round(data.width || 0);
  const pH = Math.round(data.height || 0);

  /* Fast path: full-canvas overwrite. */
  if (W > 0 && H > 0
      && pasteX === 0 && pasteY === 0
      && pW === W && pH === H) {
    applyCanvasImage(h, "data:image/png;base64," + b64, W, H);
    scheduleSync();
    flashStatus("@thecanvas \u2192 paste", "ok");
    import("./pg_dispatch.js").then(m => m.draw()).catch(() => {});
    return;
  }

  /* Composite path: draw the pre-paste full canvas, draw the pasted
     PNG at (pasteX, pasteY), encode, hand the composite to
     `applyCanvasImage` (which recomputes the boundary). */
  if (!board.fullImageEl || !W || !H) return;

  const img = new Image();
  img.onload = () => {
    const c = document.createElement("canvas");
    c.width = W;
    c.height = H;
    const cx = c.getContext("2d");
    cx.drawImage(board.fullImageEl, 0, 0, W, H);
    cx.drawImage(img, pasteX, pasteY);
    const dataUrl = c.toDataURL("image/png");
    applyCanvasImage(h, dataUrl, W, H);
    scheduleSync();
    flashStatus("@thecanvas \u2192 paste", "ok");
    import("./pg_dispatch.js").then(m => m.draw()).catch(() => {});
  };
  img.onerror = () => {};
  img.src = "data:image/png;base64," + b64;
}
"""