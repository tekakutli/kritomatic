"""Numeric constants for the outpaint playground.

Universal constants are re-exported from `pgruntime/js/constants.js`.
Outpaint-specific values stay here:

    · VIEWER_MIN_SIZE_PX — the minimum viewer dimension in area pixels
      (the area may be larger; the viewer never shrinks below this)
    · SYNC_DEBOUNCE_MS  — re-exported via the shared module for
      downstream consumers
"""

TUNING_JS = r"""
export {
  VIEW_ZOOM_MIN, VIEW_ZOOM_MAX, VIEW_PAN_MARGIN,
  SYNC_DEBOUNCE_MS,
} from "./pgruntime/js/constants.js";

/* Minimum viewer size in area pixels.  The viewer can never be
 * smaller than this in either dimension. */
export const VIEWER_MIN_SIZE_PX = 8;
"""