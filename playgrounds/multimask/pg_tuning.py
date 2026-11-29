"""Numeric constants for the multimask playground.

Universal constants are re-exported from `pgruntime/js/constants.js`.
Multimask has no playground-specific constants — its tuning surface is
entirely shared.
"""

TUNING_JS = r"""
export {
  VIEW_ZOOM_MIN, VIEW_ZOOM_MAX, VIEW_PAN_MARGIN,
  SYNC_DEBOUNCE_MS,
} from "./pgruntime/js/constants.js";
"""