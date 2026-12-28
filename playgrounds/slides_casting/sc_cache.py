"""
sl_cache.py — persistent cache for .kra text-shape processing.

Stored at <repo>/data/slides/render_cache.json.  Each entry is keyed
by the .kra file's realpath and holds:

    mtime   float      — os.stat st_mtime
    size    int        — os.stat st_size
    width   int        — document dimensions
    height  int
    shapes  list       — shape dicts in slides' format
    error   str | None

Cache hit condition: the file's current (mtime, size) match the entry.
Any modification — save in Krita, `touch`, copy-over — changes mtime
(and usually size), so the entry becomes stale and the file gets
reprocessed on the next scan.

DESIGN NOTES
============
· Batch writes.  `store_many` takes a list of (path, result) pairs and
  does ONE atomic disk write (write-to-temp + os.replace).  A scan of
  100 files does one file write instead of 100.

· Atomic writes.  If the process dies mid-write, the previous cache
  file survives intact — the new content lives in a temp file until
  os.replace succeeds.

· No threading issues.  The cache module holds an RLock; the scan
  handler is single-threaded per request.  Concurrent scans from two
  tabs both acquire the lock on load/save but don't interleave reads.

· No error caching.  The server's caching policy (in slides_server.py)
  is: only store daemon-sourced results.  Files that fell back to SVG
  or errored are not cached — so a healthy daemon later re-processes
  them and upgrades the quality.  This module is agnostic; it just
  stores what it's told.

· Corrupt cache = empty cache.  A JSON parse failure resets to an
  empty cache.  Old entries are discarded — next scan re-processes and
  rewrites the file clean.

· Cache file may be safely deleted to force reprocessing of everything.
"""

import json
import os
import threading
from pathlib import Path


CACHE_VERSION = "1"

_lock = threading.RLock()
_cache = None            # in-memory dict {version, entries}
_cache_path_cached = None


def _cache_path():
    """Resolve <repo>/data/slides/render_cache.json by walking up from
    this module to the data/ directory — same pattern as the other
    playgrounds' state-path resolvers."""
    global _cache_path_cached
    if _cache_path_cached is not None:
        return _cache_path_cached

    p = Path(__file__).resolve().parent
    for _ in range(8):
        data_dir = p / "data"
        if data_dir.is_dir():
            _cache_path_cached = data_dir / "slides" / "render_cache.json"
            return _cache_path_cached
        if p == p.parent:
            break
        p = p.parent

    _cache_path_cached = (
        Path(__file__).resolve().parents[2]
        / "data" / "slides" / "render_cache.json"
    )
    return _cache_path_cached


def _load_cache_locked():
    """Load the cache into `_cache` (once).  Must be called with `_lock`."""
    global _cache
    if _cache is not None:
        return _cache

    path = _cache_path()
    if not path.is_file():
        _cache = {"version": CACHE_VERSION, "entries": {}}
        return _cache

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        _cache = {"version": CACHE_VERSION, "entries": {}}
        return _cache

    if not isinstance(data, dict):
        _cache = {"version": CACHE_VERSION, "entries": {}}
        return _cache

    if data.get("version") != CACHE_VERSION:
        # Version bump — discard old entries, next scan rebuilds.
        _cache = {"version": CACHE_VERSION, "entries": {}}
        return _cache

    entries = data.get("entries")
    if not isinstance(entries, dict):
        entries = {}

    _cache = {"version": CACHE_VERSION, "entries": entries}
    return _cache


def _save_cache_locked():
    """Write `_cache` to disk atomically.  Must be called with `_lock`."""
    if _cache is None:
        return
    path = _cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(_cache, indent=2, sort_keys=False),
            encoding="utf-8",
        )
        os.replace(str(tmp), str(path))
    except OSError:
        # Best-effort — a cache write failure must not break the scan.
        pass


def _stat_key(path):
    """Return (mtime, size) for a file, or (None, None) if stat fails."""
    try:
        st = os.stat(path)
        return (float(st.st_mtime), int(st.st_size))
    except OSError:
        return (None, None)


def _realpath(path):
    try:
        return os.path.realpath(os.path.expanduser(str(path)))
    except Exception:
        return str(path)


# ---------------------------------------------------------------------------
#  Public API
# ---------------------------------------------------------------------------

def lookup(kra_path):
    """Return the cached entry for `kra_path` iff (mtime, size) match.

    Returns None on cache miss, expired entry, or unreadable file.
    On hit, returns {width, height, shapes, error}.
    """
    key = _realpath(kra_path)
    mtime, size = _stat_key(kra_path)
    if mtime is None:
        return None

    with _lock:
        cache = _load_cache_locked()
        entry = cache["entries"].get(key)
        if not isinstance(entry, dict):
            return None
        if entry.get("mtime") != mtime or entry.get("size") != size:
            return None
        return {
            "width":  int(entry.get("width", 0) or 0),
            "height": int(entry.get("height", 0) or 0),
            "shapes": entry.get("shapes", []) or [],
            "error":  entry.get("error"),
        }


def store_many(items):
    """Store multiple (kra_path, result) pairs in ONE atomic disk write.

    `items` is a list of (path, result) tuples.  Each `result` is
    {width, height, shapes, error}.  Files whose stat fails are
    skipped.  Empty `items` is a no-op.

    Caller is responsible for not passing results it doesn't want
    cached (e.g. SVG-fallback results should be filtered out before
    calling this).
    """
    if not items:
        return

    with _lock:
        cache = _load_cache_locked()
        any_change = False

        for kra_path, result in items:
            key = _realpath(kra_path)
            mtime, size = _stat_key(kra_path)
            if mtime is None:
                continue
            cache["entries"][key] = {
                "mtime":  mtime,
                "size":   size,
                "width":  int(result.get("width", 0) or 0),
                "height": int(result.get("height", 0) or 0),
                "shapes": result.get("shapes", []) or [],
                "error":  result.get("error"),
            }
            any_change = True

        if any_change:
            _save_cache_locked()


def store(kra_path, result):
    """Store one entry.  Convenience wrapper around store_many."""
    store_many([(kra_path, result)])


def invalidate(kra_path):
    """Remove one entry from the cache (forces re-process on next scan).

    Used by /refresh_slots to bypass the cache per file.
    """
    key = _realpath(kra_path)
    with _lock:
        cache = _load_cache_locked()
        if key in cache["entries"]:
            del cache["entries"][key]
            _save_cache_locked()


def clear():
    """Wipe every cached entry.  For debugging / force-reprocess."""
    global _cache
    with _lock:
        _cache = {"version": CACHE_VERSION, "entries": {}}
        _save_cache_locked()


def describe():
    """Return a one-line description of cache state for logging."""
    with _lock:
        cache = _load_cache_locked()
        return f"{len(cache['entries'])} entr(ies) at {_cache_path()}"