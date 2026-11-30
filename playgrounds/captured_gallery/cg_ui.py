"""Gallery grid rendering, polling, and per-capture actions.

OPTIMIZATION (why this file is bigger than v1)
==============================================
V1 did `container.innerHTML = ""` and rebuilt every generation card
on every 3s poll.  That destroyed and recreated every `<img>`, which
produced a visible blink (thumbnails vanish, then staggered b64
fetches resolve, then they reappear).  Two independent issues:

  1. **No client-side caching of b64s.**  Every poll refetched every
     thumbnail from the interceptor.  With 10 generations × 4 captures
     = 40 HTTP requests per poll = 40 pending fetches at any moment.

  2. **No DOM diffing.**  Even if the data were cached, recreating
     the `<img>` element every poll still produced a flash: empty
     `src` → fetch resolve → set `src` → paint.

The fix has three layers:

  · `_imgCache` — b64 strings keyed by "taskId|hash".  Once a capture
    has been fetched, its b64 is served from memory on every
    subsequent render.

  · `_genNodes` — the DOM node for each generation, keyed by taskId,
    plus the signature that produced it.  A generation whose
    signature (`workflow | source | status | hash-list`) is unchanged
    is NOT touched.  The empty `innerHTML = ""` is gone.

  · `_applyCapturedImage` — for cache-hit rebuilds (a generation
    whose captured list changed but whose surviving captures were
    already fetched), set `src` **synchronously** before the img is
    appended.  The browser paints the content on the first frame;
    there is no intermediate empty state.  Cache misses fade in over
    100 ms, so first-load batches look polished rather than popping.

Additional details:

  · `_imgInFlight` deduplicates concurrent fetches of the same key.
    Relevant only when a rebuild races a fetch (rare, but free to
    handle).

  · DOM reordering after reconciliation walks the tasks array and
    calls `insertBefore` only when a node is out of position.  Steady-
    state polls touch zero DOM nodes.

  · `_setStatus` and `_showBanner` skip the write when the text is
    unchanged.  Reduces pointless style recomputation on each poll.

  · Empty-state is tracked via `_emptyEl` so transitioning
    non-empty → empty and empty → non-empty doesn't clobber the
    container.

  · On generation removal (interceptor GC, or the user deletes the
    last capture of a generation), that generation's b64s are purged
    from `_imgCache`.  Cache size tracks live gallery size.

  · On intra-generation deletion (one capture removed, generation
    survives), the rebuild path compares old vs new hash lists and
    purges only the b64s for gone hashes.  Surviving captures hit the
    cache during the rebuild → synchronous `src` → no flash.

Send and Delete keep their exact behavior: disable the button during
flight, disable with confirm for Delete, restore on completion,
refresh the grid on success so the counter in the generation header
updates immediately.

Failure handling is unchanged: 3 consecutive poll failures show the
error banner above the grid; the streak resets on the next success.
"""

UI_JS = r"""
import {
  galleryList, galleryCapturedImage, gallerySendCaptured,
  galleryDeleteCaptured,
} from "./cg_client.js";

const POLL_MS = 3000;

/* ==========================================================================
   MODULE STATE
   ========================================================================== */

let _pollTimer    = null;
let _pollInFlight = false;
let _pollFailures = 0;

/* Client-side b64 cache.  Key: "taskId|hash".  Value: base64 string.
   Populated on first fetch of a capture, served from memory on every
   subsequent render.  Purged when a generation disappears from the
   poll response, or when a specific capture is deleted from a
   surviving generation. */
const _imgCache = new Map();

/* In-flight deduplication.  Key: "taskId|hash".  Value: Promise<b64>.
   Two imgs for the same capture (e.g., a rebuild racing a fetch)
   share one network request. */
const _imgInFlight = new Map();

/* Rendered generation cards.  Key: taskId.  Value: { el, sig, hashes }.
   `sig` is the signature that produced `el`; `hashes` is the list of
   capture hashes that `el`'s b64s were loaded with, used to purge the
   cache when the list shrinks. */
const _genNodes = new Map();

/* Placeholder div shown when the interceptor has no captures. */
let _emptyEl = null;

/* Guarded status / banner writes — avoid DOM churn on steady state. */
let _lastStatus = { text: "loading\u2026", cls: "" };
let _bannerVisible = false;

/* ==========================================================================
   STATUS / BANNER — guard against no-op writes
   ========================================================================== */

function _setStatus(text, cls) {
  const el = document.getElementById("status");
  if (!el) return;
  const c = cls || "";
  if (_lastStatus.text === text && _lastStatus.cls === c) return;
  _lastStatus.text = text;
  _lastStatus.cls  = c;
  el.textContent = text;
  el.className   = c;
}

function _showBanner(text) {
  const el = document.getElementById("errorBanner");
  if (!el) return;
  if (_bannerVisible && el.textContent === text) return;
  el.textContent = text;
  el.style.display = "block";
  _bannerVisible = true;
}

function _hideBanner() {
  const el = document.getElementById("errorBanner");
  if (!el) return;
  if (!_bannerVisible) return;
  el.style.display = "none";
  _bannerVisible = false;
}

/* ==========================================================================
   FETCH + CACHE
   ========================================================================== */

function _fetchB64(key, taskId, index) {
  const cached = _imgCache.get(key);
  if (cached !== undefined) return Promise.resolve(cached);

  let p = _imgInFlight.get(key);
  if (p) return p;

  p = galleryCapturedImage(taskId, index).then(res => {
    if (res.success && res.b64) {
      _imgCache.set(key, res.b64);
      return res.b64;
    }
    throw new Error(res.message || "fetch failed");
  }).finally(() => {
    _imgInFlight.delete(key);
  });

  _imgInFlight.set(key, p);
  return p;
}

/* ==========================================================================
   IMG APPLICATION — synchronous on cache hit, fade-in on first load
   ========================================================================== */

function _applyCapturedImage(taskId, index, hash, img) {
  const key = taskId + "|" + hash;
  const cached = _imgCache.get(key);

  if (cached !== undefined) {
    /* Cache hit: set src before any paint, no fade.  This is the
       rebuild path — the generation changed but this capture was
       already seen.  Synchronous so the img has content on the
       very first frame after insertion. */
    img.src = "data:image/png;base64," + cached;
    return;
  }

  /* Cache miss: first load of this capture.  Fade in so a batch
     of new captures appearing together (first load, or a fresh
     generation) looks smooth rather than 40 simultaneous pops. */
  img.style.opacity = "0";
  img.style.transition = "opacity 0.10s ease";

  _fetchB64(key, taskId, index).then(b64 => {
    if (!img.isConnected) return;
    img.src = "data:image/png;base64," + b64;
    img.style.opacity = "1";
  }).catch(() => {
    if (!img.isConnected) return;
    img.alt = "?";
    img.style.transition = "none";
    img.style.opacity = "0.35";
  });
}

/* ==========================================================================
   POLL
   ========================================================================== */

async function refresh() {
  if (_pollInFlight) return;
  _pollInFlight = true;

  try {
    const res = await galleryList();

    if (!res.success) {
      _pollFailures += 1;
      _setStatus(
        "interceptor unreachable: " + (res.message || "?"),
        "bad"
      );
      if (_pollFailures >= 3) {
        _showBanner(
          "Could not reach the interceptor: "
            + (res.message || "unknown error")
            + " — check that it is running on port 8775."
        );
      }
      return;
    }

    _pollFailures = 0;
    _hideBanner();

    const tasks = res.tasks || [];
    const total = tasks.reduce(
      (s, t) => s + ((t.captured && t.captured.length) || 0), 0,
    );

    renderGrid(tasks);

    _setStatus(
      tasks.length + " generation(s), " + total + " capture(s)",
      "ok"
    );
  } finally {
    _pollInFlight = false;
  }
}

/* ==========================================================================
   SIGNATURE
   ==========================================================================
   What defines a generation's visual identity:

     · workflow_name / source_label  → title
     · status                        → meta suffix (only when not "done")
     · captured hash list            → the tiles

   `received_at` is immutable per task (set once at intake) and is
   shown in the meta line, but does NOT need to be in the sig — it
   can never change.  Same for `task_id` (the outer key). */

function _genSig(task) {
  return JSON.stringify([
    task.workflow_name || "",
    task.source_label  || "",
    task.status        || "",
    (task.captured || []).map(c => c.hash || ""),
  ]);
}

/* ==========================================================================
   GRID RENDERING
   ========================================================================== */

function _fmtTime(sec) {
  try {
    return new Date(sec * 1000).toLocaleString();
  } catch (_) {
    return "?";
  }
}

function renderGrid(tasks) {
  const container = document.getElementById("gridContainer");
  if (!container) return;

  /* ---- Empty state ---- */
  if (tasks.length === 0) {
    /* Tear down every generation card and purge its cached b64s.  The
       interceptor is genuinely empty (success:true + zero tasks),
       which is a definitive "no captures" — clearing the cache is
       correct and frees memory. */
    for (const [tid, entry] of _genNodes) {
      entry.el.remove();
      for (const h of entry.hashes) {
        _imgCache.delete(tid + "|" + h);
      }
    }
    _genNodes.clear();

    if (!_emptyEl) {
      _emptyEl = document.createElement("div");
      _emptyEl.className = "empty";
      _emptyEl.textContent =
        "No captured generations yet. Run something in the interceptor "
        + "to populate this gallery.";
      container.appendChild(_emptyEl);
    }
    return;
  }

  /* ---- Non-empty: remove the placeholder if it was showing ---- */
  if (_emptyEl) {
    _emptyEl.remove();
    _emptyEl = null;
  }

  /* ---- Reconcile: rebuild only changed generations ---- */
  const seen = new Set();

  for (const task of tasks) {
    seen.add(task.task_id);
    const sig   = _genSig(task);
    const entry = _genNodes.get(task.task_id);

    if (entry && entry.sig === sig) {
      /* Unchanged — leave the DOM node and its img elements alone. */
      continue;
    }

    const newEl     = _buildGeneration(task);
    const newHashes = task.captured.map(c => c.hash || "");

    if (entry) {
      /* Generation exists but changed: purge b64s for any hashes
         that were removed (intra-generation deletion), then swap
         the DOM node.  Survivors hit the cache synchronously. */
      const keep = new Set(newHashes);
      for (const oldHash of entry.hashes) {
        if (!keep.has(oldHash)) {
          _imgCache.delete(task.task_id + "|" + oldHash);
        }
      }
      entry.el.replaceWith(newEl);
      entry.el     = newEl;
      entry.sig    = sig;
      entry.hashes = newHashes;
    } else {
      /* New generation — will be positioned by the reorder pass. */
      _genNodes.set(task.task_id, {
        el: newEl, sig, hashes: newHashes,
      });
    }
  }

  /* ---- Remove cards for tasks that disappeared ---- */
  for (const [tid, entry] of _genNodes) {
    if (seen.has(tid)) continue;
    entry.el.remove();
    for (const h of entry.hashes) {
      _imgCache.delete(tid + "|" + h);
    }
    _genNodes.delete(tid);
  }

  /* ---- Reorder: walk tasks array, touch DOM only when out of order ---- */
  let prev = null;
  for (const task of tasks) {
    const entry = _genNodes.get(task.task_id);
    if (!entry) continue;

    if (prev) {
      const want = prev.nextElementSibling;
      if (want !== entry.el) {
        container.insertBefore(entry.el, want);
      }
    } else {
      const want = container.firstElementChild;
      if (want !== entry.el) {
        container.insertBefore(entry.el, want);
      }
    }
    prev = entry.el;
  }
}

/* ==========================================================================
   GENERATION CARD
   ========================================================================== */

function _buildGeneration(task) {
  const gen = document.createElement("div");
  gen.className = "generation";

  const header = document.createElement("div");
  header.className = "generation-header";

  const title = document.createElement("div");
  title.className = "generation-title";
  title.textContent = (
    task.workflow_name
      || task.source_label
      || "(unnamed generation)"
  );
  header.appendChild(title);

  const meta = document.createElement("div");
  meta.className = "generation-meta";
  const shortId = (task.task_id || "").slice(0, 8) || "?";
  const statusSuffix = (
    task.status && task.status !== "done" ? ("  ·  " + task.status) : ""
  );
  meta.textContent = _fmtTime(task.received_at)
                   + "  ·  " + shortId
                   + "  ·  " + task.captured.length + " capture(s)"
                   + statusSuffix;
  header.appendChild(meta);

  gen.appendChild(header);

  const grid = document.createElement("div");
  grid.className = "capture-grid";
  for (let i = 0; i < task.captured.length; i++) {
    grid.appendChild(_buildCapture(task, i));
  }
  gen.appendChild(grid);

  return gen;
}

function _buildCapture(task, idx) {
  const entry = task.captured[idx];

  const wrap = document.createElement("div");
  wrap.className = "capture";

  /* Thumbnail */
  const imgWrap = document.createElement("div");
  imgWrap.className = "capture-imgwrap";
  const img = document.createElement("img");
  img.className = "capture-img";
  img.alt = entry.name || "captured";
  imgWrap.appendChild(img);
  wrap.appendChild(imgWrap);

  _applyCapturedImage(task.task_id, idx, entry.hash || "", img);

  /* Dimensions label */
  const label = document.createElement("div");
  label.className = "capture-label";
  label.textContent = (entry.width || 0) + "\u00d7" + (entry.height || 0);
  wrap.appendChild(label);

  /* Actions */
  const actions = document.createElement("div");
  actions.className = "capture-actions";

  const sendBtn = document.createElement("button");
  sendBtn.className = "btn-send";
  sendBtn.textContent = "\u2192";
  sendBtn.title = "Send to active Krita document (repeatable)";
  sendBtn.addEventListener("click",
    () => _onSend(task.task_id, idx, sendBtn));
  actions.appendChild(sendBtn);

  const delBtn = document.createElement("button");
  delBtn.className = "btn-delete";
  delBtn.textContent = "\u00d7";
  delBtn.title = "Delete this capture from the interceptor's list";
  delBtn.addEventListener("click",
    () => _onDelete(task.task_id, idx, delBtn));
  actions.appendChild(delBtn);

  wrap.appendChild(actions);
  return wrap;
}

/* ==========================================================================
   ACTIONS
   ========================================================================== */

async function _onSend(taskId, idx, btn) {
  if (btn.disabled) return;
  btn.disabled = true;
  const orig = btn.textContent;
  btn.textContent = "\u2026";
  try {
    const res = await gallerySendCaptured(taskId, idx);
    if (res.success) {
      const names = (res.layer_names || []).join(", ") || "(ok)";
      _setStatus("sent \u2192 " + names, "ok");
    } else {
      _setStatus("send failed: " + (res.message || "unknown"), "bad");
    }
  } finally {
    btn.disabled = false;
    btn.textContent = orig;
  }
}

async function _onDelete(taskId, idx, btn) {
  if (btn.disabled) return;
  if (!confirm(
    "Delete this captured image from the interceptor's list?\n\n"
    + "This cannot be undone."
  )) return;
  btn.disabled = true;
  const orig = btn.textContent;
  btn.textContent = "\u2026";
  try {
    const res = await galleryDeleteCaptured(taskId, idx);
    if (res.success) {
      _setStatus(
        "deleted \u00b7 " + res.remaining + " remaining in that generation",
        "ok"
      );
      /* Immediate refresh so the counter in the header updates and
         the tile disappears without waiting for the next 3s tick. */
      refresh();
    } else {
      _setStatus("delete failed: " + (res.message || "unknown"), "bad");
    }
  } finally {
    btn.disabled = false;
    btn.textContent = orig;
  }
}

/* ==========================================================================
   INSTALL
   ========================================================================== */

export function installUI() {
  const refreshBtn = document.getElementById("refreshBtn");
  if (refreshBtn) refreshBtn.addEventListener("click", refresh);

  refresh();

  if (_pollTimer) clearInterval(_pollTimer);
  _pollTimer = setInterval(() => {
    if (document.visibilityState !== "visible") return;
    refresh();
  }, POLL_MS);
}
"""