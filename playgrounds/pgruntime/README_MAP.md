# [Kritomatic nodes tree](https://chat.deepseek.com/a/chat/s/b13292ed-9069-4839-9025-3ba62f8a1d15)

# pgruntime — complete map

**29 files, 5 feature bundles + marker.** Bundle-first: each bundle lists its members, the capability it provides, and the playgrounds that consume it. Boundary layers (pgkit, pg_comfy) summarized at the end.

**Three JS delivery mechanisms coexist** — noted in each bundle because they solve different problems for different families.

---

## Marker

`__init__.py` — package docstring listing the package's contents + `__version__ = "0.1.0"`. The `PACKAGE CONTENTS` block is **slightly stale**: it documents 21 of the 29 files (missing `ports`, `event_bus`, and the 5 `tagged_*` files). The docstring also declares the layering contract (playgrounds → pgruntime → pgkit → kritomatic_shared).

---

## Bundle 1 — Playground bootstrap (4 files)

**Capability**: turn a folder of Python+JS into a running, port-bound, hub-registered, optionally daemon-registered playground.

| File | Role |
|---|---|
| `ports.py` | Single source of truth for every playground port; validates unique + not-reserved at import; exports `port_for`, `base_url_for`, `url_for`, `ws_url_for` |
| `bootstrap.py` | `serve_playground(...)` — the standard launch pattern; three usage shapes (**full** = serve_nonblocking + port_verify + register + watch_daemon; **medium** = serve + register; **light** = serve only). Handles port-verify-fail, daemon watcher (5-strike → `os._exit(0)`), atexit, SIGINT/SIGTERM |
| `daemon_registry.py` | `register`/`unregister` + `reregister_handler` (returns the `/playground_reregister` HTTP handler) |
| `html.py` | `render_or_exit(render_fn, label)` — the shared JsSyntaxError-to-exit wrapper. **No adopters yet** — every `*_html.py` still has a local copy. Recommended for new playgrounds |

**Consumers**: every `*_playground.py` (via bootstrap), every `*_server.py` (via `reregister_handler`), every cross-playground URL + `kritomatic_nodes` URL default (via `port_for`/`base_url_for`).

---

## Bundle 2 — Canvas browser runtime (8 JS files + manifest = 9 files)

**Delivery**: **ES modules** — served at `/modules/pgruntime/js/*.js` by `modules.pgruntime_modules()`.

**Capability**: the browser side of any **canvas + sidebar** playground — draw a fitted image, pan/zoom it, sync state debounced, pull external image updates from daemon autosync, flash status, HUD chrome, control panel.

| File | Capability | Consumers (confirmed from docstrings) |
|---|---|---|
| `modules.py` | `pgruntime_modules()` → 8 entries at `/modules/pgruntime/js/*.js` | The 8 playgrounds below (blended into their `_MODULE_SOURCES`) |
| `js_state_base.py` | `makeStateBase(canvasEl, opts)` → `{canvas, ctx, overlayCanvas, overlayCtx, regionCanvas, regionCtx, view, board, resetView, clampPan, zoomAt, fittedImageRect, imageToScreen, screenToImage, screenToImageUnrotated, applyCanvasImage, _setDraw, _scheduleDraw, _setDrawView, _scheduleDrawView, _bumpMasksVersion, _getMasksVersion, _layerSigs, resize}`. Opts: `overlay`, `region`, `rotation`, `applyHooks` | controlnets, magi, layout |
| `js_pan_zoom.py` | `installPanZoom(canvas, {view, clampPan, zoomAt, resetView, _scheduleDrawView, onBeforeMouseDown?, onPanStart?, onPanEnd?, onZoom?})` — wheel zoom, middle/space-drag pan, `resetKeys` (Home/0) | "every ported playground" — magi, layout, controlnets |
| `js_chrome.py` | `makeChromeText(targetCtx, textFn, opts)` — cached canvas-text with one reusable offscreen canvas (avoid per-frame element alloc); segments chrome that changes per mouse-move | controlnets, magi, layout, segment (docstring cites segment) |
| `js_panel_fields.py` | `syncImageInfo(el, board, opts)` — equality-guarded "W × H [hash…]" line in sidebar | controlnets, magi, layout |
| `js_state_sync.py` | `makeStateSync({buildPayload, keyFn?, url?, debounceMs?, onSuccess?, onError?, gate?})` → `{schedule, now, reset, setBootGate}`. Success-only commit of the dedupe key (failed POST must not advance the key) | controlnets, magi, layout, inpaint |
| `js_autosync.py` | `makeAutosync({playgroundId, slotId, fetchActiveState, fetchResourceImage, applyCanvasImage, onWarn?, onImage?, onPollSuccess?, enableBatchEnd?, enableReregister?, reregisterUrl?, pollIntervalMs?, reregisterCooldownMs?, noWorkflowMessage?, flashLabel?})` → `{start, stop, fetchSelectedLayer, resolveSpec, markPushReceived}` | magi, layout, controlnets, rmbg, outpaint, segment |
| `js_daemon_client.py` | `makeKritaClient(opts)` → `{checkKritaStatus, fetchActiveState, fetchResourceImage, importFromKrita, importKritaMasks, applyToKrita, extractMaskToLayer, exportMaskAsLayer}` + `installKritaStatusCheck({client, buttonId?, statusId?, …})` | **Union of 6 copies**: controlnets, layout, magi, multimask, inpaint, segment. `applyToKrita` / `extractMaskToLayer` / `exportMaskAsLayer` are segment-only in live usage but were duplicated in inpaint as dead code |
| `js_constants.py` | `VIEW_ZOOM_MIN`, `VIEW_ZOOM_MAX`, `VIEW_PAN_MARGIN`, `SYNC_DEBOUNCE_MS`, `OP_LOG_MAX`, `BBOX_PAD`, `BBOX_MIN_SIZE_PX`, `POINT_BBOX_PAD` | magi, layout, controlnets, inpaint, segment |

**Consumer family**: canvas+sidebar — **controlnets, magi, layout, rmbg, outpaint, multimask, interceptor, segment** (docstring evidence varies; the "6 copies" list on `js_daemon_client` is the most concrete).

**Not consumers**: tagged\*, workflows, workbench (different JS delivery mechanism, different UI shape).

---

## Bundle 3 — Daemon/Krita bridge (8 files, 7 sub-bundles)

**Capability**: server-side integration with the Krita daemon and ComfyUI. Every sub-bundle has its own consumers — this cluster is used **piecemeal**.

### 3a. Raw socket daemon client — `daemon_client.py`
`send`, `send_batch`, `is_reachable`, `is_success`, `DAEMON_HOST`, `DAEMON_PORT`.

**6-playground union** (controlnets, inpaint, layout, magi, multimask, segment). Also: `bootstrap._watch_daemon_and_exit`, `daemon_registry` (re-export), `daemon_routes` (default send), `outpaint_server`.

### 3b. Daemon route factory — `daemon_routes.py`
`daemon_route_handlers(send=?, timeout_import=?, timeout_layer=?, timeout_masks=?, timeout_status=?)` → 5 handlers keyed by **semantic name** (not URL): `active_state`, `krita_status`, `import_image`, `resource_image`, `import_masks`. `send=` overrides the daemon-send callable (used by `krita_pin.send`).

**6-playground union** (controlnets, layout, magi, multimask, inpaint, segment — docstring enumerates them). Confirmed: controlnets (default send), inpaint (`send=_pin.send`), outpaint (3 keys, default send).

### 3c. Pinned-document sender — `krita_pin.py`
`make(krita_client, *, log_prefix) -> PinnedSender(send, rebind_handler)`. Injects pinned doc-name into every daemon command. Stale-pin recovery: "document … not found" → clear, retry unpinned, re-capture. `rebind_handler` mounted at `/rebind_document`.

**2-playground**: rmbg, inpaint.

### 3d. Event bus + canvas push — `event_bus.py` + `canvas_push.py`
- `event_bus.subscribe(handlers, *, host, port=12347, reconnect_s=2.0, log_prefix) -> Thread` — TCP client to daemon event stream; dispatches newline-JSON by `event.type` → handler(`event.data`).
- `canvas_push.make(hub, *, log_prefix) -> CanvasPush(start)` — subscribes to `paste_applied`/`canvas_update`, broadcasts as `patch` messages via `hub.broadcast(...)`.

**event_bus consumers**: multimask (`paste_applied`, `canvas_update`), outpaint (`outpaint_result`), canvas_push. **canvas_push consumers**: rmbg, inpaint (both broadcast to the `Hub` also passed to `serve_nonblocking(hub=...)`).

### 3e. High-level Krita client — `krita_api.py`
`call(cmd_type, *, log_prefix, **kwargs) -> (data, err)`, `open_file`, `activate_document`, `pick_files` + re-export `KritaClient`, `BatchExecutor`. **Different transport** from `daemon_client` — wraps `src/kritomatic/client.py`'s `KritaClient`.

**2-playground**: board, text_boxes (they don't use `daemon_client` at all).

### 3f. Standard ComfyUI + canvas routes — `standard_routes.py`
`handle_version`, `make_canvas_b64_handler`, `handle_status` (imports `pg_comfy`), `png_dims_from_b64`.

**2-playground**: rmbg, inpaint.

### 3g. KRA export scaffolding — `kra_export.py`
`common_header`, `execute_bundle`, `prepare_output_path`, `coerce_transform`, `normalize_band` + constants (`DEFAULT_CANVAS_W/H`, `EXPORT_GROUP_NAME`). Uses `krita_api.BatchExecutor`.

**2-playground**: cone, text_wall.

---

## Bundle 4 — Hub control UI (2 files)

**Delivery**: **concatenated strings** into the served HTML `<script>` block (classic-script model — not ES modules, not per-file served). Designed for the two "management surface" pages (`workbench`, `remote_panel`) which are not playgrounds.

**Capability**: browser-side control of the pgkit hub — connect to the management WS, list playgrounds, kill/stop/start, shut down the hub, open workbench tabs, plus a self-death probe.

| File | Capability |
|---|---|
| `hub_control.py` | `createHubControl(opts)` → `{getPlaygrounds, isConnected, hubHttpBase, findPlayground, findLauncherFor, startPlayground, stopPlayground, restartPlayground, killPlayground, shutdownHub, markSelfDead, close}` + `installServerLivenessProbe(ctrl, opts)` + pure helpers `openInWorkbench`, `openInNewTab`, `openPlayground`, `launchAndOpen`. Callbacks: `onPlaygrounds`, `onConnected`, `onDisconnected`, `onShutdownAck`, `onSelfDead`, `onKillResult`, `onLauncherResult`, `onError` |
| `hub_manage_ui.py` | `createHubManageUI(hubCtrl, opts)` → `{open, close, render}` + `HUB_MANAGE_UI_CSS`, `HUB_MANAGE_UI_BODY`, `HUB_MANAGE_UI_JS` — the shared "Manage playgrounds" modal, including the "Shut down hub" flow and shutdown-in-flight state |

**Consumers**: workbench, remote_panel.

**Interop note**: `markSelfDead` (from `hub_control`) dispatches the `pgkit-self-dead` window event, which workbench's `_FALLBACK_BANNER_JS` (in `workbench_html.py`, not in pgruntime) listens for to run its reanimation poll. The contract is between `hub_control.markSelfDead` and the workbench page — pgruntime owns the dispatch, workbench owns the listener.

---

## Bundle 5 — Tagged\* bundle (5 files)

**Delivery**: **concatenated strings** — each playground's own `*_CLIENT_JS`, `*_PANEL_JS`, `*_CSS`, `*_BODY` is a concatenation of a shared chunk + a per-playground specific chunk. Different mechanism from both `js_*` (ES modules) and `hub_*` (concatenated into a single `<script>` block).

**Capability**: the shared chrome for tagged-slot playgrounds. Design contract: **chrome shared, slot shape per-playground**. This is why the 3 tagged playgrounds share ~85% of the code while keeping distinct slot bodies (images vs texts vs loras).

| File | Role |
|---|---|
| `tagged_state.py` | `TaggedStateStore(save_subdir, normalize_slots, enrich_slots=?, extra_save_payload=?, extra_load_hook=?, extra_save_stats=?, on_log=?)`. Methods: `handle_state`, `handle_version`, `handle_save_state`, `handle_export_state`, `handle_load_state`, `handle_load_state_from_content`, `handle_new_state` (reset), `autoload`, `get_slots`, `get_slot(tag)`, `get_version`, `record_missing`, `recent_missing_list`, `update_or_create_slot(tag, create, update)`, `reset` |
| `js_tagged_client.py` | `TAGGED_CLIENT_CORE_JS` — `_post`, `fetchState`, `setState`, `saveState`, `exportState`, `loadState`, `loadStateFromJson`, `version`, `newState` |
| `js_tagged_panel.py` | `TAGGED_PANEL_ACTIONS_JS` — save/load/export/new/version-poll/warn chrome. Requires per-playground `_shouldSkipVersionPoll()` callback. References global state (`_slots`, `_version`, `_syncTimer`, `_lastSyncedJson`, `_*InProgress`, `_versionPollTimer`, `_recentMissing`) and functions (`render`, `_snapshotJson`, `_applySlotsResponse`, `refreshFromServer`) from the specific panel |
| `css_tagged.py` | `TAGGED_BASE_CSS` — panel width, `#collapseBtn`, `.tagged-primary-actions`, `.tagged-file-actions`, `.tagged-warn`, `.tag-cell` skeleton, `.row-actions`, `.tagged-*` button styling. Class prefixes standardised away from `.tg-`/`.tt-`/`.tl-` |
| `html_tagged.py` | `tagged_button_rows(prefix, *, content_noun)` — the 3 button-row block (Refresh + New state / Save + Load / Save-file + Load-file) |

**Consumers**: taggedimages, taggedtexts, taggedloras (3).

---

## Boundary: pgkit substrate (17 files, 7 bundles)

Not pgruntime, but the layer beneath. Full bodies were dumped earlier; import paths are explicit.

| Bundle | Members | pgruntime touchpoints |
|---|---|---|
| Page shell | `html_shell.py`, `styles.py`, `shell.py` | `pgruntime.html.render_or_exit` wraps `pgkit.html_shell.page()`; `SHELL_CSS` is base CSS for every playground; `SHELL_JS` is imported by every playground's boot module |
| Module serving + syntax check | `modules.py`, `js_check.py`, `lint.py` | `pgkit_modules()` gives `pgkit/panel_core.js`, `pgkit/remote_client.js`, `pgkit/shell.js` — every `_MODULE_SOURCES` starts with these. `pgruntime.modules.pgruntime_modules()` is the sibling contract |
| Panel core (browser) | `panel_core.py` | `flashStatus`, `_installScrubInput`, `reportPanelError`. Log mirroring: browser → `POST ./__log`. Console overrides capture `[boot]`-tagged messages + regular console.error/warn. Imported by every playground's JS |
| HTTP+WS server | `server.py`, `remote_hub.py`, `ws.py` | `serve`/`serve_nonblocking` — every playground instantiates a `Hub` per `/remote`. `_handle_log` serves `/__log`; `/version` fallback; `/modules/<name>` serving |
| Browser /remote WS client | `remote_client.py` | ES module that connects to `/remote`, registers fields/actions/levels, dumps state/schema/entities, handles patches + commands |
| Python /remote WS client | `remote_cli_client.py` | `RemoteCliClient(url)` — `command()`, `patch()`, `wait_value()`, `wait_change()`, `bundle()`. Consumers: `remote_cli/`, `remote_panel/`, scripts |
| Hub infra | `hub.py`, `hub_client.py`, `_source_hash.py`, `launcher.py` | `server._register_hub` calls `hub_client.ensure_running()`; `_source_hash` detects stale hubs; `launcher.Launcher` drives multi-playground (`run_all.py`) with role="launcher" control channel |

---

## Boundary: pg_comfy sibling (5 files)

Playground-side ComfyUI client — sibling package of pgruntime. **Backed by `kritomatic_shared/`** at `<repo>/src/` (5 modules: `comfyui_client`, `comfyui_proxy_client`, `comfyui_tooling`, `comfyui_inspect`, `comfyui_substitute`).

- `__init__.py` — **the real surface**: `_find_repo_src()` + `sys.path` bootstrap + re-exports of all shared symbols + `cached_object_info(client, ttl=30)` + `image` via `__getattr__`. Re-exports: `ComfyClient`, `ComfyError`, `ComfyTimeout`, `ComfyCancelled`, `GenerationResult`, `get_client`, `reset_client`, `ProxyV2`, `ProxyError`, `ProxyHTTPError`, `ProxyUnreachable`, `EncodedImage`, `KritaResources`, `WorkflowRequirements`, `ExpansionResult`, `ExpansionError`, `expand_custom`, `scan_requirements`, `extract_resource_slots`, `extract_param_slots`, `extract_output_nodes`, `extract_all_slots`, `substitute_into_graph`
- `client.py`, `proxy_client.py`, `tooling.py` — **back-compat shims** that re-export from `kritomatic_shared`. Kept for callers importing `pg_comfy.client` etc. directly
- `image.py` — **playground-only** (not shared). PIL-based simplification of the daemon's `comfyui_krita.py`. `is_png`, `png_dimensions`, `encode_png_from_rgba`, `decode_png_to_rgba`, `make_encoded_image`

**Confirmed pgruntime consumer**: `standard_routes.handle_status` (imports `ComfyError, get_client, reset_client`). Indirectly: rmbg, inpaint (via `standard_routes`).

**Distinct from** `kritomatic_xremap/scripts/comfy_bridge.py` + `comfy_server.py` — those are the CLI-tool + kritomatic_nodes helpers; `pg_comfy` is the playground-server-side client.

---

## Playground → bundle matrix

Row = playground. ✓ = confirmed consumer, `~` = inferred.

| Playground | bootstrap | canvas JS | daemon client | daemon routes | krita_pin | event_bus | canvas_push | krita_api | standard_routes | kra_export | hub UI | tagged\* |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| controlnets | ✓ | ✓ | ✓ | ✓ | | | | | | | | |
| inpaint | ✓ | ✓ | ✓ | ✓ (send=_pin.send) | ✓ | ✓ | ✓ | | ✓ | | | |
| rmbg | ✓ | ✓ | ✓ | ✓~ | ✓ | ✓ | ✓ | | ✓ | | | |
| outpaint | ✓ | ✓ | ✓ | ✓ | | ✓ | | | | | | |
| multimask | ✓ | ✓ | ✓ | ✓ | | ✓ | | | | | | |
| magi | ✓ | ✓ | ✓ | ✓ | | | | | | | | |
| layout | ✓ | ✓ | ✓ | ✓ | | | | | | | | |
| segment | ✓ | ✓ | ✓ | ✓ (wraps import_image) | | | | | | | | |
| interceptor | ✓ | ✓~ | | | | | | | | | | |
| board | ✓ | | | | | | | ✓ | | | | |
| text_boxes | ✓ | | | | | | | ✓ | | | | |
| cone | ✓ | ✓~ | | | | | | | | ✓ | | |
| text_wall | ✓ | ✓~ | | | | | | | | ✓ | | |
| taggedimages | ✓ | | | | | | | | | | | ✓ |
| taggedtexts | ✓ | | | | | | | | | | | ✓ |
| taggedloras | ✓ | | | | | | | | | | | ✓ |
| workflows | ✓ | | | | | | | | | | | |
| workbench | ✓ | | | | | | | | | | ✓ | |
| remote_panel | ✓~ | | | | | | | | | | ✓ | |

---

## Remaining gaps

- **Only `__init__.py`'s content list is stale** — 21 of 29 files documented. Update when convenient.
- **Playgrounds not yet dumped** — the `~` cells in the matrix would firm up with cone, text_wall, board_krita, text_boxes_krita, interceptor, remote_panel, magi, layout.
- **`pg_comfy` submodule bodies** — `client.py`/`proxy_client.py`/`tooling.py` are pure shims (fully seen); `kritomatic_shared` modules themselves (the real implementations) are outside pgruntime's scope and haven't been dumped. Needed only if you want to map the ComfyUI-client internals.
