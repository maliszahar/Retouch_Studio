# -*- coding: utf-8 -*-
"""2.0.0: independent CPU baselines for an ALL-PEOPLE mask, no retraining or uploads."""
import datetime
import hashlib
import json
import shutil
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox
import numpy as np
from PIL import Image, ImageOps

VERSION='2.0.0'
MAX_SIDE=1600
MODEL_DIR=Path(r'D:\model AI fotoshop')
HERE=Path(__file__).absolute().parent
ROOT=HERE.parent
ARCHIVE=ROOT/'Retouch_OLD_TESTS'

# Separate environments used for earlier experiments, at their old or archived locations.
ENVIRONMENTS={
 'onnx': [('ПОРІВНЯННЯ_МОДЕЛЕЙ_1.8.0','.comparison_env'),('ВИПРАВЛЕННЯ_ТЕСТУ_1.8.1','.comparison_env')],
 'rf': [('Retouch_Studio_1.8.8','.rf_sam_env'),('ТЕСТ_RF_SAM2_1.8.8','.rf_sam_env')],
 'dfine': [('ТЕСТ_DFINE_1.8.3','.dfine_env')],
 'mask2': [('ТЕСТ_MASK2FORMER_1.8.4','.mask2_env'),('ТЕСТ_MASK2FORMER_1.8.5','.mask2_env')],
}
IMPORTS={'onnx':'import numpy,cv2,onnxruntime','rf':'import numpy,PIL,onnxruntime',
         'dfine':'import numpy,cv2,torch,dfine_seg','mask2':'import numpy,PIL,torch,transformers,scipy'}
MODELS=[
 ('BiRefNet','onnx','birefnet_portrait.onnx','onnx_200.py','BiRefNet'),
 ('RTMDet_S','onnx','rtmdet-ins_s_640x640.onnx','onnx_200.py','RTM'),
 ('RTMDet_M','onnx','rtmdet-ins_m_640x640.onnx','onnx_200.py','RTM'),
 ('RTMDet_X','onnx','rtmdet-ins_x_640x640.onnx','onnx_200.py','RTM'),
 ('RF_DETR_M','rf','rfdetr-seg-medium.onnx','rf_200.py',None),
 ('D_FINE_M','dfine','dfine_seg_m_coco.pt','dfine_200.py',None),
 ('Mask2Former_Large','mask2','Mask2Former_Large','mask2_200.py',None),
]


def subprocess_env():
    env=os.environ.copy()
    env.update(PYTHONIOENCODING='utf-8',PYTHONUNBUFFERED='1',PYTHONDONTWRITEBYTECODE='1',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1')
    return env


def discover_env(root, category, probe=subprocess.run):
    candidates=[]; reasons=[]
    for base in (Path(root), Path(root)/'Retouch_OLD_TESTS'):
        for dirname,env in ENVIRONMENTS[category]:
            p=base/dirname/env/'Scripts'/'python.exe'
            if p not in candidates: candidates.append(p)
    for p in candidates:
        if not p.is_file():continue
        try:
            r=probe([str(p),'-c',IMPORTS[category]],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                    timeout=90,env=subprocess_env())
            if r.returncode==0:return p,''
            reasons.append(f'{p.parent.parent.parent.name}: imports failed')
        except (OSError,subprocess.TimeoutExpired) as e: reasons.append(f'{p.parent.parent.parent.name}: {type(e).__name__}')
    return None,('; '.join(reasons) if reasons else 'environment not found in old or archived test folders')


def read_photo(photo):
    with Image.open(photo) as src:
        return ImageOps.exif_transpose(src).convert('RGB')


def preview_photo(photo):
    img=photo.copy()
    if max(img.size)>MAX_SIDE:
        scale=MAX_SIDE/max(img.size)
        img=img.resize((max(1,round(img.width*scale)),max(1,round(img.height*scale))),Image.Resampling.LANCZOS)
    return img


def prepare_image(photo):
    img=read_photo(photo)
    return preview_photo(img),img.size


def digest_model(path):
    """Hashes identify the bytes tested; they do not establish licence or provenance."""
    p=Path(path)
    if p.is_dir():p=p/'model.safetensors'
    if not p.is_file():return 'unavailable'
    h=hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def environment_versions(python):
    script = """import sys, platform, importlib.metadata as m
print('Python', sys.version.split()[0], platform.platform())
for n in ('numpy', 'opencv-python-headless', 'onnxruntime', 'Pillow', 'torch', 'transformers', 'dfine-seg'):
    try: print(n + '=' + m.version(n))
    except m.PackageNotFoundError: pass
"""
    try:
        p=subprocess.run([str(python),'-c',script],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=90,env=subprocess_env())
        return p.stdout.decode('utf8',errors='replace').strip()[:2000] if p.returncode==0 else 'version probe failed'
    except (OSError,subprocess.TimeoutExpired):return 'version probe unavailable'


def write_instances(dest,name,img,working_output):
    src=Path(str(working_output)+'.instances')
    if not src.is_dir():return None
    data=json.loads((src/'instances.json').read_text(encoding='utf8'))
    if not isinstance(data,list) or len(data)>20:raise ValueError('Invalid instance metadata')
    target=dest/(name+'_instances');target.mkdir()
    for entry in data:
        num=int(entry['id']);file=entry['file']
        if not 1<=num<=20 or file!=f'{num:03d}.png':raise ValueError('Invalid instance file')
        with Image.open(src/file) as m:mask=m.convert('L')
        if mask.size!=img.size:raise ValueError('Incorrect instance dimensions')
        a=np.asarray(mask)
        if not np.isin(a,[0,255]).all():raise ValueError('Non-binary instance')
        rgb=np.asarray(img).copy();ix=a>0
        rgb[ix]=(rgb[ix].astype(np.float32)*.65+np.array([0,255,0],np.float32)*.35).astype(np.uint8)
        with (target/(file[:-4]+'_mask.png')).open('xb') as f:mask.save(f,format='PNG')
        with (target/(file[:-4]+'_preview.png')).open('xb') as f:Image.fromarray(rgb).save(f,format='PNG')
    (target/'instances.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    return len(data)


def new_folder(parent):
    base='Retouch_All_People_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    for i in range(1000):
        p=Path(parent)/(base+('_'+str(i) if i else ''))
        try:p.mkdir();return p
        except FileExistsError:continue
    raise FileExistsError('Cannot create a new output folder')


def write_results(out,name,img,full,work_mask):
    with Image.open(work_mask) as m: mask=m.convert('L')
    if mask.size!=img.size: raise ValueError(f'Incorrect mask dimensions {mask.size} vs {img.size}')
    raw=np.asarray(mask)
    if not np.isin(raw,[0,255]).all():raise ValueError('Mask is not binary')
    binary=raw>0
    rgb=np.asarray(img).copy()
    rgb[binary]=(rgb[binary].astype(np.float32)*.65+np.array([0,255,0],np.float32)*.35).astype(np.uint8)
    with (out/(name+'_preview.png')).open('xb') as f:Image.fromarray(rgb).save(f,format='PNG')
    with (out/(name+'_mask.png')).open('xb') as f:mask.resize(full,Image.Resampling.NEAREST).save(f,format='PNG')
    return int(binary.sum())


def save_report(out,lines):
    # This file belongs only to the freshly created result directory.
    (out/'result.txt').write_text('\n'.join(lines)+'\n',encoding='utf-8')


def inventory(model_dir):
    """List model-file names (not their contents); never follow linked folders."""
    root=Path(model_dir); result=[]
    if not root.is_dir():return ['Model directory not found']
    for base,dirs,files in os.walk(root,followlinks=False):
        base=Path(base)
        depth=len(base.relative_to(root).parts)
        dirs[:]=[] if depth>=2 else [d for d in dirs if not (base/d).is_symlink()]
        for name in files:
            p=base/name
            if p.suffix.lower() in ('.onnx','.pt','.pth','.safetensors','.ckpt') and p.is_file() and not p.is_symlink():
                try:result.append(f'{p.relative_to(root)} ({p.stat().st_size} bytes)')
                except OSError:result.append(f'{p.relative_to(root)} (size unavailable)')
    return sorted(result) or ['No model files found in first three levels']


def run(photo,out,root=ROOT,model_dir=MODEL_DIR,regions=()):
    original=read_photo(photo);full=original.size
    # Reject invalid rectangles, don't accidentally save unintended image areas.
    if len(regions)>2:raise ValueError('At most two detail regions')
    for box in regions:
        if len(box)!=4 or not (0<=box[0]<box[2]<=full[0] and 0<=box[1]<box[3]<=full[1]):
            raise ValueError('Invalid detail coordinates')
    images=[('01_FULL',preview_photo(original),full,None)]
    for index,box in enumerate(regions,1):
        detail=original.crop(box)
        images.append((f'{index+1:02d}_DETAIL_{index}',detail,detail.size,box))
    lines=[f'Retouch Studio all-people comparison {VERSION}',
        'CPU only; existing isolated environments; no downloads; one model at a time.',
        f'Photo basename: {Path(photo).name}; EXIF-oriented size: {full[0]}x{full[1]}.',
        'Full frame uses long side <=1600, Lanczos. Detail crops are original pixels; each model still resizes internally.',
        'Full and crop runs are independent. Crop lacks context and is NOT whole-image high-resolution inference.',
        'Image masks in FULL are nearest-neighbour upscaled from working size. DETAIL masks match the crop dimensions.',
        'Instance models: person instances score >=0.30; union. BiRefNet foreground threshold .50; it can include objects.',
        'No morphology, fill-holes, ensemble or refinement. Individual thresholded instance masks saved for inspection (max 20).',
        'Detection count is not the number of real people and does not prove correct ownership. Predicted confidences are not accuracy.',
        'BiRefNet raw array saved at native output resolution; it is model output, not verified alpha. Other model raw outputs are not saved.',
        'No ground truth, no automatic rating. Record missed people, finger and hair loss, and extra background independently.',
        'Not run: MobileSAM/SAM2/SAM-pose2seg need prompts; BRIA contract unvalidated; SAM3.1 access not available; other unknown models unsupported.',
        'Previews/source crops contain private photos; saved locally and never uploaded by this test.',
        '', 'INPUT GEOMETRY / CONVENTIONS:',
        'BiRefNet 1024x1024 RGB ImageNet normalization, logits sigmoid if outside 0..1; binary >=0.5.',
        'RTMDet 640x640 BGR, aspect ratio preserved, top-left padding=114, model normalization; masks >0.5.',
        'RF-DETR 432x432 RGB ImageNet normalization, no NMS; person score sigmoid >=0.30, mask logits >0.',
        'D-FINE 640x640 via dfine-seg keep_ratio=False; Mask2Former via saved local processor; both CPU.',
        '', 'Local model-file inventory (names and sizes only, first three levels):', *inventory(model_dir), '']
    for name,img,target,box in images:lines.append(f'{name}: input size={img.width}x{img.height}; output target={target}; crop box in oriented original={box}')
    save_report(out,lines)
    envs={};hashes={}
    with tempfile.TemporaryDirectory(prefix='retouch200_') as td:
        td=Path(td)
        for area,img,target,box in images:
            area_out=out/area;area_out.mkdir()
            if box is not None:
                with (area_out/'original_detail.png').open('xb') as f:img.save(f,format='PNG')
            work=td/(area+'.png');img.save(work,format='PNG')
            lines.append('\n=== '+area+' ===');save_report(out,lines)
            for name,category,filename,worker,kind in MODELS:
                print(f'\n--- {area} / {name} ---',flush=True)
                model=Path(model_dir)/filename
                if not model.exists():
                    lines.append(f'{area}/{name}: SKIPPED — model not found ({filename})');save_report(out,lines);print(lines[-1],flush=True);continue
                if category not in envs:
                    print(f'Checking {category} environment...',flush=True)
                    envs[category]=discover_env(root,category)
                    if envs[category][0]:
                        lines.append(f'RUNTIME {category}: {environment_versions(envs[category][0])}')
                        save_report(out,lines)
                python,reason=envs[category]
                if not python:
                    lines.append(f'{area}/{name}: SKIPPED — {reason}');save_report(out,lines);print(lines[-1],flush=True);continue
                if name not in hashes:
                    try:
                        print(f'Calculating SHA-256 of {name}...',flush=True)
                        hashes[name]=digest_model(model)
                    except OSError as e:hashes[name]='unavailable: '+str(e)
                    lines.append(f'MODEL_SHA256 {name}: {hashes[name]} (identity only, not licence/provenance)')
                    save_report(out,lines)
                outmask=td/(area+'_'+name+'.png')
                command=[str(python),'-u',str(HERE/worker)]
                if kind:command.append(kind)
                command += [str(model),str(work),str(outmask)]
                t=time.perf_counter()
                try:
                    p=subprocess.run(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=900,env=subprocess_env())
                    log=p.stdout.decode('utf-8',errors='replace').strip()
                    if p.returncode!=0:raise RuntimeError(f'worker returned {p.returncode}\n{log[-5000:]}')
                    if not outmask.is_file():raise RuntimeError('worker did not produce mask')
                    count=write_results(area_out,name,img,target,outmask)
                    n=write_instances(area_out,name,img,outmask)
                    raw=Path(str(outmask)+'.raw.npy')
                    if raw.is_file():shutil.copyfile(raw,area_out/(name+'_raw_native.npy'))
                    inst=('foreground, no instance output' if n is None else f'{n} individual masks saved (limit 20)')
                    lines.append(f'{area}/{name}: OK; {time.perf_counter()-t:.1f} sec incl load/inference/save; working pixels={count}; {inst}; {log[-2000:]}')
                except Exception as e:
                    lines.append(f'{area}/{name}: FAILED; {type(e).__name__}: {e}')
                save_report(out,lines);print(lines[-1],flush=True)
    return lines


def main():
    root=tk.Tk();root.withdraw()
    try:
        messagebox.showinfo('Загальна маска 2.0.0','Виберіть копію фото та папку результатів. Далі можна вибрати до двох ділянок — наприклад, руку і волосся.\n\nМоделі працюватимуть по черзі на CPU; стан у чорному вікні.',parent=root)
        photo=filedialog.askopenfilename(parent=root,title='Виберіть копію фото',filetypes=[('Фото','*.jpg *.jpeg *.png *.tif *.tiff *.webp'),('Усі файли','*.*')])
        if not photo:return 0
        dest=filedialog.askdirectory(parent=root,title='Де створити НОВУ папку з результатами?')
        if not dest:return 0
        # Details are selected BEFORE model predictions, avoiding visual bias.
        from regions_200 import select_regions
        img=read_photo(photo)
        regions=select_regions(root,img)
        del img
        if regions is None:return 0
        out=new_folder(dest)
        print('New result folder:',out,flush=True)
        root.destroy();root=None
        lines=run(photo,out,regions=regions)
        ok=sum(': OK;' in line for line in lines); skipped=sum(': SKIPPED' in line for line in lines); failed=sum(': FAILED' in line for line in lines)
        print(f'Finished. OK={ok}, skipped={skipped}, failed={failed}. Results: {out}',flush=True)
        done=tk.Tk();done.withdraw()
        messagebox.showinfo('Порівняння завершено',f'Готово: {ok}, пропущено: {skipped}, помилок: {failed}.\n\nРезультати: {out}\n\nЧитайте result.txt. Надсилайте зображення лише за згодою.',parent=done)
        done.destroy()
        return 0
    except Exception as exc:
        import traceback;traceback.print_exc()
        if root is not None:messagebox.showerror('Помилка 2.0.0',str(exc),parent=root)
        return 1
    finally:
        if root is not None:root.destroy()

if __name__=='__main__':sys.exit(main())
