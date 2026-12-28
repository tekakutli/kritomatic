"""
glyphforge_krita.py — Python-side bridge from this process to the
running Kritomatic daemon.

Five pieces are shared with the `board` playground and live in
`pgruntime.krita_api`: the `KritaClient` import bootstrap, the
per-command wrapper, `open_file`, `activate_document`, and
`pick_files`.  The wrappers below pin `log_prefix` to
`"glyphforge_krita"`.

ACTIVE-DOCUMENT QUERY
=====================
`get_active_document()` uses `describe_active --target document` —
the introspect module's read-only describe command (returns the
document's `file_name`, `name`, dims, colour model, etc.).  We read
the `file_name` field, which is the full path.
"""

import json

from pgruntime import krita_api


def _call(cmd_type, **kwargs):
    return krita_api.call(cmd_type,
                          log_prefix="glyphforge_krita", **kwargs)


def open_file(path, add_view=True):
    return krita_api.open_file(path, add_view,
                               log_prefix="glyphforge_krita")


def activate_document(name):
    return krita_api.activate_document(name,
                                       log_prefix="glyphforge_krita")


def pick_files():
    return krita_api.pick_files(
        title="Add Krita documents to Glyphforge",
        filetypes=[
            ("Krita documents", "*.kra *.krz"),
            ("All files",       "*.*"),
        ],
        log_prefix="glyphforge_krita",
    )


def get_active_document():
    """Best-effort: return the path of the currently-active Krita
    document, or None.  Uses `describe_active --target document`."""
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


def dump_text_shapes():
    """Pull every text shape across every open Krita document."""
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