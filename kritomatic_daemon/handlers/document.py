import os
import base64
from krita import *
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from ..decorators import command, AutoDispatchHandler
from ..utils.refresh import refresh
from ..utils.krita_actions import find_rotate_action


class DocumentHandler(AutoDispatchHandler):

    # ------------------------------------------------------------------
    #  Shared helpers
    # ------------------------------------------------------------------

    def _build_export_info(self, output_path):
        info = InfoObject()
        ext = os.path.splitext(output_path)[1].lower()
        if ext == '.png':
            info.setProperty('compression', 6)
            info.setProperty('interlaced', False)
            info.setProperty('alpha', True)
            info.setProperty('forceSRGB', False)
            info.setProperty('indexed', False)
            info.setProperty('saveSRGBProfile', False)
        elif ext in ('.jpg', '.jpeg'):
            info.setProperty('quality', 90)
            info.setProperty('optimize', True)
            info.setProperty('progressive', False)
            info.setProperty('saveProfile', True)
        elif ext == '.webp':
            info.setProperty('quality', 90)
            info.setProperty('lossless', False)
        elif ext in ('.tif', '.tiff'):
            info.setProperty('compression', 1)
        return info

    def _export_image_silent(self, doc, output_path):
        previous = doc.batchmode()
        doc.setBatchmode(True)
        try:
            info = self._build_export_info(output_path)
            return doc.exportImage(output_path, info)
        finally:
            doc.setBatchmode(previous)

    @staticmethod
    def _qimage_to_data_url(img):
        """Encode a QImage as a `data:image/png;base64,...` URL."""
        if img is None or img.isNull():
            return None
        buf = QByteArray()
        buffer = QBuffer(buf)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        ok = img.save(buffer, "PNG")
        buffer.close()
        if not ok:
            return None
        b64 = base64.b64encode(bytes(buf)).decode("ascii")
        return "data:image/png;base64," + b64

    @staticmethod
    def _doc_meta(doc):
        return {
            'name':       doc.name(),
            'file_name':  doc.fileName() or '',
            'width':      doc.width(),
            'height':     doc.height(),
            'resolution': doc.resolution(),
            'modified':   doc.modified(),
        }

    @staticmethod
    def _fresh_thumbnail(doc, max_size):
        """Return a QImage thumbnail of the document's CURRENT composite.

        Prefers `Doc.projection()`, which composites fresh every time.
        `Doc.thumbnail()` can return a cached scale that lags behind a
        change made on another thread — most visibly, a paste applied
        by `paste_document_region_as_layer`.  Falls back to
        `Doc.thumbnail()` if `projection()` is unavailable or returns
        something that is not a QImage.
        """
        try:
            qimg = doc.projection()
        except Exception:
            qimg = None

        if (qimg is not None
                and hasattr(qimg, 'isNull')
                and not qimg.isNull()):
            if qimg.width() > max_size or qimg.height() > max_size:
                qimg = qimg.scaled(max_size, max_size,
                                   Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
            return qimg

        return doc.thumbnail(max_size, max_size)

    @staticmethod
    def _force_refresh_projection(doc):
        """Force a fresh whole-stack projection composite.

        Mirrors the pattern proven in
        LayerFileHandler.paste_document_transform_as_layer: toggle
        batchmode off briefly, call refreshProjection twice with a
        short sleep between, then restore batchmode.

        Why this ceremony:

          · In batchmode, `refreshProjection()` alone is not enough —
            the composite the cache actually serves can lag behind.
            `paste_document_transform_as_layer` works around this by
            temporarily flipping batchmode off before refreshing; the
            same workaround is needed here.

          · The sleep lets the composite settle — `refreshProjection`
            is not fully synchronous internally (it schedules some work
            through Qt's event queue), so calling it once and then
            saving a millisecond later can race the composite.

          · The second `refreshProjection` picks up any remaining
            pending work after the sleep.

        After this helper returns, `doc.projection()` (and therefore
        `saveAs`'s composite write into `mergedimage.png`) reflects the
        current layer stack — including any layer whose pixel data was
        just set via `setPixelData` on the same GUI thread, which the
        daemon's batched `refresh()` deferral would otherwise leave
        stale.
        """
        try:
            prev_batch = doc.batchmode()
        except Exception:
            prev_batch = False
        try:
            if prev_batch:
                doc.setBatchmode(False)
            doc.refreshProjection()
            try:
                from PyQt6.QtCore import QThread
                QThread.msleep(50)
            except Exception:
                pass
            doc.refreshProjection()
        except Exception:
            pass
        finally:
            if prev_batch:
                try:
                    doc.setBatchmode(True)
                except Exception:
                    pass

    # ------------------------------------------------------------------
    #  Commands
    # ------------------------------------------------------------------

    @command(
        category='doc',
        help_text='Get current document dimensions',
        args={}
    )
    def get_current_dimensions(self):
        try:
            doc = Krita.instance().activeDocument()
            if not doc:
                return {'success': False, 'message': 'No active document'}

            width = doc.width()
            height = doc.height()
            resolution = doc.resolution()
            color_model = doc.colorModel()
            color_depth = doc.colorDepth()
            color_profile = doc.colorProfile()

            return {
                'success': True,
                'message': f'Current document: {width}x{height} @ {resolution} DPI',
                'data': {
                    'width': width,
                    'height': height,
                    'resolution': resolution,
                    'color_model': color_model,
                    'color_depth': color_depth,
                    'color_profile': color_profile
                }
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    @command(
        category='doc',
        help_text='Create a new document with same dimensions as current',
        args={
            '--name': {'type': 'str', 'default': 'New Document', 'help': 'Name for the new document'}
        }
    )
    def create_new_from_current(self, name="New Document"):
        try:
            current = Krita.instance().activeDocument()
            if not current:
                return {'success': False, 'message': 'No active document to copy dimensions from'}

            width = current.width()
            height = current.height()
            resolution = current.resolution()
            color_model = current.colorModel()
            color_depth = current.colorDepth()
            profile = current.colorProfile()

            app = Krita.instance()
            new_doc = app.createDocument(
                width, height, name,
                color_model, color_depth, profile, resolution
            )

            app.activeWindow().addView(new_doc)

            return {
                'success': True,
                'message': f'Created new document "{name}" with dimensions {width}x{height} @ {resolution} DPI',
                'data': {
                    'name': name,
                    'width': width,
                    'height': height,
                    'resolution': resolution,
                    'color_model': color_model,
                    'color_depth': color_depth
                }
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    @command(
        category='doc',
        help_text='Create a new document with custom dimensions',
        args={
            '--name': {'type': 'str', 'default': 'New Document', 'help': 'Name for the new document'},
            '--width': {'type': 'int', 'default': 1920, 'help': 'Width in pixels'},
            '--height': {'type': 'int', 'default': 1080, 'help': 'Height in pixels'},
            '--resolution': {'type': 'float', 'default': 300, 'help': 'Resolution in DPI'},
            '--color_model': {'type': 'str', 'default': 'RGBA',
                              'help': 'Color model, e.g. RGBA, RGB, GRAYA, CMYK, LAB'},
            '--color_depth': {'type': 'str', 'default': 'U8',
                              'help': 'Color depth, e.g. U8, U16, F16, F32'},
            '--profile': {'type': 'str', 'default': '',
                          'help': 'ICC color profile name; empty for the '
                                  'application default'},
        }
    )
    def create_new_with_dimensions(self, name, width, height, resolution=300,
                                   color_model="RGBA", color_depth="U8", profile=""):
        try:
            app = Krita.instance()
            new_doc = app.createDocument(
                width, height, name,
                color_model, color_depth, profile, resolution
            )
            app.activeWindow().addView(new_doc)

            return {
                'success': True,
                'message': f'Created new document "{name}" with dimensions {width}x{height} @ {resolution} DPI',
                'data': {
                    'name': name,
                    'width': width,
                    'height': height,
                    'resolution': resolution,
                    'color_model': color_model,
                    'color_depth': color_depth
                }
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    @command(
        category='doc',
        help_text='List all open documents',
        args={}
    )
    def get_all_documents(self):
        try:
            app = Krita.instance()
            documents = []
            for doc in app.documents():
                # `name` is the internal, always-present identifier that
                # `activate_document`, `get_document_composite_b64`, and
                # every other name-keyed document command matches on.  It
                # is what `createDocument(..., name, ...)` set, and it is
                # also what a user sees in the tab title.  `fileName` is
                # reported separately for consumers that need the on-disk
                # path (save/export); it is empty for unsaved documents.
                #
                # The old implementation reported `fileName() if fileName()
                # else 'Untitled'` as `name`, which meant every unsaved
                # document showed up as 'Untitled' and could not be matched
                # by its actual name.
                documents.append({
                    'name':       doc.name() or 'Untitled',
                    'file_name':  doc.fileName() or '',
                    'width':      doc.width(),
                    'height':     doc.height(),
                    'resolution': doc.resolution(),
                    'modified':   doc.modified(),
                })

            return {
                'success': True,
                'message': f'Found {len(documents)} open document(s)',
                'data': {'documents': documents}
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    @command(
        category='doc',
        help_text='Save current document to file path.  Pass '
                  '--force_refresh to force a fresh projection composite '
                  'before saving.  This is needed when a batch has just '
                  'added layers whose pixel data should appear in the '
                  '.kra\'s mergedimage.png — saveAs writes that from the '
                  'projection cache, and if the cache is stale (as it is '
                  'after setPixelData in a batch), the saved file\'s '
                  'mergedimage.png will not include the new layer, and '
                  'Krita will display the layer as invisible on reopen '
                  'until the user toggles visibility to force a '
                  'recomposite.  force_refresh uses the same '
                  'batchmode-off / double-refresh / sleep pattern as '
                  'paste_document_transform_as_layer.',
        args={
            '--file_path': {'type': 'str', 'required': True,
                            'help': 'File path to save to'},
            '--force_refresh': {'type': 'bool', 'default': False,
                                'help': 'Force a fresh projection composite '
                                        'before saveAs.  Slower (one '
                                        'synchronous composite + 50ms '
                                        'sleep) but ensures the '
                                        'mergedimage.png written into the '
                                        '.kra reflects the current layer '
                                        'stack.'},
        }
    )
    def save_document(self, file_path, force_refresh=False):
        try:
            doc = Krita.instance().activeDocument()
            if not doc:
                return {'success': False, 'message': 'No active document'}

            if force_refresh:
                self._force_refresh_projection(doc)

            doc.saveAs(file_path)
            return {
                'success': True,
                'message': f'Saved document to {file_path}'
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    @command(
        category='doc',
        help_text='Open an existing .kra file as a new document',
        args={
            '--file_path': {'type': 'str', 'required': True, 'help': 'Path to a .kra file'},
            '--add_view': {'type': 'bool', 'default': False,
                           'help': 'Also add a view for the document so it becomes '
                                   'visible in the active window'}
        }
    )
    def open_document(self, params):
        try:
            app = Krita.instance()
            file_path = params.get('file_path', '')
            add_view = bool(params.get('add_view', False))
            if not os.path.exists(file_path):
                return {'success': False, 'message': f'File not found: {file_path}'}
            doc = app.openDocument(file_path)
            if not doc:
                return {'success': False, 'message': f'Failed to open {file_path}'}
            if add_view:
                try:
                    window = app.activeWindow()
                    if window:
                        view = window.addView(doc)
                        try:
                            window.activateView(view)
                        except Exception:
                            pass
                except Exception:
                    pass
            return {
                'success': True,
                'message': f'Opened {file_path}',
                'data': {
                    'name': doc.name(),
                    'file_name': doc.fileName(),
                }
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    @command(
        category='doc',
        help_text='Close a document by name, or the active document if name omitted',
        args={
            '--name': {'type': 'str', 'required': False, 'help': 'Document name (defaults to active)'}
        }
    )
    def close_document(self, params):
        try:
            app = Krita.instance()
            name = params.get('name', None)
            if name:
                doc = next((d for d in app.documents() if d.name() == name), None)
            else:
                doc = app.activeDocument()
            if not doc:
                return {'success': False, 'message': 'No matching document'}
            doc_name = doc.name()
            doc.setBatchmode(True)
            doc.close()
            return {'success': True, 'message': f'Closed {doc_name}'}
        except Exception as e:
            return {'success': False, 'message': str(e)}

    @command(
        category='doc',
        help_text='Export a document to an image file (PNG, JPG, etc.)',
        args={
            '--file_path': {'type': 'str', 'required': True, 'help': 'Output image path'},
            '--name': {'type': 'str', 'required': False, 'help': 'Document name (defaults to active)'}
        }
    )
    def export_document(self, params):
        try:
            app = Krita.instance()
            file_path = params.get('file_path', '')
            name = params.get('name', None)
            if name:
                doc = next((d for d in app.documents() if d.name() == name), None)
            else:
                doc = app.activeDocument()
            if not doc:
                return {'success': False, 'message': 'No matching document'}
            ok = self._export_image_silent(doc, file_path)
            if not ok:
                return {'success': False, 'message': f'exportImage returned False for {file_path}'}
            return {'success': True, 'message': f'Exported to {file_path}'}
        except Exception as e:
            return {'success': False, 'message': str(e)}

    @command(
        category='doc',
        help_text='One-shot: open a .kra from disk, export it to an image, close it. '
                  'No view is added; the user-facing session is untouched.',
        args={
            '--input_path': {'type': 'str', 'required': True, 'help': 'Input .kra path'},
            '--output_path': {'type': 'str', 'required': True, 'help': 'Output image path (PNG/JPG/...)'}
        }
    )
    def export_file_to_image(self, params):
        try:
            app = Krita.instance()
            input_path = params.get('input_path', '')
            output_path = params.get('output_path', '')
            if not os.path.exists(input_path):
                return {'success': False, 'message': f'Input not found: {input_path}'}
            doc = app.openDocument(input_path)
            if not doc:
                return {'success': False, 'message': f'Failed to open {input_path}'}
            try:
                ok = self._export_image_silent(doc, output_path)
            finally:
                doc.setBatchmode(True)
                doc.close()
            if not ok:
                return {'success': False,
                        'message': f'exportImage returned False for {output_path}'}
            return {'success': True,
                    'message': f'Exported {input_path} -> {output_path}'}
        except Exception as e:
            return {'success': False, 'message': str(e)}

    @command(
        category='doc',
        help_text='Rotate the active document 90 degrees CW/CCW/180',
        args={
            '--direction': {'type': 'str', 'required': True,
                            'choices': ['cw', 'ccw', '180'],
                            'help': 'Rotation direction'}
        }
    )
    def rotate_document(self, params):
        try:
            app = Krita.instance()
            doc = app.activeDocument()
            if not doc:
                return {'success': False, 'message': 'No active document'}

            direction = str(params.get('direction', 'cw')).lower()
            action = find_rotate_action(app, direction)
            if not action:
                return {'success': False,
                        'message': f'No rotate-image action found for direction {direction}. '
                                   f'Run introspect list_actions --substring rotate to see what is available.'}
            action_name = action.objectName() or action.text() or '<unnamed>'
            action.trigger()

            refresh(doc)
            return {
                'success': True,
                'message': f'Rotated document {direction} via {action_name} '
                           f'(now {doc.width()}x{doc.height()})',
                'data': {
                    'direction': direction,
                    'action': action_name,
                    'width': doc.width(),
                    'height': doc.height(),
                }
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    @command(
        category='doc',
        help_text='Open a .kra, rotate it 90 degrees, save it back, close it. Atomic.',
        args={
            '--input_path': {'type': 'str', 'required': True, 'help': 'Input .kra path'},
            '--direction': {'type': 'str', 'required': True,
                            'choices': ['cw', 'ccw', '180'],
                            'help': 'Rotation direction'},
            '--output_path': {'type': 'str', 'required': False,
                              'help': 'Output .kra path (defaults to input_path, in-place)'}
        }
    )
    def rotate_kra_file(self, params):
        try:
            app = Krita.instance()
            input_path = params.get('input_path', '')
            output_path = params.get('output_path', input_path) or input_path
            direction = str(params.get('direction', 'cw')).lower()

            if not os.path.exists(input_path):
                return {'success': False, 'message': f'Input not found: {input_path}'}

            doc = app.openDocument(input_path)
            if not doc:
                return {'success': False, 'message': f'Failed to open {input_path}'}

            try:
                app.activeWindow().addView(doc)
            except Exception:
                pass

            doc.setBatchmode(True)
            try:
                action = find_rotate_action(app, direction)
                if not action:
                    return {'success': False,
                            'message': f'No rotate-image action found for direction '
                                       f'{direction}. Run introspect list_actions --substring '
                                       f'rotate to see what is available.'}
                action_name = action.objectName() or action.text() or '<unnamed>'
                action.trigger()
                refresh(doc)
                new_w = doc.width()
                new_h = doc.height()
                doc.saveAs(output_path)
            finally:
                doc.setBatchmode(True)
                doc.close()

            return {
                'success': True,
                'message': f'Rotated {direction} via {action_name} -> {new_w}x{new_h}',
                'data': {
                    'direction': direction,
                    'action': action_name,
                    'width': new_w,
                    'height': new_h,
                    'output_path': output_path,
                }
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    @command(
        category='doc',
        help_text='Get a base64 PNG data URL of a document thumbnail '
                  '(the flattened composite of every visible layer).',
        args={
            '--name': {'type': 'str', 'required': False,
                       'help': 'Document name (defaults to active)'},
            '--max_size': {'type': 'int', 'default': 512,
                           'help': 'Max dimension in pixels'},
        }
    )
    def get_document_thumbnail(self, params):
        try:
            app = Krita.instance()
            name = params.get('name')
            max_size = int(params.get('max_size', 512))

            if name:
                doc = next((d for d in app.documents()
                            if d.name() == name), None)
            else:
                doc = app.activeDocument()

            if not doc:
                return {'success': False,
                        'message': 'No matching document'}

            img = self._fresh_thumbnail(doc, max_size)
            return {
                'success': True,
                'message': f'Thumbnail for {doc.name()}',
                'data': {
                    'name':     doc.name(),
                    'data_url': self._qimage_to_data_url(img),
                    'meta':     self._doc_meta(doc),
                },
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    @command(
        category='doc',
        help_text='Get thumbnails of every open document, plus which '
                  'one is currently active.',
        args={
            '--max_size': {'type': 'int', 'default': 512,
                           'help': 'Max dimension in pixels'},
        }
    )
    def get_all_document_thumbnails(self, params):
        try:
            app = Krita.instance()
            max_size = int(params.get('max_size', 512))
            active = app.activeDocument()
            active_name = active.name() if active else None

            docs = []
            for doc in app.documents():
                img = self._fresh_thumbnail(doc, max_size)
                entry = self._doc_meta(doc)
                entry['data_url'] = self._qimage_to_data_url(img)
                entry['active'] = (doc.name() == active_name)
                docs.append(entry)

            return {
                'success': True,
                'message': f'{len(docs)} document(s)',
                'data': {
                    'documents': docs,
                    'active':    active_name,
                },
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}

    @command(
        category='doc',
        help_text='Report that a document is open, adding a view for it '
                  'if none exists.  This Krita build does not expose '
                  'Window.activateView, so an existing view cannot be '
                  'raised via the Python API; the command returns success '
                  'and leaves the current tab alone.',
        args={
            '--name': {'type': 'str', 'required': True,
                       'help': 'Document name or .kra file path'},
        }
    )
    def activate_document(self, params):
        try:
            app = Krita.instance()
            key = params.get('name', '')
            if not key:
                return {'success': False, 'message': 'No name or path given'}

            def _resolve(candidate):
                try:
                    return os.path.realpath(os.path.expanduser(str(candidate)))
                except Exception:
                    return str(candidate)

            target_norm = _resolve(key)

            doc = None
            for d in app.documents():
                if d.name() == key:
                    doc = d
                    break
                try:
                    fn = d.fileName()
                except Exception:
                    fn = ''
                if fn and _resolve(fn) == target_norm:
                    doc = d
                    break

            if not doc:
                return {'success': False,
                        'message': f'No open document matches "{key}"'}

            window = app.activeWindow()
            if not window:
                return {'success': False,
                        'message': 'No active window'}

            doc_name = doc.name() or key

            # Already active?  Nothing to do.
            try:
                cur = app.activeDocument()
                if cur is not None:
                    try:
                        if cur.name() == doc_name:
                            return {'success': True,
                                    'message': f'Already active: {doc_name}'}
                    except Exception:
                        pass
            except Exception:
                pass

            # Look for an existing view of the target document.
            #
            # Krita's Python API on this build does not expose
            # `Window.activateView`, so we cannot bring the tab to
            # front.  But we MUST NOT call `addView(doc)` when a view
            # already exists — that appends a second (third, fourth…)
            # tab pointing at the same document, and edits in one are
            # visible in all of them (they are views of the same doc,
            # not copies).  The user-visible result is clone tabs that
            # accumulate on every call.
            #
            # So: if any view's document reports the target name, return
            # success.  Try `activateView` defensively in case a future
            # Krita build adds it; if the method is missing or throws,
            # the tab simply stays wherever it was — harmless.
            try:
                views = list(window.views())
            except Exception:
                views = []

            for view in views:
                try:
                    vdoc = view.document()
                except Exception:
                    continue
                if vdoc is None:
                    continue
                match = False
                try:
                    if vdoc is doc:
                        match = True
                    elif vdoc.name() == doc_name:
                        match = True
                except Exception:
                    pass
                if match:
                    try:
                        window.activateView(view)
                    except Exception:
                        pass
                    return {'success': True,
                            'message': f'Existing view for {doc_name}'}

            # No view anywhere.  Adding one is correct — this is the
            # only path on which a new tab should appear.
            try:
                window.addView(doc)
            except Exception as e:
                return {'success': False,
                        'message': f'addView failed: {e}'}
            return {'success': True,
                    'message': f'Opened a view for {doc_name}'}
        except Exception as e:
            return {'success': False, 'message': str(e)}

    @command(
        category='doc',
        help_text='Get a full-resolution base64 PNG data URL of a '
                  'document composite (all visible layers flattened). '
                  'Response carries `data.document` — the doc name the '
                  'composite was read from — so callers that want to pin '
                  'a target document across calls can read it back.',
        args={
            '--name': {'type': 'str', 'required': False,
                       'help': 'Document name (defaults to active)'},
        }
    )
    def get_document_composite_b64(self, params):
        try:
            app = Krita.instance()
            name = params.get('name') if isinstance(params, dict) else None
            if name:
                doc = next((d for d in app.documents()
                            if d.name() == name), None)
            else:
                doc = app.activeDocument()

            if not doc:
                return {'success': False,
                        'message': 'No matching document'}

            # projection() returns a null QImage when the document's
            # composite cache has been invalidated — e.g. a fresh
            # load where no repaint pass has run yet, or a doc whose
            # active layer was just switched from another thread.
            # The same fallback ladder _fresh_thumbnail uses for
            # get_all_document_thumbnails is what's needed here:
            # try projection(), force a refreshProjection() and
            # retry, and finally fall back to doc.thumbnail() at
            # full resolution, which goes through a different render
            # path.
            #
            # Threading: this command is dispatched through
            # _HandlerBox.dispatch, which only spawns a worker thread
            # for commands whose type starts with 'comfy_'.  A
            # non-comfy command runs synchronously on the GUI thread,
            # so refreshProjection() here is safe — it is the same
            # call _fresh_thumbnail already makes when the Krita
            # docker asks for a thumbnail.
            qimg = doc.projection()

            if qimg is None or qimg.isNull():
                try:
                    doc.refreshProjection()
                    qimg = doc.projection()
                except Exception:
                    pass

            if qimg is None or qimg.isNull():
                try:
                    qimg = doc.thumbnail(doc.width(), doc.height())
                except Exception:
                    qimg = None

            if qimg is None or qimg.isNull():
                return {'success': False,
                        'message': 'Document composite is null'}

            data_url = self._qimage_to_data_url(qimg)
            if data_url is None:
                return {'success': False,
                        'message': 'Could not encode composite as PNG'}

            return {
                'success': True,
                'message': f'Got composite for {doc.name()}',
                'data': {
                    'name':     doc.name(),
                    'document': doc.name(),
                    'width':    doc.width(),
                    'height':   doc.height(),
                    'data_url': data_url,
                },
            }
        except Exception as e:
            return {'success': False, 'message': str(e)}