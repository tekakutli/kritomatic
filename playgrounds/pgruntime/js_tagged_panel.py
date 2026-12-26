"""pgruntime.js_tagged_panel — shared action chrome for tagged playgrounds.

Functions that are byte-identical (or near-identical via a small
per-playground callback) across the three panel files:

    saveStateAction
    saveStateToFileAction
    loadStateAction
    loadStateFromFileAction
    newStateAction
    scheduleSync
    _doSync
    _startVersionPolling
    _pollVersion
    _renderWarn

Each playground's panel file concatenates this with:

    · a prelude declaring the state variables and constants
    · its own `render()`, `makeCell()`, `_snapshotJson()`,
      `_applySlotsResponse()`, history helpers, drop handlers,
      and (for loras) the picker/wire/group machinery
    · a `_shouldSkipVersionPoll()` function — the per-playground
      "is something actively holding off a poll?" check.  Called by
      the shared `_pollVersion` before querying `/version`.

Contract the specific panel must satisfy (all globals declared at
module top level, functions defined somewhere in the file):

    Constants:  SYNC_DEBOUNCE_MS, VERSION_POLL_MS
    State:      _slots, _recentMissing, _version, _syncTimer,
                _lastSyncedJson, _saveInProgress, _exportInProgress,
                _loadInProgress, _newInProgress, _refreshInProgress,
                _versionPollTimer
    Functions:  render(), _snapshotJson(), _applySlotsResponse(),
                _shouldSkipVersionPoll(), refreshFromServer()
    Imports:    setState, saveState, exportState, loadState,
                loadStateFromJson, version, newState, flashStatus
"""

TAGGED_PANEL_ACTIONS_JS = r"""
async function saveStateAction() {
    if (_saveInProgress) return;
    _saveInProgress = true;
    flashStatus("Saving state\u2026", "");
    try {
        const resp = await saveState();
        if (!resp || !resp.success) {
            flashStatus(
                "Save failed: " + ((resp && resp.message) || "unknown"),
                "bad",
            );
            return;
        }
        if (resp.path) {
            try { console.log("[tagged] saved to", resp.path); } catch (_) {}
        }
        flashStatus(resp.message || "Saved", "ok");
    } catch (e) {
        flashStatus("Save failed: " + (e && e.message || e), "bad");
    } finally {
        _saveInProgress = false;
    }
}

async function saveStateToFileAction() {
    if (_exportInProgress) return;
    _exportInProgress = true;
    flashStatus("Preparing download\u2026", "");
    try {
        const resp = await exportState();
        if (!resp || !resp.success) {
            flashStatus(
                "Export failed: "
                + ((resp && resp.message) || "unknown"),
                "bad",
            );
            return;
        }
        const filename = resp.filename || "state.json";
        const blob = new Blob(
            [resp.json],
            { type: "application/json" },
        );
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        setTimeout(() => URL.revokeObjectURL(url), 1000);

        const msg = resp.image_count
            ? "Downloaded " + filename
              + " (" + resp.slot_count + " slot(s), "
              + resp.image_count + " image(s))"
            : "Downloaded " + filename
              + " (" + resp.slot_count + " slot(s))";
        flashStatus(msg, "ok");
    } catch (e) {
        flashStatus("Export failed: " + (e && e.message || e), "bad");
    } finally {
        _exportInProgress = false;
    }
}

async function loadStateAction() {
    if (_loadInProgress) return;
    if (!confirm(
        "Load the saved state?\n\n"
        + "This replaces the current slots (including their content "
        + "and history) with what's in the default save file."
    )) {
        return;
    }
    _loadInProgress = true;
    flashStatus("Loading state\u2026", "");
    try {
        const resp = await loadState();
        if (!resp || !resp.success) {
            flashStatus(
                "Load failed: " + ((resp && resp.message) || "unknown"),
                "bad",
            );
            return;
        }
        if (resp.slots) {
            _applySlotsResponse(resp.slots);
        }
        if (resp.version) _version = resp.version;
        render();
        flashStatus(resp.message || "Loaded", "ok");
    } catch (e) {
        flashStatus("Load failed: " + (e && e.message || e), "bad");
    } finally {
        _loadInProgress = false;
    }
}

async function loadStateFromFileAction() {
    if (_loadInProgress) return;

    const fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.accept = ".json,application/json";
    fileInput.addEventListener("change", async () => {
        const file = fileInput.files && fileInput.files[0];
        if (!file) return;

        if (!confirm(
            "Load state from:\n\n" + file.name + "\n\n"
            + "This replaces the current slots (including their content "
            + "and history) with what's in that file."
        )) {
            return;
        }

        _loadInProgress = true;
        flashStatus("Loading state from " + file.name + "\u2026", "");
        try {
            const text = await file.text();
            const resp = await loadStateFromJson(text, file.name);
            if (!resp || !resp.success) {
                flashStatus(
                    "Load failed: "
                    + ((resp && resp.message) || "unknown"),
                    "bad",
                );
                return;
            }
            if (resp.slots) {
                _applySlotsResponse(resp.slots);
            }
            if (resp.version) _version = resp.version;
            render();
            flashStatus(resp.message || "Loaded from file", "ok");
        } catch (e) {
            flashStatus("Load failed: " + (e && e.message || e), "bad");
        } finally {
            _loadInProgress = false;
        }
    });
    fileInput.click();
}

async function newStateAction() {
    if (_newInProgress) return;
    if (!confirm(
        "Clear all slots?\n\n"
        + "This empties the current working state.  The save file "
        + "on disk is not touched \u2014 Save state overwrites it, "
        + "Load state restores it."
    )) {
        return;
    }
    _newInProgress = true;
    flashStatus("Clearing state\u2026", "");
    try {
        const resp = await newState();
        if (!resp || !resp.success) {
            flashStatus(
                "New state failed: "
                + ((resp && resp.message) || "unknown"),
                "bad",
            );
            return;
        }
        _applySlotsResponse([]);
        _recentMissing = [];
        if (resp.version) _version = resp.version;
        if (typeof _historyCache !== "undefined") _historyCache = {};
        render();
        flashStatus("Cleared state", "ok");
    } catch (e) {
        flashStatus("New state failed: " + (e && e.message || e), "bad");
    } finally {
        _newInProgress = false;
    }
}

function scheduleSync() {
    if (_syncTimer) clearTimeout(_syncTimer);
    _syncTimer = setTimeout(_doSync, SYNC_DEBOUNCE_MS);
}

async function _doSync() {
    _syncTimer = null;
    const json = _snapshotJson();
    if (json === _lastSyncedJson) return;

    const payload = { slots: JSON.parse(json) };
    const resp = await setState(payload);
    if (!resp.success) {
        flashStatus("Sync failed: " + (resp.message || "?"), "bad");
        return;
    }
    _lastSyncedJson = json;
    if (resp.version) _version = resp.version;
}

function _startVersionPolling() {
    if (_versionPollTimer) return;
    _versionPollTimer = setInterval(_pollVersion, VERSION_POLL_MS);
}

async function _pollVersion() {
    if (document.hidden) return;
    if (_saveInProgress || _exportInProgress || _loadInProgress
        || _newInProgress) return;
    if (_refreshInProgress) return;
    if (_syncTimer) return;
    if (_shouldSkipVersionPoll()) return;
    if (_snapshotJson() !== _lastSyncedJson) return;

    try {
        const resp = await version();
        if (!resp || !resp.success) return;
        if (resp.version && resp.version !== _version) {
            await refreshFromServer();
        }
    } catch (_) {}
}

function _renderWarn(warnElId) {
    const warnEl = document.getElementById(warnElId);
    if (!warnEl) return;
    if (_recentMissing.length > 0) {
        const names = _recentMissing.map(m => "\u201c" + m.tag + "\u201d");
        warnEl.hidden = false;
        warnEl.textContent = (
            "\u26a0 Node(s) requested tag(s) not registered: "
            + names.join(", ")
        );
    } else {
        warnEl.hidden = true;
        warnEl.textContent = "";
    }
}
"""