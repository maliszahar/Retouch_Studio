# -*- coding: utf-8 -*-
"""1.9.9: independent CPU baselines for an ALL-PEOPLE mask, no retraining or uploads."""
import datetime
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

VERSION='1.9.9'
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
 ('BiRefNet','onnx','birefnet_portrait.onnx','onnx_199.py','BiRefNet'),
 ('RTMDet_S','onnx','rtmdet-ins_s_640x640.onnx','onnx_199.py','RTM'),
 ('RTMDet_M','onnx','rtmdet-ins_m_640x640.onnx','onnx_199.py','RTM'),
 ('RTMDet_X','onnx','rtmdet-ins_x_640x640.onnx','onnx_199.py','RTM'),
 ('RF_DETR_M','rf','rfdetr-seg-medium.onnx','rf_199.py',None),
 ('D_FINE_M','dfine','dfine_seg_m_coco.pt','dfine_199.py',None),
 ('Mask2Former_Large','mask2','Mask2Former_Large','mask2_199.py',None),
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


def prepare_image(photo):
    with Image.open(photo) as src:
        img=ImageOps.exif_transpose(src).convert('RGB')
    full=img.size
    if max(full)>MAX_SIDE:
        scale=MAX_SIDE/max(full)
        img=img.resize((max(1,round(full[0]*scale)),max(1,round(full[1]*scale))),Image.Resampling.LANCZOS)
    return img,full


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


def run(photo,out,root=ROOT,model_dir=MODEL_DIR):
    img,full=prepare_image(photo)
    lines=[f'Retouch Studio all-people test {VERSION}',
        'CPU only; separate existing environments; no downloads; one model at a time.',
        f'Photo basename: {Path(photo).name}; EXIF-oriented size: {full[0]}x{full[1]}; working size: {img.width}x{img.height}.',
        'Previews show the working image and green predicted union; full-size masks are nearest-neighbour upscaled from working size.',
        'RTM / RF / D-FINE / Mask2Former: union of detected person instance masks; threshold 0.30. BiRefNet: foreground, not person-specific.',
        'Missing/failed models are NOT included and are not ranked. Model confidence is not accuracy. Review people, fingers, hair, foreground objects and background manually.',
        'Not run: MobileSAM, SAM2 and SAM-pose2seg require prompts; BRIA RMBG preprocessing/output is not validated here; other unknown models have no adapter.',
        'No original photo or existing mask/model is modified. Results and previews may contain identifiable photos; share only by choice.',
        '', 'Local model-file inventory (names and sizes only, first three levels):', *inventory(model_dir), '']
    save_report(out,lines)
    available={};
    with tempfile.TemporaryDirectory(prefix='retouch199_') as td:
        work=Path(td)/'working.png'
        img.save(work,format='PNG')
        for name,category,filename,worker,kind in MODELS:
            print(f'\n--- {name} ---',flush=True)
            model=Path(model_dir)/filename
            if not model.exists():
                lines.append(f'{name}: SKIPPED — model not found ({filename})');save_report(out,lines);print(lines[-1],flush=True);continue
            if category not in available:
                print(f'Checking {category} environment...',flush=True)
                available[category]=discover_env(root,category)
            python,reason=available[category]
            if not python:
                lines.append(f'{name}: SKIPPED — {reason}');save_report(out,lines);print(lines[-1],flush=True);continue
            outmask=Path(td)/(name+'.png')
            command=[str(python),'-u',str(HERE/worker)]
            if kind: command.append(kind)
            command += [str(model),str(work),str(outmask)]
            t=time.perf_counter()
            try:
                p=subprocess.run(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=900,env=subprocess_env())
                log=p.stdout.decode('utf-8',errors='replace').strip()
                if p.returncode!=0:raise RuntimeError(f'worker returned {p.returncode}\n{log[-5000:]}')
                if not outmask.is_file():raise RuntimeError('worker did not produce mask')
                area=write_results(out,name,img,full,outmask)
                lines.append(f'{name}: OK; {time.perf_counter()-t:.1f} sec including load/inference/save; working masked pixels={area}; {log[-2000:]}')
            except Exception as e:
                lines.append(f'{name}: FAILED; {type(e).__name__}: {e}')
            save_report(out,lines)
            print(lines[-1],flush=True)
    return lines


def main():
    root=tk.Tk();root.withdraw()
    try:
        messagebox.showinfo('Загальна маска 1.9.9','Виберіть копію фото, потім папку для результатів.\n\nМоделі працюватимуть по черзі на CPU, без інтернету та встановлення. Статус — у чорному вікні.',parent=root)
        photo=filedialog.askopenfilename(parent=root,title='Виберіть копію фото',filetypes=[('Фото','*.jpg *.jpeg *.png *.tif *.tiff *.webp'),('Усі файли','*.*')])
        if not photo:return 0
        dest=filedialog.askdirectory(parent=root,title='Де створити НОВУ папку з результатами?')
        if not dest:return 0
        out=new_folder(dest)
        print('New result folder:',out,flush=True)
        root.destroy();root=None
        lines=run(photo,out)
        ok=sum(': OK;' in line for line in lines); skipped=sum(': SKIPPED' in line for line in lines); failed=sum(': FAILED' in line for line in lines)
        print(f'Finished. OK={ok}, skipped={skipped}, failed={failed}. Results: {out}',flush=True)
        done=tk.Tk();done.withdraw()
        messagebox.showinfo('Порівняння завершено',f'Готово: {ok}, пропущено: {skipped}, помилок: {failed}.\n\nРезультати: {out}\n\nЧитайте result.txt. Надсилайте зображення лише якщо погоджуєтесь.',parent=done)
        done.destroy()
        return 0
    except Exception as exc:
        import traceback;traceback.print_exc()
        if root is not None:messagebox.showerror('Помилка 1.9.9',str(exc),parent=root)
        return 1
    finally:
        if root is not None:root.destroy()

if __name__=='__main__':sys.exit(main())
