"""Numeric constants for the magi playground.

Universal constants (view bounds, sync debounce) are re-exported from
`pgruntime/js/constants.js`.  Playground-specific values stay here:

    · BBOX_MIN_SIZE — min bbox size in normalized units (2% of image)
    · HANDLE_TOL_PX — scratch-rect handle hit tolerance in screen px

Everything else is in the shared constants module.
"""

TUNING_JS = r"""
export {
  VIEW_ZOOM_MIN, VIEW_ZOOM_MAX, VIEW_PAN_MARGIN,
  SYNC_DEBOUNCE_MS,
} from "./pgruntime/js/constants.js";

/* Minimum bbox size in normalized units (2% of image dimension). */
export const BBOX_MIN_SIZE = 0.02;

/* Handle hit tolerance in screen pixels. */
export const HANDLE_TOL_PX = 10;
"""