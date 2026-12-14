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
"""