PAN_ZOOM_JS = r"""
/* ==========================================================================
   installPanZoom — pan (middle / space+left) + zoom (wheel) + reset key.

   Ordering note: pan wins over `onBeforeMouseDown`.  A space-held
   left-click or a middle-click starts a pan even if the caller's
   `onBeforeMouseDown` would have claimed the click.  This matches
   what every ported playground did locally before the extraction
   (magi, layout, controlnets all put the pan check first).

   The factory also blurs any focused input on canvas mousedown —
   every ported playground did this; making it unconditional is
   correct (clicking on the canvas means the user is done typing in
   the panel).

   Return value exposes `isSpaceDown()` and `isPanActive()` so the
   caller's own mousemove handler can skip its cursor updates while
   the factory is managing the cursor.
   ========================================================================== */

export function installPanZoom(canvasEl, opts) {
  const {
    view, clampPan, zoomAt, resetView,
    _scheduleDrawView,
    onBeforeMouseDown = null,
    onPanStart = null,
    onPanEnd = null,
    onZoom = null,
    resetKeys = ["Home", "0"],
  } = opts;

  let _panActive = false;
  let _panStartSx = 0, _panStartSy = 0;
  let _panStartX = 0, _panStartY = 0;
  let _spaceDown = false;

  canvasEl.addEventListener("mousedown", (e) => {
    const active = document.activeElement;
    if (active && active !== canvasEl
        && (active.tagName === "INPUT"
            || active.tagName === "TEXTAREA"
            || active.tagName === "SELECT")) {
      active.blur();
    }

    // Pan wins over onBeforeMouseDown — the caller's scratch-rect
    // handler (or equivalent) must not fire while the user is
    // explicitly asking to pan.
    if (e.button === 1 || (e.button === 0 && _spaceDown)) {
      e.preventDefault();
      _panActive = true;
      _panStartSx = e.clientX;
      _panStartSy = e.clientY;
      _panStartX = view.panX;
      _panStartY = view.panY;
      canvasEl.style.cursor = "grabbing";
      if (onPanStart) onPanStart();
      return;
    }

    if (onBeforeMouseDown && onBeforeMouseDown(e)) return;
  });

  canvasEl.addEventListener("mousemove", (e) => {
    if (!_panActive) return;
    view.panX = _panStartX + (e.clientX - _panStartSx);
    view.panY = _panStartY + (e.clientY - _panStartSy);
    clampPan();
    _scheduleDrawView();
  });

  window.addEventListener("mouseup", () => {
    if (_panActive) {
      _panActive = false;
      canvasEl.style.cursor = _spaceDown ? "grab" : "crosshair";
      if (onPanEnd) onPanEnd();
    }
  });

  canvasEl.addEventListener("wheel", (e) => {
    e.preventDefault();
    const rect = canvasEl.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    const dy = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 100 : 1);
    const factor = Math.exp(-dy * 0.0015);
    zoomAt(mx, my, view.zoom * factor);
    if (onZoom) onZoom(view.zoom);
    _scheduleDrawView();
  }, { passive: false });

  window.addEventListener("keydown", (e) => {
    const t = e.target;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA"
              || t.tagName === "SELECT")) return;
    if (e.key === " " || e.key === "Spacebar") {
      e.preventDefault();
      if (!_spaceDown) {
        _spaceDown = true;
        if (!_panActive) canvasEl.style.cursor = "grab";
      }
      return;
    }
    if (resetKeys.indexOf(e.key) >= 0) {
      e.preventDefault();
      resetView();
      _scheduleDrawView();
    }
  });

  window.addEventListener("keyup", (e) => {
    if (e.key === " " || e.key === "Spacebar") {
      _spaceDown = false;
      if (!_panActive) canvasEl.style.cursor = "crosshair";
    }
  });

  canvasEl.style.cursor = "crosshair";

  return {
    isSpaceDown: () => _spaceDown,
    isPanActive: () => _panActive,
  };
}
"""
