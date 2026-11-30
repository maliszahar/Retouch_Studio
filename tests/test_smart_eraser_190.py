"""Safety, prompt, real synthetic ONNX runtime, and headless GUI tests; no pretrained models."""
import sys,types,tempfile,importlib.util
from pathlib import Path
from unittest.mock import patch
try:import tkinter
except ImportError:
    tk=types.ModuleType('tkinter');tk.filedialog=types.SimpleNamespace();tk.messagebox=types.SimpleNamespace();sys.modules['tkinter']=tk
import numpy as np
from PIL import Image
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'Retouch_Studio/ТЕСТ_RF_SAM2_1.8.8'))
spec=importlib.util.spec_from_file_location('smart190',root/'Retouch_Studio/ТЕСТ_РОЗУМНОЇ_ГУМКИ_1.9.0/smart_eraser_190.py')
a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a)

class Decoder:
    def __init__(self):self.calls=[];self.fail=False
    def run(self,names,inputs):
        if self.fail:raise RuntimeError('synthetic failure')
        assert names==['masks','iou_predictions']
        assert inputs['point_labels'].dtype==np.float32 and inputs['point_coords'].dtype==np.float32
        self.calls.append(inputs)
        masks=np.full((1,3,256,256),-1,np.float32);masks[0,1,40:160,40:160]=1
        if 0.0 in inputs['point_labels'][0]:masks[0,1,40:70,40:70]=-1
        return masks,np.array([[.1,.9,.2]],np.float32)
class Sam:
    def __init__(self):self.w=100;self.h=80;self.feats={};self.decoder=Decoder()

s=Sam();base=np.zeros((80,100),bool);base[10:70,10:90]=True
edit=a.MaskEditor(s,base);before=edit.mask.copy()
try:edit.propose([(12,12)],0)
except ValueError:pass
else:raise AssertionError('protect without target accepted')
assert not s.decoder.calls and np.array_equal(edit.mask,before)
edit.propose([(25,25),(26,25),(30,30),(40,40)],1)
assert np.array_equal(edit.mask,before),'proposal modified mask'
first=edit.proposal.copy(); assert edit.last_preview is not None
positives=s.decoder.calls[-1]['point_labels'][0].tolist()
assert len(positives)>=2 and all(x==1.0 for x in positives)
assert s.decoder.calls[-1]['point_coords'].shape==(1,len(positives),2)
edit.propose([(20,20)],0); assert s.decoder.calls[-1]['point_labels'].tolist()==[positives+[0.]]
proposal=edit.proposal.copy();assert np.any(first & ~proposal) and np.array_equal(edit.mask,before)
s.decoder.fail=True
try:edit.propose([(70,50)],1)
except RuntimeError:pass
else:raise AssertionError('decoder failure accepted')
assert np.array_equal(edit.proposal,proposal) and np.array_equal(edit.mask,before) and len(edit.strokes)==2
s.decoder.fail=False
rgb=Image.new('RGB',(100,80),(50,100,150)); rendered=np.asarray(a.preview(rgb,edit.mask,proposal))
assert (rendered[20,20,0]>rendered[20,20,1]) if proposal[20,20] and edit.mask[20,20] else True
edit.apply();assert np.array_equal(edit.mask,before & ~proposal)
assert not np.any(edit.mask & ~before),'smart erase added pixels'
assert np.array_equal(edit.mask[~proposal],before[~proposal]),'pixels outside confirmed candidate changed'
edit.undo();assert np.array_equal(edit.mask,before)
edit.hard([(30,30),(40,30)],4,False);hard=edit.mask.copy()
assert not hard[30,35] and hard[50,70]==before[50,70]
edit.hard([(35,30)],4,True);assert edit.mask[30,35]
edit.undo();assert np.array_equal(edit.mask,hard)
edit.reset();assert np.array_equal(edit.mask,before)
edit.propose([(25,25),(40,40)],1);edit.apply()
with tempfile.TemporaryDirectory() as d:
    p=Path(d);original=p/'original.png';rgb.save(original);saved=original.read_bytes()
    a.save_results(p,rgb,edit)
    assert all((p/n).is_file() for n in ('1_BEFORE.png','2_AFTER.png','3_PREVIEW.png','result.txt'))
    assert 'not necessarily applied' in (p/'result.txt').read_text()
    data=(p/'1_BEFORE.png').read_bytes()
    try:a.save_results(p,rgb,edit)
    except FileExistsError:pass
    else:raise AssertionError('existing result overwritten')
    assert (p/'1_BEFORE.png').read_bytes()==data and original.read_bytes()==saved
print('OK: proposal isolation, negative marks, subtract-only, undo, hard brush, and files')

# Actual ONNX Runtime with synthetic constant-output decoder and dynamic point axes.
import onnx,onnxruntime as ort
from onnx import helper,TensorProto,numpy_helper
from inference import SAM2
with tempfile.TemporaryDirectory() as d:
    ins=[helper.make_tensor_value_info(n,TensorProto.FLOAT,shape) for n,shape in [
        ('image_embed',[1,256,64,64]),('high_res_feats_0',[1,32,256,256]),('high_res_feats_1',[1,64,128,128]),
        ('point_coords',[1,'p',2]),('point_labels',[1,'p']),('mask_input',[1,1,256,256]),('has_mask_input',[1])]]
    vals={'masks':np.zeros((1,3,256,256),np.float32),'iou_predictions':np.array([[.1,.9,.2]],np.float32)}
    nodes=[helper.make_node('Constant',[],[n],value=numpy_helper.from_array(v)) for n,v in vals.items()]
    outs=[helper.make_tensor_value_info(n,TensorProto.FLOAT,list(v.shape)) for n,v in vals.items()]
    model=helper.make_model(helper.make_graph(nodes,'fake',ins,outs),opset_imports=[helper.make_opsetid('',18)],ir_version=8)
    path=Path(d)/'fake.onnx';onnx.save(model,path)
    sam=SAM2.__new__(SAM2);sam.w=100;sam.h=80;sam.decoder=ort.InferenceSession(str(path),providers=['CPUExecutionProvider'])
    sam.feats={'image_embed':np.zeros((1,256,64,64),np.float32),'high_res_feats_0':np.zeros((1,32,256,256),np.float32),'high_res_feats_1':np.zeros((1,64,128,128),np.float32)}
    mask,score=a.predict_candidate(sam,[(1,[(20,30),(21,32)]),(0,[(80,70)])])
    assert mask.shape==(80,100) and abs(score-.9)<1e-6
print('OK: synthetic ONNX Runtime supports multiple stroke prompts')

# Headless editor: simulate stroke preview, explicitly decline then accept, undo,
# hard brush and save. No inference on real pretrained weights.
buttons={};canvases=[];questions=[]
class Variable:
    def __init__(self,value=None,**kw):self.val=value
    def set(self,v):self.val=v
    def get(self):return self.val
class Widget:
    def __init__(self,*args,**kw):
        self.kw=kw;self.width=kw.get('width',100);self.height=kw.get('height',80);self.callbacks={}
        if kw.get('text'):buttons[kw['text']]=self
        if 'highlightthickness' in kw:canvases.append(self)
    def __getattr__(self,n):return lambda *a,**kw:None
    def winfo_screenwidth(self):return 1200
    def winfo_screenheight(self):return 1000
    def winfo_width(self):return self.width
    def winfo_height(self):return self.height
    def canvasx(self,x):return x
    def canvasy(self,y):return y
    def bind(self,event,callback):self.callbacks[event]=callback
    def wait_window(self,win):
        buttons['Збільшити +'].kw['command']()
        canvas=canvases[-1];canvas.callbacks['<ButtonPress-1>'](types.SimpleNamespace(x=38,y=38))
        canvas.callbacks['<B1-Motion>'](types.SimpleNamespace(x=55,y=55))
        canvas.callbacks['<ButtonRelease-1>'](types.SimpleNamespace(x=60,y=60))
        assert e.proposal is not None and np.array_equal(e.mask,before)
        # A hidden mask must be shown before confirming; no destructive prompt yet.
        buttons['Показати маску'].kw['variable'].set(False)
        buttons['Підтвердити прибирання'].kw['command']()
        assert buttons['Показати маску'].kw['variable'].get() is True and not questions
        assert e.proposal is not None and np.array_equal(e.mask,before)
        buttons['Підтвердити прибирання'].kw['command']() # refuse
        assert np.array_equal(e.mask,before) and e.proposal is not None
        buttons['Підтвердити прибирання'].kw['command']() # approve
        assert e.proposal is None and np.any(e.mask!=before)
        buttons['Скасувати дію'].kw['command']()
        assert np.array_equal(e.mask,before)
        buttons['Зберегти результат'].kw['command']()

def answer(*args,**kwargs):questions.append(args);return len(questions)>1
s=Sam();e=a.MaskEditor(s,base)
with patch.object(a.tk,'Toplevel',Widget,create=True),patch.object(a.tk,'Frame',Widget,create=True), \
     patch.object(a.tk,'Radiobutton',Widget,create=True),patch.object(a.tk,'Button',Widget,create=True), \
     patch.object(a.tk,'Checkbutton',Widget,create=True),patch.object(a.tk,'Label',Widget,create=True), \
     patch.object(a.tk,'Canvas',Widget,create=True),patch.object(a.tk,'Scrollbar',Widget,create=True),patch.object(a.tk,'Scale',Widget,create=True), \
     patch.object(a.tk,'StringVar',Variable,create=True),patch.object(a.tk,'BooleanVar',Variable,create=True),patch.object(a.tk,'IntVar',Variable,create=True), \
     patch.object(a.ImageTk,'PhotoImage',lambda *args,**kw:object()), \
     patch.object(a.messagebox,'askyesno',side_effect=answer,create=True),patch.object(a.messagebox,'showerror',create=True),patch.object(a.messagebox,'showinfo',create=True):
    editor=a.Editor(Widget(),rgb,e);assert editor.saved and len(questions)==2
print('OK: headless GUI proposal, decline, confirm, undo and save')
