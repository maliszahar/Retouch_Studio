"""Retouch Studio 1.9.9: RF-DETR-Seg M, union of qualifying person masks."""
import hashlib
import sys
from pathlib import Path
import numpy as np
import onnxruntime as ort
from PIL import Image

EXPECTED = '33f97a068ea7de3892e4cbc3825e15c5418be818506d7f39f44e1fb1f7ab6abb'

def verify(path):
    if not path.is_file(): raise FileNotFoundError('Missing model: '+str(path))
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''): h.update(b)
    if h.hexdigest()!=EXPECTED: raise ValueError('RF-DETR SHA-256 mismatch; file was not modified')


def union_predictions(dets, labels, masks, size):
    dets,labels,masks=np.asarray(dets)[0],np.asarray(labels)[0],np.asarray(masks)[0]
    if dets.ndim!=2 or dets.shape[1]!=4 or labels.ndim!=2 or labels.shape[1]<=1 or masks.ndim!=3 or not(len(dets)==len(labels)==len(masks)):
        raise ValueError(f'Unexpected RF outputs: {dets.shape}, {labels.shape}, {masks.shape}')
    w,h=size; union=np.zeros((h,w),bool);count=0
    for logit,mask in zip(labels[:,1],masks):
        if not np.isfinite(logit): continue
        score=float(1/(1+np.exp(-np.clip(logit,-80,80))))
        if score<.30: continue
        if not np.isfinite(mask).all(): raise ValueError('Nonfinite RF mask')
        union |= np.asarray(Image.fromarray(mask.astype(np.float32)).resize((w,h),Image.Resampling.BILINEAR))>0
        count+=1
    return union,count


def main():
    path, image_path, output=sys.argv[1:]; path=Path(path);verify(path)
    img=Image.open(image_path).convert('RGB');w,h=img.size
    arr=np.asarray(img.resize((432,432),Image.Resampling.BILINEAR),dtype=np.float32)/255
    x=((arr-np.array([.485,.456,.406],np.float32))/np.array([.229,.224,.225],np.float32)).transpose(2,0,1)[None].astype(np.float32)
    opts=ort.SessionOptions();opts.intra_op_num_threads=4
    s=ort.InferenceSession(str(path),sess_options=opts,providers=['CPUExecutionProvider'])
    mask,count=union_predictions(*s.run(['dets','labels','masks'],{s.get_inputs()[0].name:x}),(w,h))
    with open(output,'xb') as f:Image.fromarray(mask.astype(np.uint8)*255).save(f,format='PNG')
    print(f'person queries >=0.30: {count}; logits >0; simple union; no dedup',flush=True)

if __name__=='__main__':main()
