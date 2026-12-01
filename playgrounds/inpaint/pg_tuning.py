"""Numeric constants for the inpaint playground.

Universal constants (view bounds, sync debounce, op log, bbox
paddings) are re-exported from `pgruntime/js/constants.js`.  Nothing
is inpaint-specific at the tuning level, so this file is a pure
re-export.
"""

TUNING_JS = r"""
export {
  VIEW_ZOOM_MIN, VIEW_ZOOM_MAX, VIEW_PAN_MARGIN,
  SYNC_DEBOUNCE_MS,
  OP_LOG_MAX,
  BBOX_PAD, BBOX_MIN_SIZE_PX, POINT_BBOX_PAD,
} from "./pgruntime/js/constants.js";
"""