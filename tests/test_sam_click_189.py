"""Mocked decoder and headless UI checks; not pretrained inference or Windows."""
import sys,types,tempfile,importlib.util
from pathlib import Path
from unittest.mock import patch
try: import tkinter
except ImportError:
    tk=types.ModuleType('tkinter');tk.filedialog=types.SimpleNamespace();tk.messagebox=types.SimpleNamespace();sys.modules['tkinter']=tk
import numpy as np
from PIL import Image
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'Retouch_Studio/ТЕСТ_RF_SAM2_1.8.8'))
spec=importlib.util.spec_from_file_location('click189',root/'Retouch_Studio/ТЕСТ_КЛІКУ_SAM2_1.8.9/correction_189.py')
a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a)

class Decoder:
    def __init__(self):self.calls=[];self.fail=False
    def run(self,names,inputs):
        if self.fail:raise RuntimeError('test decoder error')
        assert names==['masks','iou_predictions']
        assert inputs['point_labels'].dtype==np.float32
        assert inputs['point_coords'].dtype==np.float32
        self.calls.append(inputs)
        logits=np.full((1,3,256,256),-1,np.float32)
        logits[0,1,20:220,20:220]=1
        labels=inputs['point_labels'][0].tolist()
        if len(labels)>3 and labels[-1]==0:logits[0,1,80:130,80:130]=-1
        if len(labels)>3 and labels[-1]==1:logits[0,1,0:10,0:10]=1
        return logits,np.array([[.1,.9,.2]],np.float32)

class Sam:
    def __init__(self):self.w=100;self.h=80;self.feats={};self.decoder=Decoder()
s=Sam();e=a.Correction(s,(20,30),(0,0,99,79));initial=e.mask.copy()
assert s.decoder.calls[-1]['point_labels'].tolist()==[[2.,3.,1.]]
assert np.allclose(s.decoder.calls[-1]['point_coords'][0,2],[204.8,384.0])
e.apply((40,40),0); assert s.decoder.calls[-1]['point_labels'].tolist()==[[2.,3.,1.,0.]]
assert np.any(initial & ~e.mask);after=e.mask.copy()
e.apply((10,10),1);assert s.decoder.calls[-1]['point_labels'].tolist()==[[2.,3.,1.,0.,1.]]
assert np.any(e.mask & ~initial);e.undo();assert np.array_equal(e.mask,after)
s.decoder.fail=True
try:e.apply((30,30),0)
except RuntimeError:pass
else:raise AssertionError('failed decode accepted')
assert np.array_equal(e.mask,after) and len(e.points)==1
s.decoder.fail=False
e.reset();assert np.array_equal(e.mask,initial) and e.points==[]
e.apply((40,40),0)
with tempfile.TemporaryDirectory() as d:
    img=Image.new('RGB',(100,80),(50,80,100));p=Path(d);a.save_results(p,img,e)
    assert (p/'1_BEFORE.png').is_file() and (p/'2_AFTER.png').is_file()
    log=(p/'result.txt').read_text();assert '0 remove, 1 add' in log and 'Pixels removed=' in log
    old=(p/'1_BEFORE.png').read_bytes()
    try:a.save_results(p,img,e)
    except FileExistsError:pass
    else:raise AssertionError('existing results overwritten')
    assert (p/'1_BEFORE.png').read_bytes()==old

# Instantiate the full editor with Tk replaced by small widget mocks, simulate zoom,
# an actual click callback and then the save button.
buttons={};canvases=[]
class Variable:
    def __init__(self,value=None,**kw):self.val=value
    def set(self,v):self.val=v
    def get(self):return self.val
class Widget:
    def __init__(self,*args,**kw):
        self.args=args;self.kw=kw;self.width=kw.get('width',100);self.height=kw.get('height',80)
        if kw.get('text'):buttons[kw['text']]=self
        if 'highlightthickness' in kw:canvases.append(self)
    def __getattr__(self,n):return lambda *a,**kw:None
    def winfo_screenwidth(self):return 1200
    def winfo_screenheight(self):return 1000
    def winfo_width(self):return self.width
    def winfo_height(self):return self.height
    def canvasx(self,x):return x
    def canvasy(self,y):return y
    def bind(self,event,callback):self.callback=callback
    def wait_window(self,win):
        buttons['Збільшити +'].kw['command']()
        canvases[-1].callback(types.SimpleNamespace(x=20,y=30))
        buttons['Зберегти результат'].kw['command']()
with patch.object(a.tk,'Toplevel',Widget,create=True),patch.object(a.tk,'Frame',Widget,create=True), \
     patch.object(a.tk,'Radiobutton',Widget,create=True),patch.object(a.tk,'Button',Widget,create=True), \
     patch.object(a.tk,'Checkbutton',Widget,create=True),patch.object(a.tk,'Label',Widget,create=True), \
     patch.object(a.tk,'Canvas',Widget,create=True),patch.object(a.tk,'Scrollbar',Widget,create=True), \
     patch.object(a.tk,'IntVar',Variable,create=True),patch.object(a.tk,'BooleanVar',Variable,create=True), \
     patch.object(a.tk,'StringVar',Variable,create=True),patch.object(a.ImageTk,'PhotoImage',lambda *args,**kw:object()):
    e.reset();editor=a.Editor(Widget(),Image.new('RGB',(100,80)),e)
    assert editor.saved and len(e.points)==1 and e.points[0][1]==0
    assert e.points[0][0]==(13,20),e.points
print('OK: prompt tensor, correction, undo, failed decoder safety, file protection and simulated GUI; no real models')

# Run a synthetic ONNX decoder through real onnxruntime, including 4+ prompt tokens.
# This checks our runtime contract, not the structure or quality of the pretrained file.
import onnx, onnxruntime as ort
from onnx import helper,TensorProto,numpy_helper
from inference import SAM2
with tempfile.TemporaryDirectory() as d:
    ins=[helper.make_tensor_value_info(n,TensorProto.FLOAT,shape) for n,shape in [
        ('image_embed',[1,256,64,64]),('high_res_feats_0',[1,32,256,256]),('high_res_feats_1',[1,64,128,128]),
        ('point_coords',[1,'p',2]),('point_labels',[1,'p']),('mask_input',[1,1,256,256]),('has_mask_input',[1])]]
    vals={'masks':np.random.default_rng(1).standard_normal((1,3,256,256)).astype(np.float32),
          'iou_predictions':np.array([[.1,.9,.2]],np.float32)}
    nodes=[helper.make_node('Constant',[],[name],value=numpy_helper.from_array(val)) for name,val in vals.items()]
    outs=[helper.make_tensor_value_info(n,TensorProto.FLOAT,list(v.shape)) for n,v in vals.items()]
    model=helper.make_model(helper.make_graph(nodes,'fake',ins,outs),opset_imports=[helper.make_opsetid('',18)],ir_version=8)
    path=Path(d)/'test.onnx';onnx.save(model,path)
    sam=SAM2.__new__(SAM2);sam.w=100;sam.h=80;sam.decoder=ort.InferenceSession(str(path),providers=['CPUExecutionProvider'])
    sam.feats={'image_embed':np.zeros((1,256,64,64),np.float32),'high_res_feats_0':np.zeros((1,32,256,256),np.float32),'high_res_feats_1':np.zeros((1,64,128,128),np.float32)}
    mask_old,score_old=sam.predict((20,30),box=(0,0,99,79))
    mask_new,score_new=a.predict(sam,(20,30),(0,0,99,79),[])
    assert np.array_equal(mask_old,mask_new) and score_old==score_new
    mask_new,_=a.predict(sam,(20,30),(0,0,99,79),[((40,40),0),((10,10),1)])
    assert mask_new.shape==(80,100)
print('OK: ONNX Runtime synthetic decoder accepts cumulative prompts; baseline matches 1.8.8')
