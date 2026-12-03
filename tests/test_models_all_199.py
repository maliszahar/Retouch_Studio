"""Synthetic tests for 1.9.9: no real models, Windows or real GUI."""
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
import compare_all as app
import onnx_199 as w
import rf_199 as rf
import dfine_199 as df
import mask2_199 as m2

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
 out=app.new_folder(where);lines=app.run(source,out,root=p,model_dir=models)
 assert any('RTMDet_S: OK;' in x for x in lines) and any('BiRefNet: OK;' in x for x in lines)
 assert sum(': SKIPPED' in x for x in lines)==5
 for n in ('RTMDet_S','BiRefNet'):
  with Image.open(out/(n+'_mask.png')) as im:assert im.size==(120,80) and set(np.unique(np.asarray(im)))<=set((0,255))
  assert (out/(n+'_preview.png')).is_file()
 assert digest(source)==orig and {p.name:digest(p) for p in models.iterdir()}==hashes
 assert app.new_folder(where)!=out
 assert 'foreground, not person-specific' in (out/'result.txt').read_text(encoding='utf8')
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
