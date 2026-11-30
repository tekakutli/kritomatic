"""Numeric constants.

Single most stable file.  Magnitudes read by more than one feature.
No rotation constants — rmbg strips rotation entirely.  No mask
bbox constants either — the mask stack is gone."""

TUNING_JS = r"""
/* ============================================================
   View zoom / pan
   ============================================================ */

export const VIEW_ZOOM_MIN   = 0.10;
export const VIEW_ZOOM_MAX   = 32.0;
export const VIEW_PAN_MARGIN = 40;

/* ============================================================
   Sync
   ============================================================
   Debounce for pushes into the rmbg server's cache.  No rotation
   scrub in this playground, so nothing bypasses the debounce. */

export const SYNC_DEBOUNCE_MS = 250;
"""