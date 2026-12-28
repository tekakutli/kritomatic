"""
sl_client.py — HTTP bridge for the slides browser UI.

Two entry points: `scanDirectory` (normal scan, cache-aware) and
`scanDirectoryCacheOnly` (boot-time auto-restore — returns only cached
entries, empty on miss).  No state endpoints — the server is stateless.
"""

SL_CLIENT_JS = r"""
async function _post(url, body) {
    try {
        const res = await fetch(url, {
            method:  "POST",
            headers: { "Content-Type": "application/json" },
            body:    JSON.stringify(body),
        });
        if (!res.ok) return { success: false, message: "HTTP " + res.status };
        return await res.json();
    } catch (e) {
        return { success: false, message: e.message || String(e) };
    }
}

export function scanDirectory(path) {
    return _post("/scan_directory", { path });
}

export function scanDirectoryCacheOnly(path) {
    return _post("/scan_directory", { path, cache_only: true });
}
"""