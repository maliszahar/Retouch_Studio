"""Retouch Studio 2.0.30: atomic ownership transfer using the existing lasso.

No new contour solver, model, interpolation or writes to original RGB. Cropped
peer patches share the source's original undo/redo transaction. Standalone
Retouch_Lasso remains unchanged.
"""
from copy import copy
import numpy as np
from lasso_core import MaskDoc, MODE_REMOVE


class TransferDoc(MaskDoc):
    def __init__(self, masks, selected, general):
        if (not isinstance(masks, list) or not 2 <= len(masks) <= 4 or
                type(selected) is not int or not 0 <= selected < len(masks) or
                general.ndim != 2 or general.dtype != np.uint8 or
                any(m.shape != general.shape or m.dtype != np.uint8 for m in masks)):
            raise ValueError('Невірні маски людей для передавання.')
        super().__init__(masks[selected])
        self.selected = selected
        self.general = general.copy()
        self.masks = [m.copy() for m in masks]
        self.masks[selected] = self.cur
        self.target = None

    def set_target(self, target):
        if target is not None and (type(target) is not int or not 0 <= target < len(self.masks) or target == self.selected):
            raise ValueError('Оберіть цифру ІНШОЇ людини для передавання.')
        self.target = target

    def _transfer(self, change, target):
        if type(target) is not int or not 0 <= target < len(self.masks) or target == self.selected:
            raise ValueError('Оберіть цифру іншої людини.')
        ch = copy(change)
        ch.after = ch.before.copy()
        limit = self.general[ch.y0:ch.y1, ch.x0:ch.x1]
        pixels = ch.region & (ch.before > 0) & (limit > 0)
        ch.after[pixels] = 0
        ch.transfer_target = target
        ch.peer_patches = []
        for i, mask in enumerate(self.masks):
            if i == self.selected:
                continue
            before = mask[ch.y0:ch.y1, ch.x0:ch.x1].copy()
            after = before.copy()
            if i == target:
                alpha = np.minimum(ch.before[pixels], limit[pixels])
                after[pixels] = np.maximum(before[pixels], alpha)
            else:
                after[pixels] = 0  # No duplicate owners inside the transferred pixels.
            if not np.array_equal(before, after):
                ch.peer_patches.append((i, before, after))
        return ch

    def preview(self, poly, mode, feather_px=0.):
        ch = super().preview(poly, mode, feather_px)
        if ch is not None and mode == MODE_REMOVE and self.target is not None:
            # Ownership is discrete; feathering must not leave two owners.
            ch = self._transfer(ch, self.target)
        return ch

    def _validate_peers(self, ch, after=False):
        for i, before, new in getattr(ch, 'peer_patches', []):
            current = self.masks[i][ch.y0:ch.y1, ch.x0:ch.x1]
            if not np.array_equal(current, new if after else before):
                raise RuntimeError('Маски змінилися після перегляду. Передавання не застосовано.')

    def _write_peers(self, ch, after):
        for i, before, new in getattr(ch, 'peer_patches', []):
            self.masks[i][ch.y0:ch.y1, ch.x0:ch.x1] = new if after else before

    def apply(self, ch):
        self._validate_peers(ch)
        super().apply(ch)  # Validates the source BEFORE any mask is changed.
        self._write_peers(ch, True)

    def undo(self):
        if self.undo_stack:
            self._validate_peers(self.undo_stack[-1], after=True)
        ch = super().undo()
        if ch is not None:
            self._write_peers(ch, False)
        return ch

    def redo(self):
        if self.redo_stack:
            self._validate_peers(self.redo_stack[-1])
        ch = super().redo()
        if ch is not None:
            self._write_peers(ch, True)
        return ch

    def promote_last_removal(self, target):
        """Reuse the exact last removal contour AFTER Enter, without retracing.

        Replace that one undo entry: Ctrl+Z restores BOTH original masks.
        Never guess from a simplified journal polygon or the current cursor.
        """
        if not self.undo_stack or self.redo_stack:
            raise ValueError('Спершу замкніть контур у режимі «Прибрати».')
        old = self.undo_stack[-1]
        if old.mode != MODE_REMOVE or hasattr(old, 'transfer_target') or old.n_changed == 0:
            raise ValueError('Передати можна лише останнє звичайне прибирання.')
        current = self.cur[old.y0:old.y1, old.x0:old.x1]
        if not np.array_equal(current, old.after):
            raise RuntimeError('Остання обводка вже змінилася; передавання не застосовано.')
        ch = self._transfer(old, target)
        self._validate_peers(ch)
        current[:] = ch.after
        self._write_peers(ch, True)
        self.undo_stack[-1] = ch
        self.version += 1
        return ch


def transfer_app(base, masks, selected, general):
    """Integrated-window controls; the original session and its bindings stay."""
    class TransferApp(base):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            from types import MethodType
            doc = TransferDoc(masks, selected, general)
            self.doc = doc
            self.sess.doc = doc
            self.mask_version = -1
            original_preview = self.sess._build_preview
            original_confirm = self.sess.confirm
            original_invert = self.sess.begin_inversion

            def preview(session):
                original_preview()
                ch = session.preview
                if ch is not None and hasattr(ch, 'transfer_target'):
                    session.message = (f'Блакитне: передати від №{selected+1} до №{ch.transfer_target+1}. '
                                       'Передаються лише наявні пікселі вибраної людини, без пом’якшення.')

            def confirm(session):
                ch = session.preview
                n = original_confirm()
                if n and hasattr(ch, 'transfer_target'):
                    session.log[-1]['transfer_target'] = ch.transfer_target
                    session.message = f'Передано від №{selected+1} до №{ch.transfer_target+1}: {n} пікс. Ctrl+Z скасовує обидві маски.'
                return n

            def invert(session, contour_id):
                active = dict(session.active_contours())
                index = active.get(contour_id)
                if doc.target is not None or (index is not None and 'transfer_target' in session.log[index]):
                    session.message = 'Передавання не інвертується подвійним кліком. Ctrl+Z скасовує обидві маски.'
                    return False
                return original_invert(contour_id)

            self.sess._build_preview = MethodType(preview, self.sess)
            self.sess.confirm = MethodType(confirm, self.sess)
            self.sess.begin_inversion = MethodType(invert, self.sess)

        def _on_mode(self):
            mode = self.mode_var.get()
            if mode == 'transfer':
                try:
                    self.doc.set_target(self._target_index())
                    self.settings.mode = MODE_REMOVE
                    self.sess.refresh_preview()
                    self.sess.message = f'Передати від №{selected+1} до №{self.doc.target+1}: обведіть ділянку → Enter. Або передайте останнє прибирання кнопкою вгорі.'
                except ValueError as error:
                    self.mode_var.set(MODE_REMOVE)
                    self.doc.set_target(None)
                    self.settings.mode = MODE_REMOVE
                    self.sess.message = str(error)
                self.redraw()
            else:
                self.doc.set_target(None)
                super()._on_mode()

        def _target_index(self):
            value = self.transfer_target_var.get()
            if value not in self._target_labels:
                raise ValueError('Оберіть цифру іншої людини у списку «Передати до».')
            return self._target_labels[value]

        def _target_changed(self, _event=None):
            if self.mode_var.get() == 'transfer':
                self._on_mode()

        def _transfer_last(self):
            try:
                if self.sess.state != self.sess.IDLE:
                    raise ValueError('Спершу завершіть контур клавішею Enter.')
                target = self._target_index()
                ch = self.doc.promote_last_removal(target)
                if 0 <= ch.op_index < len(self.sess.log):
                    self.sess.log[ch.op_index]['transfer_target'] = target
                    self.sess.log[ch.op_index]['changed_px'] = ch.n_changed
                self.sess.message = f'Останнє прибирання передано від №{selected+1} до №{target+1}. Ctrl+Z повертає обидві маски.'
            except (ValueError, RuntimeError) as error:
                self.sess.message = str(error)
            self.redraw()

        def _on_double(self, event):
            mode = self.mode_var.get()
            result = super()._on_double(event)
            # Original App restores settings.mode ("remove"), not our UI-only
            # ownership mode. Do not leave a hidden active transfer behind.
            if mode == 'transfer':
                self.mode_var.set('transfer')
            return result

        def _on_key(self, event):
            # Standalone's D key cycles only its three original modes.
            if self._key(event) == 'd' and self.mode_var.get() == 'transfer':
                self.mode_var.set(MODE_REMOVE)
                self.doc.set_target(None)
            return super()._on_key(event)

        def install_transfer_controls(self, parent, tk, ttk):
            self._target_labels = {f'Людина №{i+1}':i for i in range(len(masks)) if i != selected}
            initial = next(iter(self._target_labels)) if len(self._target_labels) == 1 else ''
            self.transfer_target_var = tk.StringVar(value=initial)
            row = ttk.Frame(parent)
            row.pack(side='top', fill='x', pady=(4, 0))
            ttk.Label(row, text=f'Редагуємо №{selected+1}. Передати до:').pack(side='left')
            box = ttk.Combobox(row, textvariable=self.transfer_target_var, state='readonly',
                               values=list(self._target_labels), width=14)
            box.pack(side='left', padx=5)
            box.bind('<<ComboboxSelected>>', self._target_changed)
            tk.Radiobutton(row, text='ПЕРЕДАТИ · блакитне', variable=self.mode_var, value='transfer',
                           command=self._on_mode, fg='#008eb5').pack(side='left', padx=5)
            ttk.Button(row, text='Передати останнє прибирання', command=self._transfer_last).pack(side='left', padx=5)

    return TransferApp
