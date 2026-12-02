"""Retouch Studio 2.0.0: Mask2Former COCO instance person union, CPU/offline."""
import hashlib, os, sys, json
from pathlib import Path
os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
import numpy as np
from PIL import Image

FILES={
 'config.json':('git',79768,'b55980ba129b289c2f8fd4d8527a3323c947b2ca'),
 'preprocessor_config.json':('git',537,'3cbaa0c8455d138fccc8a92673ffef9d3b7862da'),
 'model.safetensors':('sha256',866184616,'b49f0f6fae52be4499cfcb1ac60d97a88a742244a8f1ff219518aee9fc9b46db'),
}

def verify(folder):
 for name,(kind,size,expected) in FILES.items():
    p=folder/name
    if not p.is_file() or p.stat().st_size!=size:raise ValueError('Model missing or wrong size: '+str(p))
    h=hashlib.sha1() if kind=='git' else hashlib.sha256()
    if kind=='git':h.update(f'blob {size}\0'.encode())
    with p.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    if h.hexdigest()!=expected:raise ValueError('Model checksum mismatch: '+str(p))


def union(result,names,shape,on_instance=None):
    infos=result.get('segments_info',[]);maps=result.get('segmentation')
    if not infos:return np.zeros(shape,bool),0
    maps=maps.detach().cpu().numpy() if hasattr(maps,'detach') else np.asarray(maps)
    if maps.ndim!=3 or maps.shape[0]!=len(infos) or maps.shape[1:]!=shape:
        raise ValueError(f'Unexpected Mask2Former shape {maps.shape} ({len(infos)} segments)')
    out=np.zeros(shape,bool);count=0
    for info,m in zip(infos,maps):
        label=info['label_id'];name=names.get(label,names.get(str(label),''))
        if str(name).strip().lower()=='person':
            instance=m>0;out |= instance;count+=1
            if on_instance is not None:on_instance(count,float(info['score']),instance)
    return out,count


def main():
    import torch
    from transformers import AutoImageProcessor,Mask2FormerForUniversalSegmentation
    path,image_path,output=sys.argv[1:];path=Path(path);verify(path)
    with Image.open(image_path) as im:img=im.convert('RGB')
    processor=AutoImageProcessor.from_pretrained(str(path),local_files_only=True,use_fast=False)
    model=Mask2FormerForUniversalSegmentation.from_pretrained(str(path),local_files_only=True,use_safetensors=True).to('cpu').eval()
    batch=processor(images=img,return_tensors='pt')
    with torch.inference_mode():outputs=model(**batch)
    result=processor.post_process_instance_segmentation(outputs,threshold=.3,target_sizes=[(img.height,img.width)],return_binary_maps=True)[0]
    instance_dir=Path(output+'.instances');instance_dir.mkdir();instances=[]
    def save_instance(n,score,instance):
        if n > 20: return  # union still includes all; only first 20 saved
        with (instance_dir/f'{n:03d}.png').open('xb') as f:Image.fromarray(instance.astype(np.uint8)*255).save(f,format='PNG')
        instances.append({'id':n,'score':score,'file':f'{n:03d}.png'})
    mask,n=union(result,model.config.id2label,(img.height,img.width),save_instance)
    (instance_dir/'instances.json').write_text(json.dumps(instances,indent=2),encoding='utf-8')
    with open(output,'xb') as f:Image.fromarray(mask.astype(np.uint8)*255).save(f,format='PNG')
    print(f'person instances >=0.30: {n}; simple union',flush=True)

if __name__=='__main__':main()
