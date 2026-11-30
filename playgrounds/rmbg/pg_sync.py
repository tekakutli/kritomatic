"""State synchronizer.

Pushes the playground's current state into the rmbg server's
in-memory cache.  The server uses that cache to answer `/params`
(consumed by the daemon's `_fetch_playground_params` at generation
time) and `/crop_frame` / `/resources` (consumed at prepare time).

IMPORTANT DIFFERENCES FROM INPAINT
==================================

  · **No rotation.**  The rotation field is dropped entirely.

  · **No selection blob.**  The old `selection_b64` field (a
    full-canvas white mask, driving `@theselection`) is gone.  The
    workflow now builds its own mask from the `rmbg_mask_x/y/w/h`
    params exposed by `/params` — see `rmbg_server.py`'s PARAM
    VALUES — rmbg_mask_*.  The client therefore pushes only:
      - `canvas_b64` (the full image)
      - `boundary_*` (the tight non-transparent bbox)
      - `context_*`  (the user's rect, or w=0/h=0 when disabled)

  · **Boundary-aware canvas / context translation.**  The client
    works in boundary-cropped display coords; the daemon works in
    full-image coords.  This module is where the two frames meet:

        canvas_b64    = the FULL image (not the display crop).
        boundary_*    = the boundary rect in full-image coords.
        context_*     = the context rect in full-image coords
                        (boundary coords + boundary offset), only
                        meaningful when context_enabled is true.
                        When disabled, the sentinel `enabled=false,
                        w=0, h=0` tells the server "fall back to
                        the whole image" — i.e. an imaginary
                        context rectangle of the size of the whole
                        image.  The server translates that into the
                        `rmbg_mask_*` values returned by `/params`.

WHY NO KRITA SCRATCH LAYERS
===========================
Same rationale as inpaint — see that playground's `pg_sync.js`
docstring.  No Krita writes; the daemon queries `/resources` at
prepare time.

TRACKER ADVANCE ON SUCCESS ONLY
===============================
The trackers (`_lastCanvasHash`, `_lastBoundaryHash`,
`_lastContextHash`) record what the SERVER has received.  They
advance only on `data.success`.  On failure they stay put, so the
next `_doSync` recomputes the delta against the server's actual
last-known state and retries.  Recovery from a mid-session `/sync`
failure is thus "make one more state change" — no manual retry
button needed.

NO BOOT GATE
============
The mask-hydration boot gate is gone.  First-sync correctness
is instead ensured by `inpaintBootSync` in `pg_panel_bindings.js`,
which polls until the image finishes decoding and then issues a
`syncNow()`."""

SYNC_JS = r"""
import { board } from "./pg_state.js";
import { SYNC_DEBOUNCE_MS } from "./pg_tuning.js";
import { flashStatus } from "./pgkit/panel_core.js";

let _timer            = null;
let _lastCanvasHash   = "";
let _lastBoundaryHash = "";
let _lastContextHash  = "";
let _warnedSyncFailure = false;

function _stripDataUrl(b64) {
  return String(b64 || "").replace(/^data:image\/png;base64,/, "");
}

export function scheduleSync() {
  if (_timer) clearTimeout(_timer);
  _timer = setTimeout(_doSync, SYNC_DEBOUNCE_MS);
}

export function syncNow() {
  if (_timer) { clearTimeout(_timer); _timer = null; }
  _doSync();
}

async function _doSync() {
  _timer = null;

  const payload = {};
  let changed = false;

  let pendingCanvasHash   = null;
  let pendingBoundaryHash = null;
  let pendingContextHash  = null;

  /* ---- canvas + boundary ---- */
  const hasCanvas = !!board.imageHash && !!board.fullImageDataUrl;
  if (hasCanvas && board.imageHash !== _lastCanvasHash) {
    payload.canvas_b64 = _stripDataUrl(board.fullImageDataUrl);
    pendingCanvasHash = board.imageHash;
    changed = true;
  }

  const boundaryHash = JSON.stringify({
    x: board.boundary.x, y: board.boundary.y,
    w: board.boundary.w, h: board.boundary.h,
  });
  if (hasCanvas && boundaryHash !== _lastBoundaryHash) {
    payload.boundary_x = board.boundary.x;
    payload.boundary_y = board.boundary.y;
    payload.boundary_w = board.boundary.w;
    payload.boundary_h = board.boundary.h;
    pendingBoundaryHash = boundaryHash;
    changed = true;
  }

  /* ---- context (in full-image coords) ----
     The `enabled=false, w=0, h=0` sentinel tells the server
     "no context rectangle — pretend it's the whole image".  The
     server translates that into rmbg_mask_* values via
     handle_params.  See rmbg_server.py's PARAM VALUES section. */
  const ctxEnabled = !!board.contextEnabled
                    && board.imageWidth > 0
                    && board.imageHeight > 0;
  const bx = board.boundary.x;
  const by = board.boundary.y;
  const ctxFull = {
    enabled: ctxEnabled,
    x: Math.round((board.context.x || 0) + (ctxEnabled ? bx : 0)),
    y: Math.round((board.context.y || 0) + (ctxEnabled ? by : 0)),
    w: Math.round(ctxEnabled ? (board.context.w || 0) : 0),
    h: Math.round(ctxEnabled ? (board.context.h || 0) : 0),
  };
  const contextHash = JSON.stringify(ctxFull);
  if (contextHash !== _lastContextHash) {
    payload.context_enabled = ctxFull.enabled;
    payload.context_x = ctxFull.x;
    payload.context_y = ctxFull.y;
    payload.context_w = ctxFull.w;
    payload.context_h = ctxFull.h;
    pendingContextHash = contextHash;
    changed = true;
  }

  if (!changed) return;

  board.syncing = true;
  try {
    const res = await fetch("/sync", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.success) {
      if (pendingCanvasHash !== null)   _lastCanvasHash   = pendingCanvasHash;
      if (pendingBoundaryHash !== null) _lastBoundaryHash = pendingBoundaryHash;
      if (pendingContextHash !== null)  _lastContextHash  = pendingContextHash;

      board.lastSync  = Date.now();
      board.syncError = null;
      _warnedSyncFailure = false;
    } else {
      board.syncError = data.message || "sync failed";
      if (!_warnedSyncFailure) {
        _warnedSyncFailure = true;
        flashStatus("sync failed: " + board.syncError, "bad");
      }
    }
  } catch (e) {
    board.syncError = e.message || "network error";
    if (!_warnedSyncFailure) {
      _warnedSyncFailure = true;
      flashStatus("sync failed: " + board.syncError, "bad");
    }
  } finally {
    board.syncing = false;
  }

  import("./pg_dispatch.js").then(m => m.draw()).catch(() => {});
}
"""