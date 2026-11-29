"""@thecanvas auto-sync.

Layer-slot autosync delegated to `makeAutosync` from pgruntime.  The
poller reads multimask's OWN `@thecanvas` slot — not inpaint's.  That
means the user picks multimask's source independently of inpaint's via
the docker's Playgrounds section.

Multimask-specific parts:

  · slot is `@thecanvas`, playground is `multimask`
  · `enableBatchEnd: true` — refetches the canvas when the daemon's
    `active_batches` count drops to zero, which is the WS-disconnected
    fallback for post-batch updates.  (inpaint's daemon publishes
    `canvas_update` events over the WS push channels; when WS is down
    or was never connected, the batch-end poll tick picks up the same
    authoritative composite.)
  · two push-channel handlers (`applyPushedCanvas`, `applyPastedCanvas`)
    composite daemon-pushed image updates onto the current canvas
    without waiting for the next poll tick.

Everything else (spec resolution, daemon-down detection,
re-register-on-missing) is in the factory.

PUSH CHANNELS
=============
Two WS push channels feed the canvas:

  · `paste.applied` (per paste) — the daemon publishes the pasted
    PNG + position immediately after each successful paste.
    `applyPastedCanvas` composites it onto the current canvas for
    optimistic display (~20-90 ms).

  · `canvas.pushed` (batch end) — the daemon publishes the full
    `doc.projection()` composite.  `applyPushedCanvas` replaces the
    canvas with that authoritative version (~200-500 ms later).

Both handlers dedupe on hash (skip if already current) and dedupe on
`board.imageHash` (skip a paste for the same hash).  They do not
notify the autosync factory — the factory has no per-push state.
See NO NOTE_PUSH below.

NO NOTE_PUSH
============
An earlier draft of this file called `_auto.notePush()` from both push
handlers so the factory could skip the batch-end fallback refetch if
a push had landed within 3 s.  That coupling is not in the shipped
form: the shared `makeAutosync` module exposes no such hook, matching
layout/magi/outpaint.  The cost of dropping it is one redundant
`POST /resource_image` on the first poll tick after a WS push, which
returns the same bytes the push already delivered — a ~50-200 ms
localhost round-trip with no visible effect.  Not worth a
one-consumer API in the shared module."""

AUTOSYNC_JS = r"""
import { board, applyCanvasImage } from "./pg_state.js";
import { fetchActiveState, fetchResourceImage } from "./pg_client.js";
import { makeAutosync } from "./pgruntime/js/autosync.js";
import { flashStatus } from "./pgkit/panel_core.js";
import { pgkitNotifyEntities } from "./pgkit/remote_client.js";

const _auto = makeAutosync({
  playgroundId: "multimask",
  slotId:       "@thecanvas",
  fetchActiveState,
  fetchResourceImage,
  applyCanvasImage,
  onWarn:  (msg, level) => flashStatus(msg, level || "warn"),
  onImage: (_img, spec) => {
    const label = spec.source === "layer" ? spec.layer_name : spec.source;
    flashStatus("@thecanvas \u2192 " + label, "ok");
  },
  enableBatchEnd:   true,
  enableReregister: true,
});

export const startAutosync     = _auto.start;
export const resolveCanvasSpec = _auto.resolveSpec;

/* Public: fetch the pixels behind `spec`, swap the canvas in.  Used
   by the panel's "Refresh @thecanvas" button.  This is a thin wrapper
   around `makeAutosync`'s `fetchSelectedLayer` — the caller
   (`_refreshCanvasAction` in `pg_panel_bindings.js`) already resolves
   the spec through `resolveCanvasSpec` before calling. */
export async function fetchAndSetCanvas(spec) {
  return await _auto.fetchSelectedLayer(spec);
}

/* ============================================================
   Push-channel canvas install — batch-end (authoritative)
   ============================================================
   Called from the `canvas.pushed` field's registered `set` handler
   in pg_panel_bindings.js.  Applies the daemon's full
   `doc.projection()` composite.

   Dedup:
     · No hash → ignore.
     · Hash matches current board.imageHash → ignore.
     · No b64 → ignore (echo case from pgkitNotifyEntities — the
       field's `get()` returns only the hash, not the bytes). */
export function applyPushedCanvas(data) {
  if (!data || typeof data !== "object") return;
  const h = data.hash;
  if (!h) return;
  if (h === board.imageHash) return;
  if (!data.b64) return;

  applyCanvasImage(
    h,
    "data:image/png;base64," + data.b64,
    data.width  || board.imageWidth,
    data.height || board.imageHeight,
  );
  flashStatus("@thecanvas \u2192 pushed", "ok");
  pgkitNotifyEntities();
  import("./pg_dispatch.js").then(m => m.draw()).catch(() => {});
}

/* ============================================================
   Push-channel optimistic display — per paste
   ============================================================
   Called from the `paste.applied` field's registered `set` handler.
   `b64` is the exact PNG the Krita layer received, at
   `(paste_x, paste_y)`.  Composite it onto the current canvas for
   optimistic display (~50-90 ms), before the authoritative
   `canvas.pushed` arrives (~200-500 ms later).

   Always takes the composite path (never the full-canvas fast
   path inpaint uses).  Multimask's canvas is usually a composite
   layer, not the full document; the pasted content lands in a new
   layer, so the pasted PNG is *additive* on top of whatever
   multimask is currently showing.  Replacing the canvas wholesale
   would lose the base layer.

   Same dedup rules as `applyPushedCanvas`. */
export function applyPastedCanvas(data) {
  if (!data || typeof data !== "object") return;
  const h = data.hash;
  const b64 = data.b64;
  if (!h || !b64) return;
  if (h === board.imageHash) return;

  const pasteX = Math.round(data.paste_x || 0);
  const pasteY = Math.round(data.paste_y || 0);
  const W = board.imageWidth;
  const H = board.imageHeight;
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
    flashStatus("@thecanvas \u2192 paste", "ok");
    pgkitNotifyEntities();
    import("./pg_dispatch.js").then(m => m.draw()).catch(() => {});
  };
  img.onerror = () => {};
  img.src = "data:image/png;base64," + b64;
}
"""