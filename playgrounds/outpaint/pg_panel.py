"""Panel: area size scrub inputs, generated stack, send-to-krita,
refresh, krita check.

The Krita status check button is wired by `installKritaStatusCheck`
from pgruntime; this file no longer installs a local
`_kritaStatusAction`.

Everything else is outpaint-specific and stays local:

  · `_installAreaInputs` — area-dims scrub inputs wired to
    `setAreaDims` (drag-to-scrub, shift-snap to 8 px)

  · `_renderGeneratedStack` — thumbnail grid driven by
    `board.generatedStack` (wrapping grid with `overflow-y: auto`)

  · `_sendToKritaAction` — creates a new Krita document from the
    currently-previewed stack entry

  · `_fitAreaIfOverflow` — one-shot boot auto-fit

None of these generalize across playgrounds.
"""

PANEL_JS = r"""
 import {
   board, view, setAreaDims, resetViewerToFit,
   clampPan,
   pushGeneratedToStack,
   previewGenerated, previewSource, deleteFromStack,
   getPreviewed, bufferIsGenerated,
 } from "./pg_state.js";
 import { VIEW_ZOOM_MIN } from "./pg_tuning.js";
 import {
   fetchActiveState, sendToKrita,
 } from "./pg_client.js";
 import { fetchSelectedLayer } from "./pg_autosync.js";
 import {
   makeKritaClient, installKritaStatusCheck,
 } from "./pgruntime/js/daemon_client.js";
 import { flashStatus } from "./pgkit/panel_core.js";
 import { _installScrubInput } from "./pgkit/panel_core.js";

 const PLAYGROUND_ID = "outpaint";
 const SLOT_ID       = "@thecanvas";

 /* ============================================================
    Krita status check
    ============================================================ */

 const _kritaStatusClient = makeKritaClient();
 const _kritaCheck = installKritaStatusCheck({
   client:   _kritaStatusClient,
   buttonId: "kritaCheckBtn",
   statusId: "kritaStatus",
   labelOk:  "\u2713 reachable",
   labelBad: "\u2717 not reachable",
 });

 let _lastStackKey = "";

 /* ============================================================
    Panel sync
    ============================================================ */

 export function syncPanelFields() {
   const e = {
     imageInfo:   document.getElementById("imageInfo"),
     areaW:       document.getElementById("areaW"),
     areaH:       document.getElementById("areaH"),
   };

   if (e.imageInfo) {
     const mode = bufferIsGenerated()
       ? "gen " + board.previewIndex
       : "src";
     const text = board.areaImageEl
       ? "area " + board.areaWidth + "\u00d7" + board.areaHeight
         + "   \u00b7   " + mode
         + " " + board.areaImageW + "\u00d7" + board.areaImageH
         + "   [" + String(board.areaImageHash).slice(0, 8) + "\u2026]"
       : "area " + board.areaWidth + "\u00d7" + board.areaHeight
         + "   \u00b7   no image";
     if (e.imageInfo.textContent !== text) e.imageInfo.textContent = text;
   }

   if (e.areaW && document.activeElement !== e.areaW) {
     const want = String(board.areaWidth);
     if (e.areaW.value !== want) e.areaW.value = want;
   }
   if (e.areaH && document.activeElement !== e.areaH) {
     const want = String(board.areaHeight);
     if (e.areaH.value !== want) e.areaH.value = want;
   }
 }

 /* ============================================================
    Boot auto-fit (one-shot, only if area overflows window)
    ============================================================ */

 function _fitAreaIfOverflow() {
   const cw = window.innerWidth, ch = window.innerHeight;
   const pad = 40;
   const sx = (cw - 2 * pad) / board.areaWidth;
   const sy = (ch - 2 * pad) / board.areaHeight;
   const fit = Math.min(sx, sy);
   if (fit >= 1) return;
   view.zoom = Math.max(VIEW_ZOOM_MIN, fit);
   view.panX = 0;
   view.panY = 0;
   clampPan();
 }

 /* ============================================================
    Area size scrub inputs
    ============================================================ */

 function _installAreaInputs() {
   const wEl = document.getElementById("areaW");
   const hEl = document.getElementById("areaH");

   if (wEl) {
     wEl.value = String(board.areaWidth);
     _installScrubInput(wEl, {
       rate: 1,
       snapStep: 8,
       read: () => board.areaWidth,
       write: (raw, drag) => {
         const v = parseInt(String(raw), 10);
         if (!isFinite(v)) return;
         const clamped = Math.max(8, Math.min(16384, v));
         const actual = setAreaDims(clamped, board.areaHeight);
         if (document.activeElement !== wEl) wEl.value = String(actual.w);
         if (hEl && document.activeElement !== hEl) hEl.value = String(actual.h);
       },
     });
   }

   if (hEl) {
     hEl.value = String(board.areaHeight);
     _installScrubInput(hEl, {
       rate: 1,
       snapStep: 8,
       read: () => board.areaHeight,
       write: (raw, drag) => {
         const v = parseInt(String(raw), 10);
         if (!isFinite(v)) return;
         const clamped = Math.max(8, Math.min(16384, v));
         const actual = setAreaDims(board.areaWidth, clamped);
         if (wEl && document.activeElement !== wEl) wEl.value = String(actual.w);
         if (document.activeElement !== hEl) hEl.value = String(actual.h);
       },
     });
   }
 }

 /* ============================================================
    Generated-stack rendering
    ============================================================ */

 export function _renderGeneratedStack() {
   const strip   = document.getElementById("genStrip");
   const empty   = document.getElementById("genEmpty");
   const countEl = document.getElementById("genCount");
   if (!strip || !empty) return;

   const stack = board.generatedStack;
   const key = stack.map(e => e.id).join(",") + "|" + board.previewIndex;
   if (key === _lastStackKey) {
     _updateSendBtn();
     return;
   }
   _lastStackKey = key;

   if (countEl) countEl.textContent = String(stack.length);

   if (stack.length === 0) {
     empty.style.display = "";
     strip.style.display = "none";
     strip.innerHTML = "";
     _updateSendBtn();
     _updatePreviewInfo();
     return;
   }
   empty.style.display = "none";
   strip.style.display = "grid";

   strip.innerHTML = "";
   for (let i = 0; i < stack.length; i++) {
     const entry = stack[i];
     const div = document.createElement("div");
     div.className = "gen-thumb" + (i === board.previewIndex ? " active" : "");
     div.title = entry.width + "\u00d7" + entry.height
       + "   \u2022   click to preview";

     const img = document.createElement("img");
     img.src = entry.dataUrl;
     img.alt = "";
     img.draggable = false;
     div.appendChild(img);

     const del = document.createElement("button");
     del.className = "del";
     del.textContent = "\u00d7";
     del.title = "Delete from stack";
     del.addEventListener("click", (ev) => {
       ev.stopPropagation();
       _deleteAction(i);
     });
     div.appendChild(del);

     div.addEventListener("click", () => _previewAction(i));
     strip.appendChild(div);
   }

   _updateSendBtn();
   _updatePreviewInfo();
 }

 function _updatePreviewInfo() {
   const el = document.getElementById("previewInfo");
   if (!el) return;
   if (board.previewIndex >= 0
       && board.previewIndex < board.generatedStack.length) {
     const e = board.generatedStack[board.previewIndex];
     el.textContent = "Previewing " + e.width + "\u00d7" + e.height
       + "   \u2022   " + (board.previewIndex + 1)
       + "/" + board.generatedStack.length;
   } else if (board.generatedStack.length > 0) {
     el.textContent = "Showing @thecanvas (click a thumbnail to preview)";
   } else {
     el.textContent = "";
   }
 }

 function _updateSendBtn() {
   const btn = document.getElementById("sendToKritaBtn");
   const showSrc = document.getElementById("showSourceBtn");
   const entry = getPreviewed();
   if (btn) {
     btn.disabled = !entry;
     btn.textContent = entry
       ? "\u2192 Send " + entry.width + "\u00d7" + entry.height
         + " to Krita"
       : "\u2192 Send to Krita";
   }
   if (showSrc) {
     showSrc.style.display = (board.previewIndex >= 0) ? "" : "none";
   }
 }

 /* ============================================================
    Stack actions
    ============================================================ */

 function _previewAction(idx) { previewGenerated(idx); }
 function _deleteAction(idx)  { deleteFromStack(idx); }
 function _showSourceAction() { previewSource(); }

 /* ============================================================
    Buttons
    ============================================================ */

 async function _refreshCanvasAction() {
   flashStatus("refreshing " + SLOT_ID + "\u2026", "");
   const state = await fetchActiveState();
   if (!state || state.daemon_reachable === false) {
     flashStatus(SLOT_ID + " refresh failed: daemon unreachable", "bad");
     return;
   }
   const playgrounds = (state.data && state.data.playgrounds) || [];
   const entry = playgrounds.find(p => p.id === PLAYGROUND_ID);
   const slots = (entry && entry.layer_slots) || [];
   const slot = slots.find(s => s.id === SLOT_ID);
   if (!slot) {
     flashStatus(SLOT_ID + " not registered", "warn");
     return;
   }
   const selector = slot.selector
     || { source: "active", layer_name: null };
   await fetchSelectedLayer(selector);
 }

 async function _sendToKritaAction() {
   const entry = getPreviewed();
   if (!entry) {
     flashStatus(
       "no generated image selected \u2014 click a thumbnail first",
       "warn",
     );
     return;
   }
   if (!entry.b64) {
     flashStatus("selected entry has no image data", "bad");
     return;
   }

   if (typeof console !== "undefined" && console.log) {
     console.log(
       "[send_to_krita] hash=" + String(entry.hash).slice(0, 12)
       + " size=" + entry.width + "x" + entry.height
       + " b64_len=" + entry.b64.length
     );
   }

   flashStatus("sending to Krita\u2026", "");
   const res = await sendToKrita(
     entry.b64, entry.width, entry.height, undefined,
   );
   if (!res || !res.success) {
     flashStatus(
       "send to krita failed: "
       + ((res && res.message) || "unknown"),
       "bad",
     );
     return;
   }
   flashStatus(
     "created new document: "
     + (res.doc_name || "?")
     + " (" + (res.width || "?") + "\u00d7" + (res.height || "?") + ")",
     "ok",
   );
 }

 /* ============================================================
    Install
    ============================================================ */

 export function installPanelBindings() {
   const ids = {
     refresh:    "refreshCanvasBtn",
     send:       "sendToKritaBtn",
     showSource: "showSourceBtn",
   };
   const el = {};
   for (const k in ids) el[k] = document.getElementById(ids[k]);

   if (el.refresh)    el.refresh.addEventListener("click", _refreshCanvasAction);
   if (el.send)       el.send.addEventListener("click", _sendToKritaAction);
   if (el.showSource) el.showSource.addEventListener("click", _showSourceAction);

   // Krita status check button is wired by installKritaStatusCheck().

   window.addEventListener("pg:stackChanged", () => {
     _renderGeneratedStack();
   });

   _installAreaInputs();
   _renderGeneratedStack();
   _updateSendBtn();

   resetViewerToFit();
   _fitAreaIfOverflow();
 }

 export function layoutBootSync() {
   syncPanelFields();
   _kritaCheck();
 }

 export function onDrawComplete() {
   syncPanelFields();
 }
 """