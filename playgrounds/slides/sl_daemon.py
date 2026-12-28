"""
sl_daemon.py — get accurate text-shape bounds from the Krita daemon.

The SVG parsing in sl_kra.py gives ROUGH bounds: it reads x/y attrs
from <text> elements and estimates width/height from font-size and
character count.  Without a font engine, those estimates can be off by
20-50% for wrapped text or unusual fonts — the "dilated" appearance.

The daemon's `dump_all_text_shapes` command gives PIXEL-BASED bounds:
for each text shape it reads the layer's rendered pixels, finds every
ink pixel, and computes the bounding box from actual ink.  That is
what `text_boxes` renders from, and it is what this module pulls.

Strategy per .kra file:
    1. Check if the file is already open (avoid closing user's doc).
    2. If not open: open via /open_document (add_view=False, so no tab).
    3. Call /dump_all_text_shapes, filter to the target document path.
    4. If we opened the doc, close it via /close_document.

`shape_bounds` from the dump is already the outer bounding box of all
ink — exactly what sl_view.py draws.  No estimation, no dilation.
"""

import os
from pathlib import Path

from pgruntime import krita_api


# ---------------------------------------------------------------------------
#  Daemon availability + open-file helpers
# ---------------------------------------------------------------------------

def check_daemon_available():
    """Return True if the daemon answers a simple command.

    Uses `get_all_documents` which works even with no documents open —
    unlike `get_current_dimensions` which errors on an empty session.
    """
    try:
        data, err = krita_api.call('get_all_documents',
                                   log_prefix="slides")
        return err is None and data and data.get('success', True)
    except Exception:
        return False


def _real(path):
    """Realpath for comparison — resolves symlinks, handles ~."""
    try:
        return os.path.realpath(os.path.expanduser(str(path)))
    except Exception:
        return str(path)


def _list_open_file_paths():
    """Return the set of realpaths of currently-open documents."""
    result = set()
    try:
        data, err = krita_api.call('get_all_documents',
                                   log_prefix="slides")
        if err is None and data and data.get('success', True):
            # Handle both response shapes (unwrapped / nested)
            docs = None
            if 'documents' in data:
                docs = data.get('documents', [])
            elif isinstance(data.get('data'), dict):
                docs = data['data'].get('documents', [])
            if docs:
                for d in docs:
                    fn = d.get('file_name', '')
                    if fn:
                        result.add(_real(fn))
    except Exception:
        pass
    return result


# ---------------------------------------------------------------------------
#  Shape dumping + filtering
# ---------------------------------------------------------------------------

def _extract_shapes(payload):
    """Pull `shapes` array out of the dump response, defensive about
    response structure (unwrapped vs nested)."""
    if not isinstance(payload, dict):
        return []
    if 'shapes' in payload:
        return payload.get('shapes', []) or []
    if isinstance(payload.get('data'), dict):
        return payload['data'].get('shapes', []) or []
    return []


def _dump_shapes_for_path(kra_path):
    """Call dump_all_text_shapes and filter to kra_path.

    Returns {width, height, shapes, error}.
    """
    try:
        data, err = krita_api.call('dump_all_text_shapes',
                                   log_prefix="slides")
    except Exception as e:
        return {'width': 0, 'height': 0, 'shapes': [],
                'error': f'dump call failed: {e}'}

    if err is not None:
        return {'width': 0, 'height': 0, 'shapes': [],
                'error': f'dump failed: {err}'}

    if not data or not data.get('success', True):
        msg = data.get('message') if isinstance(data, dict) else 'unknown'
        return {'width': 0, 'height': 0, 'shapes': [],
                'error': f'dump rejected: {msg}'}

    all_shapes = _extract_shapes(data)

    target = _real(kra_path)
    kra_shapes = []
    for s in all_shapes:
        sp = s.get('document_path', '')
        if not sp:
            continue
        if _real(sp) == target:
            kra_shapes.append(s)

    # Dimensions — from the first shape's document_width/height.
    width, height = 0, 0
    if kra_shapes:
        width = int(kra_shapes[0].get('document_width', 0) or 0)
        height = int(kra_shapes[0].get('document_height', 0) or 0)

    # Build shape records in slides' format.
    shapes = []
    for s in kra_shapes:
        sb = s.get('shape_bounds') or {}
        # shape_bounds comes from pixel-based ink measurement — this is
        # the exact box text_boxes renders.  Do NOT use word_boxes
        # (that would give one box per word, not one per shape).
        shapes.append({
            'x':          float(sb.get('x', 0) or 0),
            'y':          float(sb.get('y', 0) or 0),
            'w':          float(sb.get('w', 1) or 1),
            'h':          float(sb.get('h', 1) or 1),
            'text':       str(s.get('text', '') or ''),
            'fontSize':   float(s.get('font_size', 12) or 12),
            'fontFamily': str(s.get('font_family', 'sans-serif')
                              or 'sans-serif'),
            'color':      str(s.get('color', '#000000') or '#000000'),
        })

    return {
        'width':  width,
        'height': height,
        'shapes': shapes,
        'error':  None,
    }


# ---------------------------------------------------------------------------
#  Per-file entry point
# ---------------------------------------------------------------------------

def parse_kra_via_daemon(kra_path):
    """Open .kra, dump shapes, close.  Return {width, height, shapes, error}.

    Uses add_view=True: a doc opened without a view is only held by
    the daemon's local Python variable, which goes out of scope when
    the open_document command returns.  By the time dump/close run the
    doc may have been garbage-collected and no longer appears in
    app.documents() (log: "close_document: FAILED: No matching
    document").  Adding a view creates a C++-side reference that keeps
    the doc registered between commands.  The tab flashes briefly and
    then closes — no residue.
    """
    kra_path = str(kra_path)
    target = _real(kra_path)
    already_open = target in _list_open_file_paths()

    if already_open:
        return _dump_shapes_for_path(kra_path)

    try:
        data, err = krita_api.call('open_document',
                                   log_prefix="slides",
                                   file_path=kra_path,
                                   add_view=True)
    except Exception as e:
        return {'width': 0, 'height': 0, 'shapes': [],
                'error': f'open call failed: {e}'}

    if err is not None:
        return {'width': 0, 'height': 0, 'shapes': [],
                'error': f'open failed: {err}'}

    if not data or not data.get('success', True):
        msg = data.get('message') if isinstance(data, dict) else 'unknown'
        return {'width': 0, 'height': 0, 'shapes': [],
                'error': f'open rejected: {msg}'}

    # Doc name — needed to close.  Try both response shapes.
    doc_name = ''
    if isinstance(data, dict):
        if 'name' in data:
            doc_name = data['name']
        elif isinstance(data.get('data'), dict):
            doc_name = data['data'].get('name', '')

    print(f"[slides] opened {kra_path!r} → doc_name={doc_name!r}",
          flush=True)

    try:
        return _dump_shapes_for_path(kra_path)
    finally:
        if doc_name:
            try:
                r, e = krita_api.call('close_document',
                                      log_prefix="slides",
                                      name=doc_name)
                if e is not None:
                    print(f"[slides] close_document FAILED for "
                          f"{doc_name!r}: {e}", flush=True)
                else:
                    print(f"[slides] closed {doc_name!r}", flush=True)
            except Exception as exc:
                print(f"[slides] close_document raised for "
                      f"{doc_name!r}: {exc}", flush=True)


# ---------------------------------------------------------------------------
#  Directory scan — mirrors sl_kra.scan_directory's interface
# ---------------------------------------------------------------------------

def scan_directory(dir_path, max_files=100):
    """Scan a directory via the daemon.

    Returns {success, slots}.  Per-file errors land in each slot's
    `error` field; the caller (slides_server) tries SVG fallback for
    those.
    """
    p = Path(dir_path).expanduser()
    if not p.exists():
        return {'success': False,
                'message': f'directory not found: {dir_path}'}
    if not p.is_dir():
        return {'success': False,
                'message': f'not a directory: {dir_path}'}

    try:
        p = p.resolve()
    except OSError as e:
        return {'success': False, 'message': f'resolve failed: {e}'}

    kra_files = []
    try:
        for entry in sorted(p.iterdir()):
            if entry.is_file() and entry.suffix.lower() in ('.kra', '.krz'):
                kra_files.append(entry)
                if len(kra_files) >= max_files:
                    break
    except OSError as e:
        return {'success': False, 'message': f'read failed: {e}'}

    slots = []
    for kra in kra_files:
        parsed = parse_kra_via_daemon(str(kra))
        slots.append({
            'tag':    kra.stem,
            'path':   str(kra),
            'width':  parsed.get('width', 0),
            'height': parsed.get('height', 0),
            'shapes': parsed.get('shapes', []),
            'error':  parsed.get('error'),
        })

    return {'success': True, 'slots': slots}
