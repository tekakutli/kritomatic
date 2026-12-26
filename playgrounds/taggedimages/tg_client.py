"""HTTP bridge for the taggedimages browser UI."""

TG_CLIENT_JS = r"""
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

export function uploadImage(imageB64) {
    return _post("/upload_image", { image_b64: imageB64 });
}

export function fetchImageByHash(hash) {
    return _post("/get_image_by_hash", { hash });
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

export function newState() {
    return _post("/new_state", {});
}
"""