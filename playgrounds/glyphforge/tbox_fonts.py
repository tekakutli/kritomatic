"""
tbox_fonts.py — font list fetch + picker popover.

Exports: `loadFonts`, `fontsLoaded`, `allFonts`, `showFontPicker`.
"""

FONTS_JS = r"""
/* Font list + picker popover. */

let _allFonts = [];
let _loaded   = false;
let _loading  = null;

export async function loadFonts() {
  if (_loaded) return _allFonts;
  if (_loading) return _loading;

  _loading = (async () => {
    try {
      const res = await fetch("/fonts", {
        method:  "POST",
        headers: { "Content-Type": "application/json" },
        body:    "{}",
      });
      const data = await res.json();
      if (data && data.success && Array.isArray(data.fonts)) {
        _allFonts = data.fonts;
        _loaded = true;
      }
    } catch (e) {
      console.error("[fonts] load failed:", e);
    }
    _loading = null;
    return _allFonts;
  })();

  return _loading;
}

export function fontsLoaded() { return _loaded; }
export function allFonts()    { return _allFonts; }

function _filterFonts(query) {
  const q = (query || "").trim().toLowerCase();
  if (!q) return _allFonts;
  return _allFonts.filter(f => f.toLowerCase().includes(q));
}

let _openPopover = null;

function _closeOpenPopover() {
  if (_openPopover) {
    _openPopover.remove();
    _openPopover = null;
    document.removeEventListener("mousedown", _onOutside, true);
    window.removeEventListener("scroll", _onScroll, true);
    window.removeEventListener("resize", _onScroll, true);
  }
}

function _onOutside(ev) {
  if (_openPopover && !_openPopover.contains(ev.target)) {
    _closeOpenPopover();
  }
}

function _onScroll(ev) {
  if (_openPopover && ev && ev.target && ev.target.nodeType) {
    if (_openPopover.contains(ev.target)) return;
  }
  _closeOpenPopover();
}

export function showFontPicker(anchorEl, currentValue, onSelect, opts = {}) {
  _closeOpenPopover();

  const sample = opts.sample || "The quick brown fox";
  const pop = document.createElement("div");
  pop.style.position = "fixed";
  pop.style.zIndex = "2147483000";
  pop.style.background = "#0b1018";
  pop.style.border = "1px solid #223040";
  pop.style.borderRadius = "3px";
  pop.style.boxShadow = "0 8px 24px rgba(0,0,0,0.65)";
  pop.style.padding = "6px";
  pop.style.display = "flex";
  pop.style.flexDirection = "column";
  pop.style.gap = "6px";
  pop.style.overflow = "hidden";

  const filterInput = document.createElement("input");
  filterInput.type = "text";
  filterInput.placeholder = "filter fonts…";
  filterInput.autocomplete = "off";
  filterInput.spellcheck = false;
  filterInput.style.cssText =
    "background: #0a0e14; color: #dce6f2;"
    + " border: 1px solid #223040; border-radius: 2px;"
    + " font-family: inherit; font-size: 11px;"
    + " padding: 4px 8px; outline: none;"
    + " flex: 0 0 auto; box-sizing: border-box;";
  pop.appendChild(filterInput);

  const list = document.createElement("div");
  list.style.cssText =
    "display: flex; flex-direction: column; gap: 3px;"
    + " overflow-y: auto; flex: 1 1 auto;";
  pop.appendChild(list);

  let visible = _filterFonts("");

  function renderList() {
    list.innerHTML = "";
    if (!_loaded) {
      const d = document.createElement("div");
      d.style.cssText =
        "padding: 8px; color: #5a6774; font-size: 10px;"
        + " font-style: italic; text-align: center;";
      d.textContent = "loading fonts…";
      list.appendChild(d);
      return;
    }
    if (visible.length === 0) {
      const d = document.createElement("div");
      d.style.cssText =
        "padding: 8px; color: #5a6774; font-size: 10px;"
        + " font-style: italic; text-align: center;";
      d.textContent = "no matches";
      list.appendChild(d);
      return;
    }
    const toShow = visible.slice(0, 100);
    for (const fam of toShow) {
      const entry = document.createElement("button");
      entry.type = "button";
      entry.style.cssText =
        "display: flex; align-items: center;"
        + " width: 100%; text-align: left; box-sizing: border-box;"
        + " padding: 5px 8px; min-height: 26px; line-height: 1.4;"
        + " background: #0a0e14; color: #dce6f2;"
        + " border: 1px solid #223040; border-radius: 2px;"
        + " cursor: pointer; font-size: 13px;"
        + " flex: 0 0 auto;"
        + " white-space: nowrap; overflow: hidden; text-overflow: ellipsis;";
      entry.style.fontFamily = '"' + fam + '", sans-serif';
      entry.textContent = sample;
      entry.title = fam;
      entry.addEventListener("mouseenter", () => {
        entry.style.borderColor = "#00e5ff";
        entry.style.color = "#b8ecff";
      });
      entry.addEventListener("mouseleave", () => {
        entry.style.borderColor = "#223040";
        entry.style.color = "#dce6f2";
      });
      entry.addEventListener("click", () => {
        onSelect(fam);
        _closeOpenPopover();
      });
      list.appendChild(entry);
    }
    if (visible.length > 100) {
      const more = document.createElement("div");
      more.style.cssText =
        "padding: 6px; color: #5a6774; font-size: 10px;"
        + " font-style: italic; text-align: center; flex: 0 0 auto;";
      more.textContent = "… " + (visible.length - 100) + " more";
      list.appendChild(more);
    }
  }

  filterInput.addEventListener("input", () => {
    visible = _filterFonts(filterInput.value);
    renderList();
  });
  filterInput.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      ev.preventDefault();
      _closeOpenPopover();
    }
  });

  document.body.appendChild(pop);
  _openPopover = pop;

  const r = anchorEl.getBoundingClientRect();
  const maxH = 340;
  const spaceBelow = window.innerHeight - r.bottom - 8;
  const spaceAbove = r.top - 8;
  const openBelow = spaceBelow >= maxH || spaceBelow >= spaceAbove;

  pop.style.width = Math.max(r.width, 320) + "px";
  pop.style.left = r.left + "px";
  pop.style.maxHeight = Math.min(maxH, openBelow ? spaceBelow : spaceAbove) + "px";
  if (openBelow) {
    pop.style.top = (r.bottom + 4) + "px";
    pop.style.bottom = "auto";
  } else {
    pop.style.top = "auto";
    pop.style.bottom = (window.innerHeight - r.top + 4) + "px";
  }

  setTimeout(() => filterInput.focus(), 0);
  setTimeout(() => {
    document.addEventListener("mousedown", _onOutside, true);
    window.addEventListener("scroll", _onScroll, true);
    window.addEventListener("resize", _onScroll, true);
  }, 0);

  renderList();
  loadFonts().then(() => renderList());
}
"""