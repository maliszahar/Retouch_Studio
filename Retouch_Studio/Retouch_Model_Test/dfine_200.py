"""Retouch Studio 2.0.0: union of all D-FINE person instances, CPU."""
import hashlib, sys, json
from pathlib import Path
import cv2
import numpy as np

EXPECTED='babb166b9cdcfaba475485bd0152aeeae8dc351561b9ec6f7b37542368800dde'

def union(result, names, shape, on_instance=None):
    if names is None: raise ValueError('No class names; person cannot be identified')
    def arr(v): return v.detach().cpu().numpy() if hasattr(v,'detach') else np.asarray(v)
    labels,scores=arr(result['labels']),arr(result['scores'])
    masks=arr(result['masks'])
    if masks.ndim!=3 or masks.shape[1:]!=shape or len(labels)!=len(scores) or len(labels)!=len(masks):
        raise ValueError(f'Unexpected D-FINE results: {labels.shape}, {scores.shape}, {masks.shape}')
    out=np.zeros(shape,bool);n=0
    for label,score,mask in zip(labels,scores,masks):
        name=names.get(int(label)) if isinstance(names,dict) else names[int(label)]
        if str(name).strip().lower()=='person' and np.isfinite(score) and score>=.3:
            instance=mask>0;out |= instance;n+=1
            if on_instance is not None:on_instance(n,float(score),instance)
    return out,n


def main():
    from dfine_seg import load_model
    from dfine_seg.api.coco_names import COCO_NAMES
    path,image_path,output=sys.argv[1:];path=Path(path)
    if not path.is_file(): raise FileNotFoundError('Missing model: '+str(path))
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    if h.hexdigest()!=EXPECTED:raise ValueError('D-FINE SHA-256 mismatch; file was not modified')
    image=cv2.imdecode(np.fromfile(image_path,dtype=np.uint8),cv2.IMREAD_COLOR)
    if image is None:raise ValueError('Cannot read photo')
    model=load_model(str(path),task='segment',device='cpu',conf_thresh=.3,input_height=640,input_width=640,keep_ratio=False,names=dict(COCO_NAMES))
    if model.task!='segment':raise ValueError('Expected segmentation model')
    instance_dir=Path(output+'.instances');instance_dir.mkdir();instances=[]
    def save_instance(n,score,instance):
        if n > 20: return  # union still includes all; only first 20 saved
        ok,data=cv2.imencode('.png',instance.astype(np.uint8)*255)
        if not ok:raise ValueError('Instance PNG encode failed')
        with (instance_dir/f'{n:03d}.png').open('xb') as f:f.write(data.tobytes())
        instances.append({'id':n,'score':score,'file':f'{n:03d}.png'})
    mask,n=union(model(image)[0],model.names,image.shape[:2],save_instance)
    (instance_dir/'instances.json').write_text(json.dumps(instances,indent=2),encoding='utf-8')
    ok,data=cv2.imencode('.png',mask.astype(np.uint8)*255)
    if not ok:raise ValueError('PNG encode failed')
    with open(output,'xb') as f:f.write(data.tobytes())
    print(f'person instances >=0.30: {n}; simple union',flush=True)

if __name__=='__main__':main()
