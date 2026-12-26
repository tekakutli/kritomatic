"""HTTP bridge for the taggedimages browser UI."""

from pgruntime.js_tagged_client import TAGGED_CLIENT_CORE_JS

TG_CLIENT_JS = TAGGED_CLIENT_CORE_JS + r"""
export function uploadImage(imageB64) {
    return _post("/upload_image", { image_b64: imageB64 });
}

export function fetchImageByHash(hash) {
    return _post("/get_image_by_hash", { hash });
}
"""