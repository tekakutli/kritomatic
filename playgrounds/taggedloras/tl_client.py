"""HTTP bridge for the taggedloras browser UI."""

from pgruntime.js_tagged_client import TAGGED_CLIENT_CORE_JS

TL_CLIENT_JS = TAGGED_CLIENT_CORE_JS + r"""
export function listLoras() {
    return _post("/list_loras", {});
}
"""