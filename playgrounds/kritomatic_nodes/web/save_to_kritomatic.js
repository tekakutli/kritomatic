// kritomatic_nodes/web/save_to_kritomatic.js
//
// Frontend extension: adds “Save To Kritomatic” and “Save To Deeppeek”
// to the File menu.
//
// Both actions serialize the current graph in UI format (the same object
// ComfyUI’s Export produces via `app.graph.serialize()`), prompt for a
// filename, and POST to `/kritomatic/save_workflow`. The backend route
// lives in `kritomatic_workflows.py` and dispatches on the `target` field:
//
//   "kritomatic" -> <kritomatic repo>/data/comfy_panel/workflows/<filename>.json
//   "deeppeek"   -> <kritomatic repo>/kritomatic_xremap/scripts/comfy_workflow_ui/<filename>.json
//
// Loaded automatically because __init__.py exports WEB_DIRECTORY = "./web".

import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";


// ---------------------------------------------------------------------------
// Registration
// ---------------------------------------------------------------------------

app.registerExtension({
  name: "kritomatic.saveToKritomatic",

  commands: [
    {
      id: "kritomatic.saveToKritomatic",
      label: "Save To Kritomatic",
      function: () => saveWorkflow({
        target: "kritomatic",
        label: "Save To Kritomatic",
        promptVerb: "Kritomatic",
      }),
    },
    {
      id: "kritomatic.saveToDeeppeek",
      label: "Save To Deeppeek",
      function: () => saveWorkflow({
        target: "deeppeek",
        label: "Save To Deeppeek",
        promptVerb: "Deeppeek",
      }),
    },
  ],

  menuCommands: [
    {
      path: ["File"],
      // Listing both here makes them appear adjacent in the File menu,
      // with Kritomatic first and Deeppeek right after it.
      commands: [
        "kritomatic.saveToKritomatic",
        "kritomatic.saveToDeeppeek",
      ],
    },
  ],
});


// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function defaultFilename() {
  // 1. Primary: the modern workflow store exposes `filename` on the active tab.
  try {
    const active = app?.extensionManager?.workflow?.activeWorkflow;
    if (active && active.filename) {
      return String(active.filename).replace(/\.json$/i, "") + ".json";
    }
  } catch (_) { /* ignore */ }

  // 2. Fallback: parse the last segment of the active workflow's `path`.
  try {
    const active = app?.extensionManager?.workflow?.activeWorkflow;
    if (active && active.path) {
      const base = String(active.path).split("/").pop();
      if (base) return base.replace(/\.json$/i, "") + ".json";
    }
  } catch (_) { /* ignore */ }

  // 3. Last resort: the generic name.
  return "workflow.json";
}


function notifySuccess(label, detail) {
  // Prefer the modern toast API; otherwise just log.
  try {
    const toast = app?.extensionManager?.toast;
    if (toast && typeof toast.add === "function") {
      toast.add({
        severity: "success",
        summary: label,
        detail,
        life: 3000,
      });
      return;
    }
  } catch (_) { /* ignore */ }
  console.log("[Kritomatic] (" + label + ") " + detail);
}


function notifyError(label, message) {
  console.error("[Kritomatic] (" + label + ") " + message);
  try {
    alert(label + " failed:\n" + message);
  } catch (_) { /* ignore */ }
}


// ---------------------------------------------------------------------------
// Command implementation
// ---------------------------------------------------------------------------

async function saveWorkflow({ target, label, promptVerb }) {
  // 1. Filename prompt (mirrors Export’s “ask the user for a name”).
  let filename;
  try {
    filename = prompt(
      "Save workflow to " + promptVerb + " as:",
      defaultFilename(),
    );
  } catch (e) {
    notifyError(label, "could not open filename prompt: " + e);
    return;
  }
  if (filename === null) return; // user cancelled
  filename = filename.trim();
  if (!filename) {
    notifyError(label, "filename cannot be empty");
    return;
  }

  // 2. Serialize the graph in UI format — same object “Export” produces.
  let workflow;
  try {
    workflow = app.graph.serialize();
  } catch (e) {
    notifyError(label, "could not serialize graph: " + e);
    return;
  }
  if (!workflow || typeof workflow !== "object" || !Array.isArray(workflow.nodes)) {
    notifyError(label, "serialized workflow is not UI format (missing `nodes` array)");
    return;
  }

  // 3. POST to the ComfyUI route registered by kritomatic_workflows.py.
  //    The `target` field selects the destination directory.
  let resp;
  try {
    resp = await api.fetchApi("/kritomatic/save_workflow", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename, workflow, target }),
    });
  } catch (e) {
    notifyError(label, "network error: " + e);
    return;
  }

  let data = null;
  try {
    data = await resp.json();
  } catch (_) { /* non-JSON body */ }

  if (!resp.ok || !data || !data.success) {
    const msg = (data && data.message) || `HTTP ${resp.status}`;
    notifyError(label, msg);
    return;
  }

  notifySuccess(
    label,
    `saved ${data.filename} (${data.nodes} nodes, ${data.links} links)`,
  );
}