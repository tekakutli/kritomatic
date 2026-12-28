"""HTTP bridge for the kra_inspector browser UI."""

KI_CLIENT_JS = r"""
async function _post(url, body) {
  try {
    const res = await fetch(url, {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify(body || {}),
    });
    if (!res.ok) return { success: false, message: "HTTP " + res.status };
    return await res.json();
  } catch (e) {
    return { success: false, message: e.message || String(e) };
  }
}

export function scanDirectory(directory) {
  return _post("/scan_directory", { directory });
}

export function fetchState()  { return _post("/state",     {}); }
export function saveState()   { return _post("/save_state", {}); }
export function loadState()   { return _post("/load_state", {}); }
export function newState()    { return _post("/new_state",  {}); }
"""