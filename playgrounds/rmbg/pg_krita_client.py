"""HTTP bridge to the rmbg server's Krita routes.

The remaining daemon-facing functions are re-exported from
pgruntime's shared `makeKritaClient` factory.  rmbg uses the
`/krita/*` URL prefix and `/comfy/active_state` for the daemon
status pull — identical to inpaint's URL shape so operators
already familiar with one can reason about the other.

NO MASK IMPORT
==============
The `importKritaMasks` binding (inherited from inpaint) is
removed — the mask stack is gone, so nothing imports masks
anymore.  `importFromKrita` is kept because it is a general
composite-image puller exposed by the shared factory; if nothing
in rmbg uses it, it is harmless dead weight."""

KRITA_CLIENT_JS = r"""
import { makeKritaClient } from "./pgruntime/js/daemon_client.js";

const _krita = makeKritaClient({
  krita_status:   "/krita/status",
  active_state:   "/comfy/active_state",
  resource_image: "/krita/resource_image",
  import_image:   "/krita/import",
});

export const checkKritaStatus   = _krita.checkKritaStatus;
export const importFromKrita    = _krita.importFromKrita;
export const fetchActiveState   = _krita.fetchActiveState;
export const fetchResourceImage = _krita.fetchResourceImage;
"""