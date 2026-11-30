"""Local setup, GUI and safety tests; no claim about pretrained mask quality."""
import hashlib, importlib.util, io, sys, types
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import numpy as np
import cv2

try: import tkinter
except ImportError:
    tk = types.ModuleType('tkinter'); tk.filedialog=types.SimpleNamespace(); tk.messagebox=types.SimpleNamespace(); sys.modules['tkinter']=tk
folder=Path(__file__).resolve().parents[1]/'Retouch_Studio/ТЕСТ_SAM_POSE_1.8.6'
sys.path.insert(0,str(folder))
import setup_model as setup
spec=importlib.util.spec_from_file_location('samtest',folder/'test_sam_pose.py')
a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a)
# Test the actual pinned archive without downloading it; the sandbox obtained it
# from GitHub. No personal photos or real checkpoints are included in tests.
archive=Path('/tmp/bmp_src.zip')
with TemporaryDirectory() as d:
    tmp=Path(d); source=tmp/'source';model=tmp/'weight.pt'; data=b'fake weight'; checksum=hashlib.sha256(data).hexdigest()
    def fake_fetch(url,path,sha,size=None):
        content=archive.read_bytes() if url==setup.SRC_URL else data
        assert hashlib.sha256(content).hexdigest()==sha
        if size is not None: assert len(content)==size
        Path(path).write_bytes(content)
    with patch.object(setup,'SOURCE_DIR',source), patch.object(setup,'MODEL_PATH',model), \
         patch.object(setup,'WEIGHT_SIZE',len(data)), patch.object(setup,'WEIGHT_SHA',checksum), \
         patch.object(setup,'fetch',side_effect=fake_fetch):
        if archive.exists():
            setup.install_source();assert setup.source_ok(source)
            setup.install_source()
            f=source/'bboxmaskpose/sam2/build_sam.py'; f.write_text('changed')
            try:setup.install_source()
            except ValueError as e:assert 'not overwritten' in str(e)
            else:raise AssertionError('Changed source was overwritten')
            assert f.read_text()=='changed'
        setup.install_weight();assert model.read_bytes()==data
        setup.install_weight()
        model.write_bytes(b'other')
        try:setup.install_weight()
        except ValueError as e:assert 'not overwritten' in str(e)
        else:raise AssertionError('Existing model overwritten')
        assert model.read_bytes()==b'other'
    img=tmp/'a.png';img.write_bytes(b'original')
    try:a.write_png(img,np.zeros((2,2,3),np.uint8))
    except FileExistsError:pass
    else:raise AssertionError('Original overwritten')
    assert img.read_bytes()==b'original'

class Window:
    def __init__(self,*a,**kw):pass
    def __getattr__(self,name):return lambda *a,**kw: None
    def winfo_screenwidth(self):return 1200
    def winfo_screenheight(self):return 1000
    def wait_window(self,window):canvas.click(types.SimpleNamespace(x=10,y=10))
class Canvas:
    def __init__(self):self.click=None
    def pack(self,*a,**kw):pass
    def create_image(self,*a,**kw):pass
    def bind(self,key,func):self.click=func
class Label:
    def __init__(self,*a,**kw):pass
    def pack(self,*a,**kw):pass
class StringVar:
    def __init__(self,*a,**kw):pass
    def set(self,value):pass
canvas=Canvas()
with TemporaryDirectory() as d:
    tmp=Path(d);photo=tmp/'original.png';model=tmp/'weight.pt';model.write_bytes(b'weights')
    ok,png=cv2.imencode('.png',np.zeros((20,30,3),np.uint8));assert ok;photo.write_bytes(png.tobytes());original=photo.read_bytes()
    mask=np.zeros((20,30),bool);mask[2:18,2:18]=True
    with patch.object(a,'MODEL_PATH',model),patch.object(a,'WEIGHT_SIZE',7),patch.object(a,'WEIGHT_SHA',a.sha256(model)), \
         patch.object(a,'source_ok',return_value=True),patch.object(a,'predict_mask',return_value=(mask,.7)) as pred, \
         patch.object(a.tk,'Tk',Window,create=True),patch.object(a.tk,'Toplevel',Window,create=True), \
         patch.object(a.tk,'Canvas',lambda *args,**kw:canvas,create=True),patch.object(a.tk,'PhotoImage',lambda *args,**kw:object(),create=True), \
         patch.object(a.tk,'Label',Label,create=True),patch.object(a.tk,'StringVar',StringVar,create=True), \
         patch.object(a.filedialog,'askopenfilename',return_value=str(photo),create=True), \
         patch.object(a.filedialog,'askdirectory',return_value=str(tmp),create=True), \
         patch.object(a.messagebox,'showinfo',create=True),patch.object(a.messagebox,'showerror',create=True):
        assert a.main()==0
        assert pred.call_args.args[1]==(10,10)
    out=list(tmp.glob('Retouch_SAMPOSE_*'));assert len(out)==1
    assert (out[0]/'SAM_pose2seg_1point.png').exists() and 'NO automatic pose' in (out[0]/'result.txt').read_text()
    assert photo.read_bytes()==original and model.read_bytes()==b'weights'
print('OK: verified source, safe downloads, mask output and GUI with mocks; no pretrained inference')
