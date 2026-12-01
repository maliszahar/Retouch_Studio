"""Contract and safety tests; model quality is NOT established by these tests."""
import importlib.util
import sys, types
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import numpy as np

try: import tkinter
except ImportError:
    stub = types.ModuleType('tkinter')
    stub.filedialog = types.SimpleNamespace()
    stub.messagebox = types.SimpleNamespace()
    sys.modules['tkinter'] = stub

p = Path(__file__).resolve().parents[1] / 'Retouch_Studio/ТЕСТ_DFINE_1.8.3/test_dfine.py'
spec = importlib.util.spec_from_file_location('test_dfine_app', p)
a = importlib.util.module_from_spec(spec); spec.loader.exec_module(a)
mask1 = np.zeros((20,30), np.uint8); mask1[1:16, 2:20] = 1
mask2 = np.zeros((20,30), np.uint8); mask2[5:19, 5:29] = 1
r = {'labels': np.array([0,1]), 'scores': np.array([.8,.9]), 'masks': np.stack([mask1, mask2])}
mask, score, n = a.select_person(r, {0:'person',1:'cat'}, (6,6), (20,30))
assert np.array_equal(mask, mask1) and score > .79 and n == 1
r['labels'][1] = 0
try: a.select_person(r, {0:'person'}, (6,6), (20,30))
except ValueError as e: assert 'Multiple' in str(e)
else: raise AssertionError('Different overlapping masks must be rejected')
try: a.select_person(r, {0:'person'}, (0,0), (20,30))
except ValueError as e: assert 'No person' in str(e)
else: raise AssertionError('Missing mask not rejected')
try: a.select_person({'labels': np.array([]), 'scores': np.array([])}, {0:'person'}, (0,0), (20,30))
except ValueError as e: assert 'no instance masks' in str(e)
else: raise AssertionError('Missing model masks not rejected')
with TemporaryDirectory() as d:
    file = Path(d) / 'untouched.png'
    file.write_bytes(b'original')
    try: a.write_png(file, np.zeros((2,2,3),np.uint8))
    except FileExistsError: pass
    else: raise AssertionError('Existing file was overwritten')
    assert file.read_bytes() == b'original'
    assert a.sha256_file(file) == '0682c5f2076f099c34cfdd15a9e063849ed437a49677e6fcc5b4198c76575be5'
print('OK: person selection, ambiguity, no mask, non-overwrite, hash')
# Full UI flow against a fake inference backend, without a real GUI or weights.
import cv2
class Window:
    def __init__(self, *a, **k): pass
    def __getattr__(self, name): return lambda *a, **k: None
    def winfo_screenwidth(self): return 1200
    def winfo_screenheight(self): return 1000
    def wait_window(self, window): canvas.click(types.SimpleNamespace(x=10,y=10))
class Canvas:
    def __init__(self): self.click = None
    def pack(self, *a, **kw): pass
    def create_image(self, *a, **kw): pass
    def bind(self, key, func): self.click = func
class Label:
    def __init__(self, *a, **kw): pass
    def pack(self, *a, **kw): pass
class StringVar:
    def __init__(self, *a, **kw): pass
    def set(self, value): pass
class FakeModel:
    task = 'segment'
    names = {0:'person'}
    def __call__(self, img):
        mask = np.zeros(img.shape[:2], dtype=np.uint8)
        mask[3:16,3:16]=1
        return [{'labels':np.array([0]), 'scores':np.array([.8]), 'masks':mask[None]}]
canvas = Canvas()
with TemporaryDirectory() as d:
    tmp=Path(d); photo=tmp/'original.png'; model=tmp/'model.pt'; model.write_bytes(b'fake weights')
    ok,png=cv2.imencode('.png',np.zeros((20,30,3),dtype=np.uint8)); assert ok; photo.write_bytes(png.tobytes())
    before=photo.read_bytes()
    with patch.object(a,'MODEL_PATH',model), patch.object(a,'EXPECTED_SHA256',a.sha256_file(model)), \
         patch.object(a.tk,'Tk',Window,create=True), patch.object(a.tk,'Toplevel',Window,create=True), \
         patch.object(a.tk,'Canvas',lambda *args,**kw:canvas,create=True), \
         patch.object(a.tk,'PhotoImage',lambda *args,**kw:object(),create=True), \
         patch.object(a.tk,'Label',Label,create=True), patch.object(a.tk,'StringVar',StringVar,create=True), \
         patch.object(a.filedialog,'askopenfilename',return_value=str(photo),create=True), \
         patch.object(a.filedialog,'askdirectory',return_value=str(tmp),create=True), \
         patch.object(a.messagebox,'showinfo',create=True), patch.object(a.messagebox,'showerror',create=True), \
         patch.object(a,'load_model',return_value=FakeModel()) as load:
        assert a.main() == 0
        assert load.call_args.kwargs['device']=='cpu' and load.call_args.kwargs['task']=='segment'
    result_dirs = list(tmp.glob('Retouch_DFINE_*')); assert len(result_dirs)==1
    assert (result_dirs[0]/'D_FINE_M.png').exists()
    assert 'D_FINE_M: OK' in (result_dirs[0]/'result.txt').read_text()
    assert photo.read_bytes()==before and model.read_bytes()==b'fake weights'
print('OK: headless mock GUI and output; real pretrained weights still untested')
