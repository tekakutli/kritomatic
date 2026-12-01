"""Numeric constants for the rmbg playground.

Universal constants (view bounds, sync debounce) are re-exported
from `pgruntime/js/constants.js` — same pattern inpaint uses.
Nothing here is rmbg-specific at the tuning level.

No rotation constants (rmbg strips rotation entirely).  No mask
bbox constants (the mask stack is gone)."""

TUNING_JS = r"""
export {
  VIEW_ZOOM_MIN, VIEW_ZOOM_MAX, VIEW_PAN_MARGIN,
  SYNC_DEBOUNCE_MS,
} from "./pgruntime/js/constants.js";
"""