"""HTTP bridge to the rmbg server's Krita routes.

Exports the `makeKritaClient` instance as `kritaClient` so
`installKritaStatusCheck` (from pgruntime) can be wired against the
same client object that the rest of the panel uses.  The destructured
function exports stay for call-site compatibility.

NO MASK IMPORT
==============
`importKritaMasks` is not exported — the mask stack is gone.
`importFromKrita` remains (general composite puller from the shared
factory)."""

KRITA_CLIENT_JS = r"""
import { makeKritaClient } from "./pgruntime/js/daemon_client.js";

export const kritaClient = makeKritaClient({
  krita_status:   "/krita/status",
  active_state:   "/comfy/active_state",
  resource_image: "/krita/resource_image",
  import_image:   "/krita/import",
});

export const checkKritaStatus   = kritaClient.checkKritaStatus;
export const importFromKrita    = kritaClient.importFromKrita;
export const fetchActiveState   = kritaClient.fetchActiveState;
export const fetchResourceImage = kritaClient.fetchResourceImage;
"""