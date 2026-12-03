"""Safety and inference-contract tests, not a claim of pretrained model quality."""
import hashlib, importlib.util, io, sys, types
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import numpy as np
import torch

try: import tkinter
except ImportError:
    tk = types.ModuleType('tkinter')
    tk.filedialog = types.SimpleNamespace()
    tk.messagebox = types.SimpleNamespace()
    sys.modules['tkinter'] = tk

folder = Path(__file__).resolve().parents[1]/'Retouch_Studio/ТЕСТ_MASK2FORMER_1.8.4'
sys.path.insert(0, str(folder))
import download_model as dl
spec = importlib.util.spec_from_file_location('maskapp',folder/'test_mask2former.py')
a = importlib.util.module_from_spec(spec); spec.loader.exec_module(a)
with TemporaryDirectory() as d:
    tmp = Path(d); data = b'fake model'; digest=hashlib.sha256(data).hexdigest()
    with patch.object(dl.urllib.request,'urlopen',return_value=io.BytesIO(data)):
        dl.download_one(tmp,'file',('sha256',len(data),digest))
    assert (tmp/'file').read_bytes() == data
    with patch.object(dl.urllib.request,'urlopen',side_effect=AssertionError('must not download')):
        dl.download_one(tmp,'file',('sha256',len(data),digest))
    try: dl.download_one(tmp,'file',('sha256',len(data),'0'*64))
    except RuntimeError: pass
    else: raise AssertionError('Existing file was overwritten')
    assert (tmp/'file').read_bytes() == data
    with patch.object(dl.urllib.request,'urlopen',return_value=io.BytesIO(data)):
        try: dl.download_one(tmp,'bad',('sha256',len(data),'0'*64))
        except ValueError: pass
        else: raise AssertionError('Bad hash accepted')
    assert not (tmp/'bad').exists() and not list(tmp.glob('*.part'))
    blob_hash=hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()
    assert dl.valid(tmp/'file','git',len(data),blob_hash)
    with patch.object(dl.os,'link',side_effect=OSError('no hard links')):
        with patch.object(dl.urllib.request,'urlopen',return_value=io.BytesIO(data)):
            dl.download_one(tmp,'fallback',('sha256',len(data),digest))
    assert (tmp/'fallback').read_bytes()==data

m1=np.zeros((20,30),np.uint8);m1[2:16,2:20]=1
m2=np.zeros((20,30),np.uint8);m2[5:19,5:29]=1
r={'segmentation':torch.tensor(np.stack([m1,m2])), 'segments_info':[{'label_id':0,'score':.8},{'label_id':1,'score':.9}]}
mask,score,n=a.select_person(r,{0:'person',1:'cat'},(6,6),(20,30))
assert np.array_equal(mask,m1) and score==.8 and n==1
r['segments_info'][1]['label_id']=0
try: a.select_person(r,{0:'person'},(6,6),(20,30))
except ValueError as e: assert 'Multiple' in str(e)
else: raise AssertionError('ambiguity not rejected')
try: a.select_person({'segmentation': torch.zeros(20,30), 'segments_info': []},{0:'person'},(6,6),(20,30))
except ValueError as e: assert 'no segments' in str(e)
else: raise AssertionError('empty result not rejected')
with TemporaryDirectory() as d:
    p=Path(d)/'x.png';p.write_bytes(b'original')
    try:a.write_png(p,np.zeros((2,2,3),dtype=np.uint8))
    except FileExistsError:pass
    else:raise AssertionError('overwrote existing image')
    assert p.read_bytes()==b'original'

# Official postprocessor, synthetic logits, binary maps mapped to instance metadata.
from transformers import Mask2FormerImageProcessor
proc = Mask2FormerImageProcessor(size={'height':64,'width':64})
cls=torch.tensor([[[10.,-10.,-10.]]])
logits=torch.full((1,1,16,16),-10.);logits[:,:,2:14,2:14]=10.
out=types.SimpleNamespace(class_queries_logits=cls,masks_queries_logits=logits)
result=proc.post_process_instance_segmentation(out,threshold=.3,target_sizes=[(20,30)],return_binary_maps=True)[0]
mask,score,n=a.select_person(result,{0:'person',1:'cat'},(15,10),(20,30))
assert mask.shape==(20,30) and mask[10,15] and n==1
print('OK: download safety, selection, ambiguity, non-overwrite, actual Transformers postprocessing')
# Drive the whole GUI flow with a synthetic backend; do not require a display.
import cv2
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
class Model:
    config=types.SimpleNamespace(id2label={0:'person'})
    def to(self,device):assert device=='cpu'; return self
    def eval(self):return self
    def __call__(self,**kw):return 'model-output'
class Processor:
    def __call__(self,**kw):return {}
    def post_process_instance_segmentation(self,outputs,threshold,target_sizes,return_binary_maps):
        assert outputs=='model-output' and return_binary_maps
        h,w=target_sizes[0];m=np.zeros((1,h,w),np.uint8);m[0,2:18,2:18]=1
        return [{'segmentation':torch.tensor(m),'segments_info':[{'label_id':0,'score':.8}]}]
canvas=Canvas()
with TemporaryDirectory() as d:
    tmp=Path(d); photo=tmp/'original.png'
    ok,png=cv2.imencode('.png',np.zeros((20,30,3),dtype=np.uint8));assert ok;photo.write_bytes(png.tobytes())
    original=photo.read_bytes()
    with patch.object(a.tk,'Tk',Window,create=True), patch.object(a.tk,'Toplevel',Window,create=True), \
         patch.object(a.tk,'Canvas',lambda *args,**kw:canvas,create=True), \
         patch.object(a.tk,'PhotoImage',lambda *args,**kw:object(),create=True), \
         patch.object(a.tk,'Label',Label,create=True),patch.object(a.tk,'StringVar',StringVar,create=True), \
         patch.object(a.filedialog,'askopenfilename',return_value=str(photo),create=True), \
         patch.object(a.filedialog,'askdirectory',return_value=str(tmp),create=True), \
         patch.object(a.messagebox,'showinfo',create=True),patch.object(a.messagebox,'showerror',create=True), \
         patch.object(a,'valid',return_value=True), \
         patch.object(a.AutoImageProcessor,'from_pretrained',return_value=Processor()), \
         patch.object(a.Mask2FormerForUniversalSegmentation,'from_pretrained',return_value=Model()):
        assert a.main()==0
    dirs=list(tmp.glob('Retouch_MASK2_*')); assert len(dirs)==1
    assert (dirs[0]/'Mask2Former_Large.png').exists() and 'Mask2Former_Large: OK' in (dirs[0]/'result.txt').read_text()
    assert photo.read_bytes()==original
print('OK: mock GUI flow and original photo unchanged')
