"""
tbox_scene.py — save and load the board.

SCENE CONTENTS
==============
    sceneVersion  2
    type          "glyphforge_scene"  (also accepts "text_boxes_scene"
                                       on load)
    board         defaultWidth, gridGap, showWordBoxes, boardScale,
                  formatBundles
    view          zoom, panX, panY
    items         per-item { id, bx, by, bw, bh, bz,
                             paragraphFormatId, characterRanges }

Format bundles are persisted so a saved board reloads with the same
bundles and item assignments.  Character-range assignments are saved
per item.
"""

SCENE_JS = r"""
import {
  board, view, _rebaseAllItems, _computeBoardScale,
} from "./tbox_core.js";
import { syncItemList } from "./tbox_panel_lists.js";
import { _syncEditor, syncPanelSliders } from "./tbox_panel_fields.js";
import { pgkitNotifyAll } from "./pgkit/remote_client.js";
import { flashStatus } from "./pgkit/panel_core.js";

const SCENE_VERSION = 2;
const SCENE_TYPE    = "glyphforge_scene";
const LEGACY_TYPE   = "text_boxes_scene";
const SCENE_FILE    = "glyphforge_scene.json";

const DEFAULT_FORMAT = {
  fontFamily: "sans-serif", fontSize: 12, color: "#000000",
  alignment: "left", rotationDeg: 0,
  lineHeight: null, letterSpacing: 0,
  fontWeight: "normal", fontStyle: "normal",
  strokeColor: "", strokeWidth: 0, inlineSize: 0,
};

export function buildBoardScene() {
  return {
    sceneVersion: SCENE_VERSION,
    type:         SCENE_TYPE,
    generatedAt:  new Date().toISOString(),
    board: {
      defaultWidth:  board.defaultWidth,
      gridGap:       board.gridGap,
      showWordBoxes: board.showWordBoxes,
      boardScale:    board.scale,
      formatBundles: (board.formatBundles || []).map(b => ({
        id:     b.id,
        name:   b.name,
        mode:   b.mode,
        format: { ...b.format },
      })),
    },
    view: { zoom: view.zoom, panX: view.panX, panY: view.panY },
    items: board.items.map(it => ({
      id: it.id, bx: it.bx, by: it.by, bw: it.bw, bh: it.bh, bz: it.bz,
      paragraphFormatId: it.paragraphFormatId || "",
      characterRanges:   it.characterRanges || [],
    })),
  };
}

export function saveBoardJSON() {
  const text = JSON.stringify(buildBoardScene(), null, 2);
  const url  = "data:application/json;charset=utf-8," + encodeURIComponent(text);
  const a = document.createElement("a");
  a.href = url;
  a.download = SCENE_FILE;
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  flashStatus("saved " + board.items.length + " item(s)", "ok");
}

export function applyBoardScene(data) {
  if (!data || typeof data !== "object") throw new Error("not an object");
  if (data.type && data.type !== SCENE_TYPE && data.type !== LEGACY_TYPE) {
    throw new Error("wrong type '" + data.type + "'");
  }
  if (data.sceneVersion !== SCENE_VERSION) {
    throw new Error("unsupported sceneVersion " + data.sceneVersion);
  }

  if (data.board) {
    if (typeof data.board.defaultWidth === "number") board.defaultWidth = data.board.defaultWidth;
    if (typeof data.board.gridGap === "number") board.gridGap = data.board.gridGap;
    if (typeof data.board.showWordBoxes === "boolean") board.showWordBoxes = data.board.showWordBoxes;
    if (typeof data.board.boardScale === "number") board.scale = data.board.boardScale;
    else board.scale = _computeBoardScale();

    if (Array.isArray(data.board.formatBundles)) {
      board.formatBundles = data.board.formatBundles.map(b => ({
        id:     b.id,
        name:   b.name,
        mode:   b.mode || "paragraph",
        format: { ...DEFAULT_FORMAT, ...b.format },
      }));
    }
  }
  if (data.view) {
    if (typeof data.view.zoom === "number") view.zoom = data.view.zoom;
    if (typeof data.view.panX === "number") view.panX = data.view.panX;
    if (typeof data.view.panY === "number") view.panY = data.view.panY;
  }

  const savedBz = new Map();
  const savedBundleAssignments = new Map();
  for (const s of (data.items || [])) {
    if (s && s.id && typeof s.bz === "number") savedBz.set(s.id, s.bz);
    if (s && s.id) {
      savedBundleAssignments.set(s.id, {
        paragraphFormatId: s.paragraphFormatId || "",
        characterRanges:   Array.isArray(s.characterRanges) ? s.characterRanges : [],
      });
    }
  }
  for (const it of board.items) {
    const bz = savedBz.get(it.id);
    if (typeof bz === "number") it.bz = bz;

    const assignment = savedBundleAssignments.get(it.id);
    if (assignment) {
      it.paragraphFormatId = assignment.paragraphFormatId;
      it.characterRanges   = assignment.characterRanges;
    }
  }

  let maxZ = 0;
  for (const it of board.items) if (it.bz > maxZ) maxZ = it.bz;
  board.nextZ = Math.max(board.nextZ, maxZ + 1);

  _rebaseAllItems();

  const wb = document.getElementById("wordBoxToggle");
  if (wb) wb.checked = !!board.showWordBoxes;

  syncPanelSliders();
  syncItemList();
  _syncEditor();
  import("./tbox_dispatch.js").then(m => m.draw()).catch(() => {});
  pgkitNotifyAll();
}

export async function loadBoardFromText(text) {
  let data;
  try { data = JSON.parse(text); }
  catch (e) { flashStatus("Load failed: not valid JSON", "bad"); return false; }

  try { applyBoardScene(data); }
  catch (e) { flashStatus("Load failed: " + e.message, "bad"); return false; }

  const m = await import("./tbox_krita.js");
  await m.refreshFromKrita();
  try { applyBoardScene(data); }
  catch (e) { /* already reported */ }

  flashStatus("loaded " + board.items.length + " item(s)", "ok");
  return true;
}

let _boardFileInput = null;
function _installBoardFileInput() {
  if (_boardFileInput) return _boardFileInput;
  const inp = document.createElement("input");
  inp.type = "file";
  inp.accept = "application/json,.json";
  inp.style.display = "none";
  inp.addEventListener("change", (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      loadBoardFromText(String(reader.result || ""));
      inp.value = "";
    };
    reader.onerror = () => {
      flashStatus("Load failed: could not read file", "bad");
      inp.value = "";
    };
    reader.readAsText(file);
  });
  document.body.appendChild(inp);
  _boardFileInput = inp;
  return inp;
}

export function promptLoadBoard() {
  _installBoardFileInput().click();
}
"""