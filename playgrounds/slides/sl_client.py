"""
sl_client.py — HTTP bridge for the slides browser UI.

Slides-specific: `scanDirectory` and `refreshSlots`.  Everything else
(state, save/load, version) comes from the shared tagged client.
"""

from pgruntime.js_tagged_client import TAGGED_CLIENT_CORE_JS

SL_CLIENT_JS = TAGGED_CLIENT_CORE_JS + r"""
export function scanDirectory(path) {
    return _post("/scan_directory", { path });
}

export function refreshSlots() {
    return _post("/refresh_slots", {});
}
"""