"""
text_boxes_krita.py — Python-side bridge from this process to the
running Kritomatic daemon.

Five pieces are shared with the `board` playground and live in
`pgruntime.krita_api`: the `KritaClient` import bootstrap, the
per-command wrapper, `open_file`, `activate_document`, and
`pick_files`.  The wrappers below pin `log_prefix` to
`"text_boxes_krita"` so log lines from this playground stay tagged
consistently with the rest of the tree.

The two text_boxes-specific commands — `dump_all_text_shapes` and
`patch_layer_text` — stay here.

ACTIVE-DOCUMENT QUERY
=====================
`get_active_document()` uses `describe_active --target document` —
the introspect module's read-only describe command (returns the
document's `file_name`, `name`, dims, colour model, etc.).  We read
the `file_name` field, which is the full path — the same value as
`document_path` on each shape from `dump_all_text_shapes`, so a
rebind response's `active_document` can be compared directly against
`docMap` on the client.

The earlier version of this helper tried five guessed command names
(`get_active_document`, `active_document`, `active_doc`,
`get_active_doc`, `current_document`) and logged a failure for each
one.  On a daemon that has none of them (i.e., the normal case — the
introspect module exposes `describe_active`, not any of those five),
that produced five `Unknown CommandHandler` lines per refresh.  This
version uses the one command the daemon actually exposes, so it logs
at most one line per refresh — and only when there is genuinely no
active document.
"""

import json

from pgruntime import krita_api


# ---- shared client bootstrap, re-exported via local wrappers ----

def _call(cmd_type, **kwargs):
    return krita_api.call(cmd_type,
                          log_prefix="text_boxes_krita", **kwargs)


def open_file(path, add_view=True):
    return krita_api.open_file(path, add_view,
                               log_prefix="text_boxes_krita")


def activate_document(name):
    return krita_api.activate_document(name,
                                       log_prefix="text_boxes_krita")


def pick_files():
    return krita_api.pick_files(
        title="Add Krita documents to the text boxes",
        filetypes=[
            ("Krita documents", "*.kra *.krz"),
            ("All files",       "*.*"),
        ],
        log_prefix="text_boxes_krita",
    )


# ---- active-document query (fallback for rebind) ----------------

def get_active_document():
    """Best-effort: return the path of the currently-active Krita
    document, or None.

    Uses `describe_active --target document` — the introspect
    module's read-only describe command.  Reads the `file_name` field
    from the response (the full document path).  Returns None if the
    daemon reports no active document, or if the introspect module is
    unavailable in this daemon build.

    See the module docstring, ACTIVE-DOCUMENT QUERY, for why the
    earlier multi-probe version was replaced.
    """
    try:
        data, err = _call("describe_active", target="document")
    except Exception:
        return None
    if err is not None:
        return None
    if not isinstance(data, dict):
        return None
    path = data.get("file_name")
    if path:
        return str(path)
    return None


# ---- text_boxes-specific functionality -------------------------

def dump_text_shapes():
    """Pull every text shape across every open Krita document.

    Returns ``{success: True, shapes: [...], active_document: str|None}``
    on success or ``{success: False, message: ...}`` on failure.
    """
    try:
        data, err = _call("dump_all_text_shapes")
    except Exception as e:
        return {"success": False, "message": str(e)}
    if err is not None:
        return {"success": False, "message": err or "unknown"}
    data = data or {}
    return {
        "success":         True,
        "shapes":          data.get("shapes", []),
        "active_document": data.get("active_document"),
    }


def patch_text_shape(document_path, layer_name, text_index, patch):
    """Route a patch to one text shape via the daemon."""
    try:
        if document_path:
            try:
                _call("activate_document", name=document_path)
            except Exception:
                pass

        data, err = _call(
            "patch_layer_text",
            layer_name = layer_name,
            text_index = int(text_index),
            patch      = json.dumps(patch),
        )
    except Exception as e:
        return {"success": False, "message": str(e)}
    if err is not None:
        return {"success": False, "message": err or "unknown"}
    return {"success": True, **(data or {})}