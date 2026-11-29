"""Panel sync: task list, selected-task details, prompt textarea,
multimask area cards, controlnets list, captured grid, button
enable/disable, result display, mode checkboxes.

`syncPanelFields` is called every frame from `draw()`.  Every DOM
write is guarded against the current value so a steady-state frame
touches nothing.

The prompt textarea and the multimask prompt textareas are NOT
written by `syncPanelFields` unless the current DOM value differs
from the model AND the element is not focused.

MODE CHECKBOXES
===============
`#captureMode` and `#autoRun` are server-owned state mirrored on
`board.captureMode` / `board.autoRun`.  `syncPanelFields` writes the
checkboxes from board state (skipping the focused checkbox so a
rapid toggle doesn't get stomped by an in-flight poll response).
The poll updates `board.*` from the server; the checkbox toggle
handler updates `board.*` optimistically and fires
`interceptSetModes`.  See `pg_panel_bindings.py`'s MODE TOGGLES
docstring.

CAPTURED GRID
=============
Populated when `board.selectedItem.captured` is non-empty.  This
happens in BOTH capture mode and normal mode (for inpaint workflows;
see `interceptor_server.py`'s docstring).  The only difference in
normal mode is that each captured entry was auto-Sent immediately
after capture, so the grid's info line reports the sent count.

Each card holds:

    · thumbnail  — fetched lazily via /intercept/captured_image
    · label      — dimensions `W×H` under the thumbnail
    · actions    — → (Send; repeatable) and × (Delete; immediate)

Clicking the thumbnail body calls `_previewCapturedAction(idx)` in
pg_panel_bindings.  A "Show source" button appears under the grid
while a capture is previewed.

INFO LINE — AUTO-SENT vs NOT-YET-SENT
=====================================
The info line reads `item.result.auto_sent` to decide its message.
Normal-mode inpaint runs set `auto_sent: true` and populate `sent`
with a per-capture result list; capture-mode runs set neither, and
the info line reads "N image(s) — not yet sent".  When some
auto-sends succeeded and some failed, the info line reports
"N image(s) — M/N auto-sent".  The user can re-Send the failed ones
from the grid.

The rebuild signature is `task_id + "|" + [capture hashes joined]`.

MULTIMASK AREA CARDS
====================
Cards are rebuilt only when the set of area ids changes.  Prompt
values are updated in place per-frame (skip-if-focused).

CONTROLNETS LIST
================
Display-only.  Rebuilt when the entry-hash set or the enabled-count
changes.  Task id is prepended to the rebuild signature so task
switches always rebuild (see the "CONTROLNETS THUMBNAIL STALENESS —
FIXED" rationale).

PENDING LOCAL RUNS
==================
Every status render and every status gate in this module reads
through `effectiveStatus(task)` (exported from `pg_state.js`), not
through `task.status` directly.  This keeps the panel consistent
during the click → server-flip window for manual Run.  Auto-run
tasks naturally report their real status (queued → running → done)
because the server sets it synchronously before spawning the
thread.  See `pg_state.py`'s "PENDING LOCAL RUNS" and "MODES".

AUTO-RUN IN TASK INFO
=====================
`_syncTaskInfo` adds a small "(auto)" suffix to the status line when
`item.auto_run` is true, so the user can tell that a running task
was auto-triggered rather than clicked.  The result line does NOT
special-case auto-run — the outcome (pasted / captured / failed)
is identical, and the "(auto)" marker in the info pane is enough.
"""

PANEL_FIELDS_JS = r"""
import { board, areaColorById, effectiveStatus } from "./pg_state.js";
import { interceptCapturedImage } from "./pg_client.js";

let _els = null;
function _get() {
  if (_els) return _els;
  _els = {
    taskInfo:         document.getElementById("taskInfo"),
    taskList:         document.getElementById("taskList"),
    taskPayload:      document.getElementById("taskPayload"),
    promptInput:      document.getElementById("promptInput"),
    runBtn:           document.getElementById("runBtn"),
    discardBtn:       document.getElementById("discardBtn"),
    resultInfo:       document.getElementById("resultInfo"),
    multimaskSection: document.getElementById("multimaskSection"),
    multimaskInfo:    document.getElementById("multimaskInfo"),
    multimaskList:    document.getElementById("multimaskList"),
    showMultimaskLabel: document.getElementById("showMultimaskLabel"),
    showMultimaskCb:  document.getElementById("showMultimask"),
    controlnetsSection: document.getElementById("controlnetsSection"),
    controlnetsInfo:    document.getElementById("controlnetsInfo"),
    controlnetsList:    document.getElementById("controlnetsList"),
    capturedSection:  document.getElementById("capturedSection"),
    capturedCount:    document.getElementById("capturedCount"),
    capturedInfo:     document.getElementById("capturedInfo"),
    capturedList:     document.getElementById("capturedList"),
    showSourceBtn:    document.getElementById("showSourceBtn"),
    capPreviewInfo:   document.getElementById("capPreviewInfo"),
    captureModeCb:    document.getElementById("captureMode"),
    autoRunCb:        document.getElementById("autoRun"),
  };
  return _els;
}

function _fmtAge(sec) {
  if (sec < 60)   return Math.round(sec) + "s";
  if (sec < 3600) return Math.round(sec / 60) + "m";
  return Math.round(sec / 3600) + "h";
}

function _fmtParams(params) {
  if (!params || typeof params !== "object") return "\u2014";
  const keys = Object.keys(params).sort();
  if (keys.length === 0) return "\u2014";
  return keys.map(k => k + "=" + JSON.stringify(params[k])).join(", ");
}

let _taskListSig = null;
function _syncTaskList() {
  const e = _get();
  if (!e.taskList) return;

  const sig = board.order.map(tid => {
    const t = board.tasks[tid];
    return tid + ":" + (t ? effectiveStatus(t) : "");
  }).join("|") + "|" + (board.selectedTaskId || "");
  if (sig === _taskListSig) return;
  _taskListSig = sig;

  e.taskList.innerHTML = "";

  if (board.order.length === 0) {
    const div = document.createElement("div");
    div.className = "empty";
    div.textContent = "no tasks yet";
    e.taskList.appendChild(div);
    return;
  }

  const now = Date.now() / 1000;
  for (const tid of board.order) {
    const t = board.tasks[tid];
    if (!t) continue;
    const row = document.createElement("div");
    row.className = "taskRow"
                  + (tid === board.selectedTaskId ? " selected" : "");

    const label = document.createElement("span");
    label.className = "taskLabel";
    const autoTag = t.auto_run ? "[auto] " : "";
    label.textContent = autoTag
                       + (t.workflow_name || t.source_label || "task")
                       + " \u00b7 " + _fmtAge(now - t.received_at);
    label.title = tid;
    row.appendChild(label);

    const eff = effectiveStatus(t);
    const st = document.createElement("span");
    st.className = "taskStatus " + eff;
    st.textContent = eff;
    row.appendChild(st);

    row.addEventListener("click", () => {
      import("./pg_panel_bindings.js")
        .then(m => m._selectTask(tid))
        .catch(() => {});
    });

    e.taskList.appendChild(row);
  }
}

let _taskInfoSig = null;
function _syncTaskInfo(item) {
  const e = _get();
  if (!e.taskInfo) return;

  let text;
  if (!item) {
    text = "no task selected";
  } else {
    const p = item.payload || {};
    const eff = effectiveStatus(item) || "?";
    const autoSuffix = item.auto_run ? " (auto)" : "";
    const lines = [
      "workflow: " + (p.workflow_name || "?"),
      "status:   " + eff + autoSuffix,
      "id:       " + item.task_id,
    ];
    if (item.message) lines.push("message:  " + item.message);
    text = lines.join("\n");
  }
  if (text === _taskInfoSig) return;
  _taskInfoSig = text;
  e.taskInfo.textContent = text;
}

let _taskPayloadSig = null;
function _syncTaskPayload(item) {
  const e = _get();
  if (!e.taskPayload) return;
  let text = "";
  if (item) {
    const p = item.payload || {};
    text = "params: " + _fmtParams(p.params);
    if (p.crop_bounds) {
      const cb = p.crop_bounds;
      text += "\ncrop:   " + cb[2] + "\u00d7" + cb[3]
            + " at (" + cb[0] + "," + cb[1] + ")"
            + "  rotation: " + (p.output_rotation || 0) + "\u00b0";
    }
    const w = p.warnings || [];
    if (w.length) {
      text += "\nwarnings: " + w.join("; ");
    }
    if (item.multimask && item.multimask.state) {
      const n = (item.multimask.state.areas || []).length;
      text += "\nmultimask: " + n + " area(s)";
    }
    if (item.controlnets && item.controlnets.state) {
      const n = (item.controlnets.state.controlnets || []).length;
      text += "\ncontrolnets: " + n + " preprocessor image(s)";
    }
    if (item.captured && item.captured.length > 0) {
      text += "\ncaptured: " + item.captured.length + " image(s)";
    }
  }
  if (text === _taskPayloadSig) return;
  _taskPayloadSig = text;
  e.taskPayload.textContent = text;
}

let _resultSig = null;
function _syncResult(item) {
  const e = _get();
  if (!e.resultInfo) return;
  let text = "", cls = "";
  const eff = item ? effectiveStatus(item) : null;
  if (item && item.result) {
    const r = item.result;
    const timing = r.timing != null
      ? (r.timing.toFixed ? r.timing.toFixed(2) : r.timing) + "s"
      : "?";
    if (r.capture_mode) {
      text = "Interceptor: captured " + (r.image_count || 0)
           + " image(s) in " + timing
           + "\nnot yet sent \u2014 use Send in the Captured section";
    } else if (r.outpaint) {
      text = "outpaint result published in " + timing
           + "\ncheck the outpaint playground tab";
    } else if (r.auto_sent
               && (r.image_count || 0) > 0
               && (r.output_count || 0) === 0) {
      text = "auto-send failed \u2014 " + r.image_count
           + " captured image(s) in Captured section";
      cls = "err";
    } else {
      const layers = (r.layer_names || []).join(", ") || "(none)";
      text = "pasted " + (r.output_count || 0) + " layer(s) in " + timing
           + "\n" + layers;
    }
    if (r.prompt_override_applied === false) {
      text += "\n(prompt not applied \u2014 workflow has no "
            + "'prompt' Primitive slot)";
    }
    if (cls !== "err") cls = "ok";
  } else if (item && eff === "error") {
    text = "failed: " + (item.message || "unknown");
    cls = "err";
  } else if (item && eff === "running") {
    text = item.auto_run
      ? "Interceptor: auto-running\u2026"
      : "Interceptor: running\u2026";
    cls = "";
  } else if (item && eff === "cancelled") {
    text = "cancelled";
    cls = "";
  } else if (item && eff === "expired") {
    text = "expired \u2014 re-intercept from the docker";
    cls = "err";
  }
  const sig = text + "|" + cls;
  if (sig === _resultSig) return;
  _resultSig = sig;
  e.resultInfo.textContent = text;
  e.resultInfo.className = cls;
}

/* ============================================================
   Captured grid
   ============================================================ */

let _capturedSig = null;

function _makeCapturedThumb(item, idx, entry) {
  const wrap = document.createElement("div");
  wrap.className = "capThumbWrap";
  wrap.dataset.capIdx = String(idx);
  if (board.previewedCaptureIdx === idx) wrap.classList.add("active");

  const img = document.createElement("img");
  img.className = "capThumbImg";
  img.alt = entry.name || "captured";
  img.draggable = false;
  wrap.appendChild(img);

  if (board.selectedTaskId) {
    interceptCapturedImage(board.selectedTaskId, idx)
      .then(res => {
        if (res && res.success && res.b64) {
          img.src = "data:image/png;base64," + res.b64;
        } else {
          img.alt = "?";
          img.style.opacity = "0.35";
        }
      })
      .catch(() => {
        img.alt = "?";
        img.style.opacity = "0.35";
      });
  }

  const label = document.createElement("div");
  label.className = "capThumbLabel";
  label.textContent = (entry.width || 0) + "\u00d7" + (entry.height || 0);
  wrap.appendChild(label);

  const actions = document.createElement("div");
  actions.className = "capThumbActions";

  const sendBtn = document.createElement("button");
  sendBtn.className = "capSendBtn";
  sendBtn.textContent = "\u2192";
  sendBtn.title = "Send to active Krita document (repeatable)";
  sendBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    import("./pg_panel_bindings.js")
      .then(m => m._sendCapturedAction(idx))
      .catch(() => {});
  });
  actions.appendChild(sendBtn);

  const deleteBtn = document.createElement("button");
  deleteBtn.className = "capDeleteBtn";
  deleteBtn.textContent = "\u00d7";
  deleteBtn.title = "Delete from captured list";
  deleteBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    import("./pg_panel_bindings.js")
      .then(m => m._deleteCapturedAction(idx))
      .catch(() => {});
  });
  actions.appendChild(deleteBtn);

  wrap.appendChild(actions);

  wrap.addEventListener("click", () => {
    import("./pg_panel_bindings.js")
      .then(m => m._previewCapturedAction(idx))
      .catch(() => {});
  });

  return wrap;
}

function _updateCapturedActiveState() {
  const e = _get();
  if (!e.capturedList) return;
  const wraps = e.capturedList.querySelectorAll(".capThumbWrap");
  for (const wrap of wraps) {
    const idx = parseInt(wrap.dataset.capIdx, 10);
    if (idx === board.previewedCaptureIdx) {
      wrap.classList.add("active");
    } else {
      wrap.classList.remove("active");
    }
  }
}

function _updateShowSourceButton() {
  const e = _get();
  if (!e.showSourceBtn) return;
  if (board.previewedCaptureIdx >= 0) {
    e.showSourceBtn.style.display = "";
  } else {
    e.showSourceBtn.style.display = "none";
  }
}

function _updateCapPreviewInfo(captured) {
  const e = _get();
  if (!e.capPreviewInfo) return;
  if (board.previewedCaptureIdx >= 0
      && board.previewedCaptureIdx < captured.length) {
    const entry = captured[board.previewedCaptureIdx];
    e.capPreviewInfo.textContent =
      "Previewing " + (entry.width || 0) + "\u00d7"
      + (entry.height || 0) + "   \u2022   "
      + (board.previewedCaptureIdx + 1) + "/" + captured.length;
  } else {
    e.capPreviewInfo.textContent = "";
  }
}

function _computeCapturedInfo(item, captured) {
  const total = captured.length;
  const autoSent = !!(item && item.result && item.result.auto_sent);
  if (!autoSent) {
    return total + " image(s) \u2014 not yet sent";
  }
  const sendResults = (item.result.sent || []);
  const sentOk = sendResults.filter(s => s.success).length;
  if (sentOk === total) {
    return total + " image(s) \u2014 all auto-sent";
  }
  if (sentOk === 0) {
    return total + " image(s) \u2014 none auto-sent (check result)";
  }
  return total + " image(s) \u2014 " + sentOk + "/" + total + " auto-sent";
}

function _syncCapturedSection(item) {
  const e = _get();
  if (!e.capturedSection) return;

  const captured = (item && item.captured) || [];

  if (board.previewedCaptureIdx >= captured.length) {
    board.previewedCaptureIdx = -1;
    board.previewedCaptureImg = null;
  }

  if (captured.length === 0) {
    e.capturedSection.style.display = "none";
    if (e.capturedCount) e.capturedCount.textContent = "0";
    _capturedSig = null;
    return;
  }
  e.capturedSection.style.display = "";
  if (e.capturedCount) e.capturedCount.textContent = String(captured.length);

  const infoText = _computeCapturedInfo(item, captured);
  if (e.capturedInfo && e.capturedInfo.textContent !== infoText) {
    e.capturedInfo.textContent = infoText;
  }

  const sig = (board.selectedTaskId || "") + "||"
            + captured.map(c => c.hash || "").join("|");
  if (sig !== _capturedSig) {
    _capturedSig = sig;
    e.capturedList.innerHTML = "";
    for (let i = 0; i < captured.length; i++) {
      e.capturedList.appendChild(
        _makeCapturedThumb(item, i, captured[i])
      );
    }
  }

  _updateCapturedActiveState();
  _updateShowSourceButton();
  _updateCapPreviewInfo(captured);
}

/* ============================================================
   Multimask area cards
   ============================================================ */

let _mmAreasSig = null;

function _makeMmAreaCard(area, overridePrompt) {
  const card = document.createElement("div");
  card.className = "mmAreaCard";
  card.dataset.mmAreaId = area.id;

  const header = document.createElement("div");
  header.className = "mmAreaHeader";

  const swatch = document.createElement("span");
  swatch.className = "mmAreaSwatch";
  const hue = areaColorById(area.id);
  swatch.style.background = "rgb(" + hue.r + "," + hue.g + "," + hue.b + ")";
  header.appendChild(swatch);

  const name = document.createElement("span");
  name.className = "mmAreaName";
  name.textContent = area.name || area.id;
  header.appendChild(name);

  const dims = document.createElement("span");
  dims.className = "mmAreaDims";
  const m = area.mask || {};
  dims.textContent = (m.width || 0) + "\u00d7" + (m.height || 0);
  header.appendChild(dims);

  card.appendChild(header);

  const ta = document.createElement("textarea");
  ta.className = "mmAreaPrompt";
  ta.rows = 2;
  ta.spellcheck = false;
  ta.placeholder = "prompt for this area";
  ta.value = overridePrompt !== undefined
    ? overridePrompt
    : (area.prompt || "");
  ta.addEventListener("input", () => {
    const tid = board.selectedTaskId;
    if (!tid) return;
    const map = board.areaPromptOverrides[tid] || {};
    map[area.id] = ta.value;
    board.areaPromptOverrides[tid] = map;
  });
  card.appendChild(ta);

  return card;
}

function _syncMultimaskAreas(item) {
  const e = _get();
  if (!e.multimaskSection) return;

  const mm = item && item.multimask;
  if (!mm || !mm.state || !Array.isArray(mm.state.areas)) {
    e.multimaskSection.style.display = "none";
    _mmAreasSig = null;
    return;
  }
  e.multimaskSection.style.display = "";

  const areas = mm.state.areas;
  const tid = board.selectedTaskId;
  const overrides = (tid && board.areaPromptOverrides[tid]) || {};

  const url = mm.url || "?";
  const nMasks = Object.keys(mm.masks || {}).length;
  const infoText =
    "source: " + url + "\n"
    + areas.length + " area(s), " + nMasks + " mask(s) drawn";
  if (e.multimaskInfo && e.multimaskInfo.textContent !== infoText) {
    e.multimaskInfo.textContent = infoText;
    e.multimaskInfo.className = "";
  }

  const idsSig = (board.selectedTaskId || "") + "||"
               + areas.map(a => a.id).join("|");
  if (idsSig !== _mmAreasSig) {
    _mmAreasSig = idsSig;
    e.multimaskList.innerHTML = "";
    if (areas.length === 0) {
      const empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = "no areas in multimask";
      e.multimaskList.appendChild(empty);
    } else {
      for (const area of areas) {
        e.multimaskList.appendChild(
          _makeMmAreaCard(area, overrides[area.id]),
        );
      }
    }
  } else {
    for (const area of areas) {
      const card = e.multimaskList.querySelector(
        '[data-mm-area-id="' + area.id + '"]'
      );
      if (!card) continue;
      const ta = card.querySelector(".mmAreaPrompt");
      if (!ta || document.activeElement === ta) continue;
      const want = overrides[area.id] !== undefined
        ? overrides[area.id]
        : (area.prompt || "");
      if (ta.value !== want) ta.value = want;
    }
  }

  if (e.showMultimaskLabel) {
    e.showMultimaskLabel.style.display = "flex";
  }
  if (e.showMultimaskCb) {
    e.showMultimaskCb.checked = !!board.showMultimask;
  }
}

/* ============================================================
   Controlnets list (display-only)
   ============================================================ */

let _cnSig = null;

function _makeCnRow(entry, images) {
  const row = document.createElement("div");
  row.className = "cnRow";

  const imgMeta = entry.image || {};
  const hash = imgMeta.hash;
  const b64 = hash ? images[hash] : null;

  if (b64) {
    const thumb = document.createElement("img");
    thumb.className = "cnThumb";
    thumb.src = "data:image/png;base64," + b64;
    thumb.alt = entry.name || entry.id || "controlnet";
    row.appendChild(thumb);
  } else {
    const placeholder = document.createElement("div");
    placeholder.className = "cnThumb cnThumbEmpty";
    placeholder.textContent = "?";
    placeholder.title = "image not captured at intercept";
    row.appendChild(placeholder);
  }

  const info = document.createElement("div");
  info.className = "cnInfo";

  const name = document.createElement("span");
  name.className = "cnName";
  name.textContent = entry.name || entry.id || "(unnamed)";
  name.title = name.textContent;
  info.appendChild(name);

  const dims = document.createElement("span");
  dims.className = "cnDims";
  dims.textContent = (imgMeta.width || 0) + "\u00d7" + (imgMeta.height || 0);
  info.appendChild(dims);

  row.appendChild(info);
  return row;
}

function _syncControlnetsSection(item) {
  const e = _get();
  if (!e.controlnetsSection) return;

  const cn = item && item.controlnets;
  if (!cn || !cn.state || !Array.isArray(cn.state.controlnets)) {
    e.controlnetsSection.style.display = "none";
    _cnSig = null;
    return;
  }
  e.controlnetsSection.style.display = "";

  const entries       = cn.state.controlnets;
  const images        = cn.images || {};
  const applyEnabled  = cn.state.apply_enabled || {};
  const nApplyOn      = Object.values(applyEnabled)
                          .filter(v => v !== false).length;
  const nApplyTotal   = Object.keys(applyEnabled).length;
  const nImgs         = Object.keys(images).length;

  let infoText = "source: " + (cn.url || "?") + "\n"
               + entries.length + " preprocessor image(s), "
               + nImgs + " drawn";
  if (nApplyTotal > 0) {
    infoText += "\n" + nApplyOn + "/" + nApplyTotal
              + " apply node(s) enabled";
  }
  if (e.controlnetsInfo && e.controlnetsInfo.textContent !== infoText) {
    e.controlnetsInfo.textContent = infoText;
  }

  const entrySig = (board.selectedTaskId || "") + "||"
                 + entries.map(c => (c.image || {}).hash || "").join("|")
                 + "||" + nApplyOn + "/" + nApplyTotal
                 + "||" + nImgs;
  if (entrySig === _cnSig) return;
  _cnSig = entrySig;

  e.controlnetsList.innerHTML = "";
  if (entries.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty";
    empty.textContent =
      "no preprocessed images yet \u2014 click Preprocess in the "
      + "controlnets playground";
    e.controlnetsList.appendChild(empty);
    return;
  }

  for (const entry of entries) {
    e.controlnetsList.appendChild(_makeCnRow(entry, images));
  }
}

export function syncPanelFields() {
  const e = _get();
  const summary = board.tasks[board.selectedTaskId];
  const item    = board.selectedItem;

  _syncTaskList();
  _syncTaskInfo(item);
  _syncTaskPayload(item);
  _syncResult(item);
  _syncCapturedSection(item);
  _syncMultimaskAreas(item);
  _syncControlnetsSection(item);

  if (!(item && item.multimask)) {
    if (e.showMultimaskLabel) e.showMultimaskLabel.style.display = "none";
  }

  // Mode checkboxes — mirror board state (which the poll syncs from
  // server).  Skip focused checkbox so rapid toggles aren't stomped.
  if (e.captureModeCb && document.activeElement !== e.captureModeCb) {
    const want = !!board.captureMode;
    if (e.captureModeCb.checked !== want) e.captureModeCb.checked = want;
  }
  if (e.autoRunCb && document.activeElement !== e.autoRunCb) {
    const want = !!board.autoRun;
    if (e.autoRunCb.checked !== want) e.autoRunCb.checked = want;
  }

  const eff = effectiveStatus(summary);
  const canRun     = eff === "queued";
  const canDiscard = eff === "queued";
  if (e.runBtn)     e.runBtn.disabled     = !canRun;
  if (e.discardBtn) e.discardBtn.disabled = !canDiscard;
}
"""