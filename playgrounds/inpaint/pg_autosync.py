"""@thecanvas auto-sync.

Layer-slot autosync delegated to `makeAutosync` from pgruntime.
Inpaint-specific parts:

  · slot is `@thecanvas`, playground is `inpaint`
  · batch-end fallback enabled (the WS push channels aren't the
    only source of post-generation canvas updates when they're
    disconnected)
  · `markPushReceived()` called from `applyPushedCanvas` and
    `applyPastedCanvas` so the batch-end fallback skips its re-fetch
    when a push already handled the update
  · `noWorkflowMessage` flashes once on boot when no workflow is
    loaded and no image is present
  · `flashLabel: "@thecanvas"` — flash messages read
    `@thecanvas → <label>`, matching inpaint's wording

The push handlers themselves (`applyPushedCanvas`,
`applyPastedCanvas`) stay local: they consume daemon payloads with
bytes, not fetch-based results, and their dedup rules (hash match,
b64 presence, full-canvas fast path) are inpaint-specific.
"""

AUTOSYNC_JS = r"""
import { board, applyCanvasImage } from "./pg_state.js";
import { fetchActiveState, fetchResourceImage } from "./pg_krita_client.js";
import { makeAutosync } from "./pgruntime/js/autosync.js";
import { flashStatus } from "./pgkit/panel_core.js";
import { pgkitNotifyAll } from "./pgkit/remote_client.js";
import { scheduleSync } from "./pg_sync.js";

const _auto = makeAutosync({
  playgroundId: "inpaint",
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

/* `fetchAndSetCanvas` wraps `_auto.fetchSelectedLayer`.  The wrapper
 * exists so callers (`pg_panel_bindings.js::_refreshCanvasAction`)
 * keep their existing import surface.  The post-fetch
 * `scheduleSync()` the pre-port version called unconditionally is
 * inside `makeAutosync`'s `fetchSelectedLayer` — the delta tracker
 * skips the push when nothing changed. */
export async function fetchAndSetCanvas(spec) {
  await _auto.fetchSelectedLayer(spec);
}

/* ============================================================
   Push-channel handlers — Slice D (`canvas.pushed`) and
   Slice E (`paste.applied`).

   Both call `_auto.markPushReceived()` so the poll's batch-end
   fallback skips its re-fetch — the push already updated the
   canvas.  See `pgruntime/js_autosync.py`'s `markPushReceived`
   docstring and the pre-port `pg_autosync.py`'s `_lastPushAt`.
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
    data.width || board.imageWidth,
    data.height || board.imageHeight,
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
  const W = board.imageWidth;
  const H = board.imageHeight;
  const pW = Math.round(data.width || 0);
  const pH = Math.round(data.height || 0);

  /* Fast path: full-canvas overwrite.  Common inpaint case with
     context checkbox off — the pasted PNG is the entire new canvas,
     no compositing needed. */
  if (W > 0 && H > 0
      && pasteX === 0 && pasteY === 0
      && pW === W && pH === H) {
    applyCanvasImage(h, "data:image/png;base64," + b64, W, H);
    scheduleSync();
    flashStatus("@thecanvas \u2192 paste", "ok");
    import("./pg_dispatch.js").then(m => m.draw()).catch(() => {});
    return;
  }

  /* Composite path: draw the pre-paste canvas, draw the pasted PNG
     at (pasteX, pasteY), encode, apply. */
  if (!board.imageEl || !W || !H) return;

  const img = new Image();
  img.onload = () => {
    const c = document.createElement("canvas");
    c.width = W;
    c.height = H;
    const cx = c.getContext("2d");
    cx.drawImage(board.imageEl, 0, 0, W, H);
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