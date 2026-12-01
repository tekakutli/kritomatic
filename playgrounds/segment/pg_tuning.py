"""Numeric constants for the segment playground.

Every value is byte-identical to `pgruntime/js/constants.js`.
`BBOX_MIN_SIZE_PX` (shared) and `BBOX_MIN_SIZE` (segment, historically)
are the same number under two names — the alias keeps the pre-port
downstream consumers working without touching them.
"""

TUNING_JS = r"""
export {
  VIEW_ZOOM_MIN, VIEW_ZOOM_MAX, VIEW_PAN_MARGIN,
  OP_LOG_MAX,
  BBOX_PAD, POINT_BBOX_PAD,
  BBOX_MIN_SIZE_PX as BBOX_MIN_SIZE,
} from "./pgruntime/js/constants.js";
"""