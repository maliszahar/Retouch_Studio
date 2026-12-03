"""Synthetic ONNX, file-safety, and GUI tests; not a pretrained inference test."""
import sys, types, tempfile, hashlib
from pathlib import Path
from unittest.mock import patch
try: import tkinter
except ImportError:
    tk=types.ModuleType('tkinter');tk.filedialog=types.SimpleNamespace();tk.messagebox=types.SimpleNamespace();sys.modules['tkinter']=tk
import numpy as np, onnx
from onnx import helper, TensorProto, numpy_helper
from PIL import Image
from io import BytesIO
root=Path(__file__).resolve().parents[1];folder=root/'Retouch_Studio/ТЕСТ_RF_SAM2_1.8.8';sys.path.insert(0,str(folder))
import models, inference, test_models


def graph(path, inputs, outputs):
    ins=[helper.make_tensor_value_info(n,TensorProto.FLOAT,s) for n,s in inputs]
    outs=[helper.make_tensor_value_info(n,TensorProto.FLOAT,list(a.shape)) for n,a in outputs.items()]
    nodes=[helper.make_node('Constant',[],[n],value=numpy_helper.from_array(a)) for n,a in outputs.items()]
    g=helper.make_graph(nodes,'fake',ins,outs)
    m=helper.make_model(g,opset_imports=[helper.make_opsetid('',18)],ir_version=8)
    onnx.save(m,path)


with tempfile.TemporaryDirectory() as d:
    tmp=Path(d); files={name:tmp/name for name in models.ITEMS}
    masks=np.full((1,2,108,108),-10,dtype=np.float32);masks[0,0,:,:54]=10;masks[0,1,:,54:]=10
    labels=np.full((1,2,91),-10,dtype=np.float32);labels[0,:,1]=5
    boxes=np.array([[[.25,.5,.5,1],[.75,.5,.5,1]]],np.float32)
    graph(files['rfdetr-seg-medium.onnx'], [('input',[1,3,432,432])], {'dets':boxes,'labels':labels,'masks':masks})
    feats={'high_res_feats_0':np.zeros((1,32,256,256),np.float32), 'high_res_feats_1':np.zeros((1,64,128,128),np.float32),'image_embed':np.zeros((1,256,64,64),np.float32)}
    # Reversed order deliberately: inference must request features by name.
    graph(files['sam2.1_hiera_tiny_encoder.onnx'],[('image',[1,3,1024,1024])],dict(reversed(list(feats.items()))))
    samp=np.full((1,3,256,256),-2,np.float32);samp[0,:,30:200,20:180]=2
    din=[(n,list(a.shape)) for n,a in feats.items()]+[('point_coords',[1,'n',2]),('point_labels',[1,'n']),('mask_input',[1,1,256,256]),('has_mask_input',[1])]
    graph(files['sam2.1_hiera_tiny_decoder.onnx'],din,{'masks':samp,'iou_predictions':np.array([[.1,.8,.5]],np.float32)})
    photo=tmp/'photo.png';Image.new('RGB',(60,40),(50,100,150)).save(photo);original=photo.read_bytes();img=test_models.load_image(photo)
    with patch.object(inference,'verify',side_effect=lambda n:files[n]):
        rf=inference.session('rfdetr-seg-medium.onnx');(score,mask,box),count=inference.select_rf(rf,img,(10,15))
        assert count==1 and mask[15,10] and not mask[15,50] and score>.9
        s=inference.SAM2(img);m,score=s.predict((10,15));assert m.shape==(40,60) and abs(score-.8)<1e-6
        guided,score=s.predict((10,15),box);assert np.array_equal(m,guided)
        class Capture:
            def run(self,names,inputs):
                assert inputs['point_labels'].dtype==np.float32
                assert inputs['point_labels'].tolist()==[[2.,3.,1.]]
                assert inputs['point_coords'].shape==(1,3,2)
                return s_real.run(names,inputs)
        s_real=s.decoder;s.decoder=Capture();s.predict((10,15),box)
        out=tmp/'results';out.mkdir();assert test_models.execute(img,(10,15),out)==3
        assert all((out/n).exists() for n in ['RF_DETR_M.png','SAM2_TINY_1point.png','RF_BOX_SAM2.png','result.txt'])
        assert 'NOT full agent pipeline' in (out/'result.txt').read_text();assert photo.read_bytes()==original
    # Rerun safety: existing files must never be overwritten.
    model=tmp/'existing.onnx'; model.write_bytes(b'existing');data=b'data';sha=hashlib.sha256(data).hexdigest()
    with patch.object(models,'MODEL_DIR',tmp),patch.dict(models.ITEMS,{'existing.onnx':('https://example.test',len(data),sha)},clear=True):
        try:models.install('existing.onnx')
        except ValueError:pass
        else:raise AssertionError('replaced different file')
        assert model.read_bytes()==b'existing'
    # Download, checksum and reuse without overwriting any other file.
    with patch.object(models,'MODEL_DIR',tmp),patch.dict(models.ITEMS,{'new.onnx':('https://example.test',len(data),sha)},clear=True),patch.object(models.urllib.request,'urlopen',return_value=BytesIO(data)):
        models.install('new.onnx');models.install('new.onnx');assert (tmp/'new.onnx').read_bytes()==data
    with patch.object(models,'MODEL_DIR',tmp),patch.dict(models.ITEMS,{'bad.onnx':('https://example.test',len(data),'0'*64)},clear=True),patch.object(models.urllib.request,'urlopen',return_value=BytesIO(data)):
        try:models.install('bad.onnx')
        except ValueError:pass
        else:raise AssertionError('accepted wrong checksum')
        assert not (tmp/'bad.onnx').exists() and not list(tmp.glob('.retouch188-*'))
print('OK: synthetic ONNX CPU sessions, named outputs, prompts, PNG, independent results and safe installer; no real weights or Windows')

# Headless GUI orchestration, including click coordinates; inference is mocked.
class Window:
    def __init__(self,*a,**kw):pass
    def __getattr__(self,name):return lambda *a,**kw:None
    def winfo_screenwidth(self):return 1200
    def winfo_screenheight(self):return 1000
    def wait_window(self,win):canvas.callback(types.SimpleNamespace(x=10,y=15))
class Canvas:
    def __init__(self,*a,**kw):self.callback=None
    def pack(self,*a,**kw):pass
    def create_image(self,*a,**kw):pass
    def bind(self,k,f):self.callback=f
class Label:
    def __init__(self,*a,**kw):pass
    def pack(self,*a,**kw):pass
class Var:
    def __init__(self,*a,**kw):pass
    def set(self,value):pass
canvas=Canvas()
with tempfile.TemporaryDirectory() as d:
    p=Path(d)/'original.png';Image.new('RGB',(60,40)).save(p);before=p.read_bytes()
    with patch.object(test_models.tk,'Tk',Window,create=True),patch.object(test_models.tk,'Toplevel',Window,create=True), \
         patch.object(test_models.tk,'Canvas',lambda *a,**kw:canvas,create=True),patch.object(test_models.tk,'Label',Label,create=True), \
         patch.object(test_models.tk,'StringVar',Var,create=True),patch.object(test_models.ImageTk,'PhotoImage',lambda *a,**kw:object()), \
         patch.object(test_models.filedialog,'askopenfilename',return_value=str(p),create=True), \
         patch.object(test_models.filedialog,'askdirectory',return_value=d,create=True), \
         patch.object(test_models.messagebox,'showinfo',create=True),patch.object(test_models.messagebox,'showerror',create=True), \
         patch.object(test_models,'execute',return_value=3) as run:
        assert test_models.main()==0
        assert run.call_args.args[1]==(10,15)
        assert len(list(Path(d).glob('Retouch_RF_SAM2_*')))==1
        assert p.read_bytes()==before
print('OK: headless GUI orchestration')
