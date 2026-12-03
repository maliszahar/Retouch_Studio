"""Headless UI-flow regression test: user chooses photo, folder, then face."""
import contextlib
import importlib.util
import io
import sys
import types
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

try:
    import tkinter
except ImportError:
    stub = types.ModuleType('tkinter')
    stub.filedialog = types.SimpleNamespace(askopenfilename=None, askdirectory=None)
    stub.messagebox = types.SimpleNamespace(showinfo=None, showerror=None)
    sys.modules['tkinter'] = stub

import cv2
import numpy as np
root = Path(__file__).resolve().parents[1]
p = root / 'Retouch_Studio/ВИПРАВЛЕННЯ_ТЕСТУ_1.8.1/compare_181.py'
spec = importlib.util.spec_from_file_location('compare_181', p)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class Window:
    def __init__(self, *args, **kwargs): self.destroyed = False
    def title(self, *a): pass
    def geometry(self, *a): pass
    def resizable(self, *a): pass
    def update(self): pass
    def update_idletasks(self): pass
    def lift(self): pass
    def attributes(self, *a): pass
    def winfo_screenwidth(self): return 1200
    def winfo_screenheight(self): return 1000
    def wait_window(self, win):
        assert canvas.callback is not None
        canvas.callback(types.SimpleNamespace(x=12, y=13))
    def protocol(self, *a): pass
    def deiconify(self): pass
    def focus_force(self): pass
    def grab_set(self): pass
    def destroy(self): self.destroyed = True

class Canvas:
    def __init__(self, *a, **kw): self.callback = None
    def pack(self, *a, **kw): pass
    def create_image(self, *a, **kw): pass
    def bind(self, event, callback): self.callback = callback

class Label:
    def __init__(self, *a, **kw): pass
    def pack(self, *a, **kw): pass

class StringVar:
    def __init__(self, value): self.value = value
    def set(self, value): self.value = value

canvas = Canvas()
with TemporaryDirectory() as d:
    tmp = Path(d)
    photo = tmp / 'photo.png'
    img = np.zeros((60, 100, 3), dtype=np.uint8)
    ok, png = cv2.imencode('.png', img)
    assert ok
    photo.write_bytes(png.tobytes())
    original = photo.read_bytes()
    calls = []
    def do_compare(image, point, dest):
        calls.append((image.shape, point, dest))
        return ['dummy: OK']
    with patch.object(m.tk, 'Tk', Window, create=True), \
         patch.object(m.tk, 'Toplevel', Window, create=True), \
         patch.object(m.tk, 'Canvas', lambda *a, **kw: canvas, create=True), \
         patch.object(m.tk, 'PhotoImage', lambda *a, **kw: object(), create=True), \
         patch.object(m.tk, 'Label', Label, create=True), \
         patch.object(m.tk, 'StringVar', StringVar, create=True), \
         patch.object(m.filedialog, 'askopenfilename', return_value=str(photo)), \
         patch.object(m.filedialog, 'askdirectory', return_value=str(tmp)), \
         patch.object(m.messagebox, 'showinfo', create=True), \
         patch.object(m, 'compare', side_effect=do_compare), \
         contextlib.redirect_stdout(io.StringIO()) as out:
        assert m.main() == 0
        text = out.getvalue()
        assert all('STEP '+str(n) in text for n in (1,2,3))
    assert calls and calls[0][1] == (12, 13)
    assert calls[0][2].is_dir() and calls[0][2].parent == tmp
    assert photo.read_bytes() == original
    with patch.object(m.tk, 'Tk', Window, create=True), \
         patch.object(m.tk, 'Label', Label, create=True), \
         patch.object(m.tk, 'StringVar', StringVar, create=True), \
         patch.object(m.filedialog, 'askopenfilename', return_value=''), \
         contextlib.redirect_stdout(io.StringIO()) as out:
        assert m.main() == 0
        assert 'Cancelled: no photo selected' in out.getvalue()
print('OK: photo -> folder -> face; cancelled selection; original remains unchanged')
