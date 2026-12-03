"""Synthetic tests for 2.0.0: no real models, Windows or real GUI."""
import os,sys,tempfile,hashlib,types
from pathlib import Path
import numpy as np
from PIL import Image
import onnx
from onnx import helper,TensorProto,numpy_helper
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'Retouch_Studio/Retouch_Model_Test'))
try:import tkinter
except ImportError:
 tk=types.ModuleType('tkinter');tk.filedialog=types.SimpleNamespace();tk.messagebox=types.SimpleNamespace();sys.modules['tkinter']=tk
import compare_200 as app
import onnx_200 as w
import rf_200 as rf
import dfine_200 as df
import mask2_200 as m2

class FakeSession:
 def __init__(self,outputs):self.outputs=outputs
 def get_inputs(self):return [types.SimpleNamespace(name='input')]
 def run(self,*a,**kw):return self.outputs

img=np.zeros((40,60,3),np.uint8)
masks=np.zeros((1,4,640,640),np.float32)
masks[0,0,20:180,20:180]=1;masks[0,1,200:400,200:400]=1;masks[0,2,:,:]=1;masks[0,3,:,:]=1
boxes=np.array([[[0,0,1,1,.9],[0,0,1,1,.7],[0,0,1,1,.1],[0,0,1,1,.99]]],np.float32)
labels=np.array([[0,0,0,2]],np.int64)
out,note=w.rtm(FakeSession([boxes,labels,masks]),img)
assert out.shape==(40,60) and out[5,5] and out[25,25] and not out[39,59] and 'instances >=0.30: 2' in note
b,note=w.biref(FakeSession([np.full((1,1,1024,1024),10,np.float32)]),img)
assert b.all() and 'foreground' in note
print('OK RTM unions all qualifying people, excludes other classes and low scores; BiRef foreground')

box=np.zeros((1,3,4),np.float32);logits=np.zeros((1,3,2),np.float32);logits[0,:,1]=[2,-10,3]
maps=np.full((1,3,10,10),-1.,np.float32);maps[0,0,1:4,1:4]=1;maps[0,2,6:9,6:9]=1
union,count=rf.union_predictions(box,logits,maps,(10,10));assert count==2 and union[2,2] and union[7,7] and not union[5,5]
print('OK RF-DETR union, logits, threshold and output geometry')

labels=np.array([0,0,1]);scores=np.array([.99,.6,.99]);masks=np.zeros((3,8,8));masks[0,1:3,1:3]=1;masks[1,5:7,5:7]=1;masks[2,:,:]=1
result={'labels':labels,'scores':scores,'masks':masks}
a,n=df.union(result,{0:'person',1:'dog'},(8,8));assert n==2 and a.sum()==8 and not a[0,0]
infos=[{'label_id':0,'score':.9},{'label_id':0,'score':.8},{'label_id':1,'score':.9}]
a,n=m2.union({'segments_info':infos,'segmentation':masks},{0:'person',1:'dog'},(8,8));assert n==2 and a.sum()==8
empty,n=m2.union({'segments_info':[]},{},(8,8));assert not empty.any() and n==0
print('OK D-FINE and Mask2Former union only person masks; empty detection explicitly stays empty')

# Real CPU ONNX Runtime, synthetic graph with constant output; it is NOT a real model.
def graph(path,kind):
 input=helper.make_tensor_value_info('input',TensorProto.FLOAT,[1,3,640,640] if kind=='rtm' else [1,3,1024,1024])
 if kind=='rtm': values={'dets':boxes,'labels':labels.astype(np.int64)[None,:] if False else np.array([[0,0,0,2]],np.int64),'masks':np.zeros((1,4,640,640),np.float32)};values['masks'][0,0,30:240,30:240]=1;values['masks'][0,1,260:400,260:400]=1
 else: values={'foreground':np.full((1,1,1024,1024),4,np.float32)}
 nodes=[];outputs=[]
 for name,array in values.items():
  t=numpy_helper.from_array(array);nodes.append(helper.make_node('Constant',[],[name],value=t))
  outputs.append(helper.make_tensor_value_info(name,TensorProto.INT64 if array.dtype==np.int64 else TensorProto.FLOAT,list(array.shape)))
 model=helper.make_model(helper.make_graph(nodes,'test',[input],outputs),opset_imports=[helper.make_opsetid('',13)]);model.ir_version=8
 onnx.save(model,str(path))

with tempfile.TemporaryDirectory() as td:
 p=Path(td);models=p/'models';models.mkdir();where=p/'results';where.mkdir();source=p/'family.jpg'
 Image.new('RGB',(120,80),(40,50,60)).save(source)
 digest=lambda x:hashlib.sha256(x.read_bytes()).hexdigest()
 orig=digest(source)
 graph(models/'rtmdet-ins_s_640x640.onnx','rtm');graph(models/'birefnet_portrait.onnx','biref')
 hashes={p.name:digest(p) for p in models.iterdir()}
 # Discover an actual isolated interpreter using the expected archived layout.
 env=p/'Retouch_OLD_TESTS'/'ПОРІВНЯННЯ_МОДЕЛЕЙ_1.8.0'/'.comparison_env'/'Scripts';env.mkdir(parents=True)
 (env/'python.exe').write_text('#!/bin/sh\nexec '+sys.executable+' "$@"\n');(env/'python.exe').chmod(0o755)
 py,reason=app.discover_env(p,'onnx');assert py and not reason
 out=app.new_folder(where);lines=app.run(source,out,root=p,model_dir=models,regions=[(10,10,70,60)])
 assert any('RTMDet_S: OK;' in x for x in lines) and any('BiRefNet: OK;' in x for x in lines)
 assert sum(': SKIPPED' in x for x in lines)==10
 for n in ('RTMDet_S','BiRefNet'):
  with Image.open(out/'01_FULL'/(n+'_mask.png')) as im:assert im.size==(120,80) and set(np.unique(np.asarray(im)))<=set((0,255))
  assert (out/'01_FULL'/(n+'_preview.png')).is_file()
 assert digest(source)==orig and {p.name:digest(p) for p in models.iterdir()}==hashes
 assert (out/'02_DETAIL_1'/'original_detail.png').is_file()
 with Image.open(out/'02_DETAIL_1'/'RTMDet_S_mask.png') as im:assert im.size==(60,50)
 assert len(list((out/'01_FULL'/'RTMDet_S_instances').glob('*_mask.png')))==2
 union=np.asarray(Image.open(out/'01_FULL'/'RTMDet_S_mask.png'))>0
 separated=[np.asarray(Image.open(q))>0 for q in sorted((out/'01_FULL'/'RTMDet_S_instances').glob('*_mask.png'))]
 assert np.array_equal(union,np.logical_or.reduce(separated))
 logits=np.load(out/'01_FULL'/'BiRefNet_raw_native.npy',allow_pickle=False)
 assert logits.shape==(1024,1024) and np.all(logits==4)
 assert app.new_folder(where)!=out
 assert 'BiRefNet foreground threshold' in (out/'result.txt').read_text(encoding='utf8')
 print('OK end-to-end CPU ONNX synthetic models, actual subprocess, archive environment, unique outputs, missing models and no-overwrite safety')

with tempfile.TemporaryDirectory() as td:
 p=Path(td);(p/'elsewhere').mkdir();(p/'elsewhere'/'secret.onnx').write_text('model')
 models=p/'models';models.mkdir();(models/'my_model.onnx').write_text('model');(models/'linked').symlink_to(p/'elsewhere',target_is_directory=True)
 assert app.inventory(models)==['my_model.onnx (5 bytes)']
 assert app.discover_env(p,'dfine')[0] is None
 print('OK inventory does not follow linked dirs, absent environment safely skipped')

with tempfile.TemporaryDirectory() as td:
 p=Path(td);src=p/'rotated.jpg'
 image=Image.new('RGB',(120,80));exif=image.getexif();exif[274]=6;image.save(src,exif=exif)
 im,shape=app.prepare_image(src);assert im.size==shape==(80,120)
 large=p/'large.png';Image.new('RGB',(2000,1000)).save(large)
 im,shape=app.prepare_image(large);assert shape==(2000,1000) and im.size==(1600,800)
 mask=p/'wrong.png';Image.new('L',im.size,128).save(mask);out=p/'out';out.mkdir()
 try:app.write_results(out,'invalid',im,shape,mask);assert False
 except ValueError:pass
 assert not list(out.iterdir())
 print('OK EXIF orientation, bounded work size, non-binary masks rejected without outputs')

with tempfile.TemporaryDirectory() as td:
 p=Path(td);model=p/'fake.onnx';model.write_text('not actual model')
 try:rf.verify(model);assert False
 except ValueError:pass
 assert model.read_text()=='not actual model'
 print('OK pinned RF weights reject wrong hash without touching the file')

# Region geometry: exact original-pixel boxes, safely clamped and bounded.
from regions_200 import crop_box,image_point
assert crop_box((0,0),(3840,5760))==(0,0,800,800)
assert crop_box((3839,5759),(3840,5760))==(3040,4960,3840,5760)
assert crop_box((50,60),(120,80))==(0,0,120,80)
assert image_point(50,100,(400,600),(4000,6000))==(500,1000)
assert image_point(-3,900,(400,600),(4000,6000))==(0,5999)
print('OK original-resolution crop coordinates, clamping and conversion')

# Mock the Tk dialog: select two spots, undo second, select another, finish.
import regions_200 as r
from unittest.mock import patch
class W:
 buttons={}; canvas=None
 def __init__(self,*a,**kw):
  self.kw=kw;self.handlers={}
  if kw.get('text') and 'command' in kw:W.buttons[kw['text']]=kw['command']
 def __getattr__(self,n):return lambda *a,**kw:None
 def bind(self,name,fn):self.handlers[name]=fn
 def create_rectangle(self,*a,**kw):return object()
class CV(W):
 def __init__(self,*a,**kw):super().__init__(*a,**kw);W.canvas=self
class V:
 def __init__(self,**kw):self.v=kw.get('value')
 def set(self,v):self.v=v
class Root:
 def winfo_screenwidth(self):return 1000
 def winfo_screenheight(self):return 1000
 def wait_window(self,win):
  fn=W.canvas.handlers['<Button-1>'];fn(types.SimpleNamespace(x=50,y=100));fn(types.SimpleNamespace(x=60,y=110))
  W.buttons['Прибрати останню']();fn(types.SimpleNamespace(x=70,y=650));W.buttons['Далі (або пропустити)']()
fake=types.SimpleNamespace(Toplevel=W,Label=W,Canvas=CV,Frame=W,Button=W,StringVar=V)
with patch.object(r,'tk',fake),patch.object(r.ImageTk,'PhotoImage',return_value=object()):
 boxes=r.select_regions(Root(),Image.new('RGB',(800,1200)))
assert len(boxes)==2 and all(b[2]-b[0]==800 and b[3]-b[1]==800 for b in boxes) and boxes[0]!=boxes[1]
print('OK mock Tk detail-selection, undo, confirmation, two crops')

# Environment information collection is from the selected environment, not agent host assumptions.
info=app.environment_versions(sys.executable);assert 'Python' in info and 'numpy=' in info
print('OK runtime version information is captured')
