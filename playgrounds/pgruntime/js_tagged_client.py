"""pgruntime.js_tagged_client — shared client core for tagged playgrounds.

The `_post` helper and the state/version/save/load/new exports that are
byte-identical across `taggedimages`, `taggedtexts`, and `taggedloras`
live here.  Each playground's `*_client.py` concatenates this with its
own playground-specific exports (`uploadImage`/`fetchImageByHash` for
images, `listLoras` for loras, nothing extra for texts).

Concatenation rather than a factory: the playground still owns its
client file and can add whatever exports it needs, but the shared
boilerplate is one import away.
"""

TAGGED_CLIENT_CORE_JS = r"""
async function _post(url, body) {
    try {
        const res = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
        });
        if (!res.ok) {
            return { success: false, message: "HTTP " + res.status };
        }
        return await res.json();
    } catch (e) {
        return { success: false, message: e.message || String(e) };
    }
}

export function fetchState() {
    return _post("/state", {});
}

export function setState(state) {
    return _post("/state", { op: "set", state: state });
}

export function saveState() {
    return _post("/save_state", {});
}

export function exportState() {
    return _post("/export_state", {});
}

export function loadState() {
    return _post("/load_state", {});
}

export function loadStateFromJson(jsonText, filename) {
    return _post("/load_state_from_content", {
        json:     jsonText,
        filename: filename || "",
    });
}

export function version() {
    return _post("/version", {});
}

export function newState() {
    return _post("/new_state", {});
}
"""