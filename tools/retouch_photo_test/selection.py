"""Local visual ROI approval. No model, recognition, uploads or mask editing."""
import hashlib
import io
import json
import os
from pathlib import Path

import probe


def digest(path):
    result=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):result.update(block)
    return result.hexdigest()


def load_photo(path):
    from PIL import Image,ImageCms,ImageOps
    with Image.open(path) as raw:
        if not 1<=raw.width*raw.height<=40_000_000:
            raise probe.ProbeError('photo_size','Потрібне фото до 40 Мп.')
        if raw.mode!='RGB':
            raise probe.ProbeError('photo_mode','Цей тест приймає RGB8 JPG/PNG, не CMYK чи HDR.')
        icc=raw.info.get('icc_profile')
        if icc and 'srgb' not in ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(icc))).lower():
            raise probe.ProbeError('photo_profile','Для цієї проби потрібен sRGB оригінал. Профіль автоматично не конвертується.')
        return ImageOps.exif_transpose(raw).copy()


def checked_roi(size,roi):
    if not isinstance(roi,(list,tuple)) or len(roi)!=4 or any(type(v) is not int for v in roi):
        raise probe.ProbeError('roi','Некоректна рамка обличчя.')
    x0,y0,x1,y1=roi
    if not (0<=x0<x1<=size[0] and 0<=y0<y1<=size[1]) or min(x1-x0,y1-y0)<128:
        raise probe.ProbeError('roi','Обведіть голову мами без дитини. Мінімум 128×128 вихідних пікселів.')
    return tuple(roi)


def suggested_roi(size):
    # Only an initial suggestion from the earlier frame, NEVER automatic consent.
    box=tuple(round(v*size[i%2]/(3840 if i%2==0 else 5760)) for i,v in enumerate((1360,1140,1980,1880)))
    try:return checked_roi(size,box)
    except probe.ProbeError:return (0,0,size[0],size[1])



def successful_roi_record(report, sha, size):
    """A previous successful run is a framing suggestion, NEVER consent.

    Exact source hash/size, passed parser and confirmed child exits are required.
    This reads data only; thresholds and all new-run guards still apply.
    """
    if not isinstance(report,dict) or report.get('tool')!='Retouch Photo Test':return None
    if report.get('status')!='success' or report.get('selection_confirmed') is not True:return None
    if report.get('all_child_exits_confirmed') is not True:return None
    stages=report.get('stages')
    if not isinstance(stages,list) or not 2<=len(stages)<=16:return None
    if any(not isinstance(v,dict) or v.get('status')!='success' or v.get('child_exit_confirmed') is not True for v in stages):return None
    pre=[v for v in stages if v.get('stage')=='preflight']
    parsed=[v for v in stages if v.get('stage')=='parse']
    if len(pre)!=1 or len(parsed)!=1:return None
    pre=pre[0];parsed=parsed[0]
    if pre.get('approved_sha256')!=sha or pre.get('photo_size')!=list(size):return None
    if pre.get('selection_confirmed') is not True:return None
    roi=pre.get('approved_roi')
    if report.get('roi')!=roi or parsed.get('roi')!=roi:return None
    guard=parsed.get('parser_guard')
    if not isinstance(guard,dict) or guard.get('status')!='candidate_only':return None
    if guard.get('skin_seed_confidence')!=.95 or guard.get('skin_min_seed_pixels')!=512:return None
    count=guard.get('confident_face_skin_pixels')
    if type(count) is not int or count<512:return None
    try:roi=checked_roi(size,roi)
    except probe.ProbeError:return None
    if (roi[2]-roi[0])*(roi[3]-roi[1])>4_000_000:return None
    return roi


def _local_directories(folder, prefix='', limit=128):
    """Bounded, read-only discovery; never follow directory symlinks."""
    try:
        if folder.is_symlink():return []
        with os.scandir(folder) as entries:
            found=[]
            for i,entry in enumerate(entries):
                if i>=4096:break
                if entry.name.startswith(prefix) and entry.is_dir(follow_symlinks=False):
                    found.append((entry.stat(follow_symlinks=False).st_mtime_ns,entry.name))
        return [folder/name for _,name in sorted(found,reverse=True)[:limit]]
    except OSError:return []


def find_successful_roi(tool_root, sha, size):
    """Inspect only this test's and neighboring versioned tests' results.

    Bounded depth/size/count, no recursive drive scan, no writes, no source path
    in the new report. Handles an extra ZIP extraction directory level.
    """
    root=Path(tool_root)
    if root.is_symlink():return None
    roots=[root]
    parents=[root.parent]
    if root.parent.name.startswith('Retouch_Photo_Test_'):parents.append(root.parent.parent)
    for parent in parents:
        for sibling in _local_directories(parent,'Retouch_Photo_Test_',32):
            roots.append(sibling)
            roots.extend(_local_directories(sibling,'Retouch_Photo_Test_',4))
    candidates=[];seen=set()
    for folder in roots[:96]:
        if folder in seen:continue
        seen.add(folder)
        for run in _local_directories(folder/'results',limit=128):
            file=run/'RESULT.txt'
            try:
                if file.is_symlink() or not file.is_file() or file.stat().st_size>262144:continue
                candidates.append((file.stat().st_mtime_ns,str(file),file))
            except OSError:continue
    for _,__,file in sorted(candidates,reverse=True)[:512]:
        try:
            with file.open('rb') as stream:data=stream.read(262145)
            if len(data)>262144:continue
            report=json.loads(data.decode('utf-8-sig'))
            roi=successful_roi_record(report,sha,size)
            if roi is not None:return roi
        except (OSError,ValueError,TypeError,RecursionError):continue
    return None

def confirm_roi(image,initial,reused=False):
    import tkinter as tk
    from PIL import Image,ImageTk
    root=tk.Tk();root.title('Підтвердь обличчя мами - ретуш ще НЕ запущено')
    max_height=max(200,min(620,root.winfo_screenheight()-220))
    max_width=max(180,min(460,(root.winfo_screenwidth()-100)//2))
    thumb=image.copy();thumb.thumbnail((max_width,max_height),Image.Resampling.LANCZOS)
    sx=image.width/thumb.width;sy=image.height/thumb.height
    state={'roi':initial,'approved':None,'start':None}
    notice=('Знайдено успішну рамку ЦЬОГО фото. Якщо праворуч потрібна людина, підтвердь БЕЗ перемальовування.\n'
            if reused else 'Праворуч має бути тільки голова потрібної людини, БЕЗ сусідів.\n')
    tk.Label(root,text=notice+'Для іншої людини обведи її голову мишею на фото зліва.',wraplength=max_width*2).pack(padx=12,pady=8)
    row=tk.Frame(root);row.pack()
    canvas=tk.Canvas(row,width=thumb.width,height=thumb.height,highlightthickness=0)
    canvas.pack(side='left',padx=6)
    original=ImageTk.PhotoImage(thumb);canvas.create_image(0,0,image=original,anchor='nw')
    preview=tk.Label(row);preview.pack(side='left',padx=8)
    status=tk.Label(root,text='',fg='red');status.pack(pady=3)
    def show():
        canvas.delete('roi')
        x0,y0,x1,y1=state['roi']
        canvas.create_rectangle(x0/sx,y0/sy,x1/sx,y1/sy,outline='#00a865',width=3,tags='roi')
        if x1>x0 and y1>y0:
            crop=image.crop(state['roi']);crop.thumbnail((max_width,max_height),Image.Resampling.LANCZOS)
            preview.image=ImageTk.PhotoImage(crop);preview.configure(image=preview.image)
    def point(event):
        return (min(image.width,max(0,round(event.x*sx))),min(image.height,max(0,round(event.y*sy))))
    def down(event):state['start']=point(event)
    def drag(event):
        if state['start'] is None:return
        x0,y0=state['start'];x1,y1=point(event)
        state['roi']=(min(x0,x1),min(y0,y1),max(x0,x1),max(y0,y1));show()
    canvas.bind('<ButtonPress-1>',down);canvas.bind('<B1-Motion>',drag);canvas.bind('<ButtonRelease-1>',drag)
    def approve():
        try:state['approved']=checked_roi(image.size,state['roi'])
        except probe.ProbeError as e:status.configure(text=str(e));return
        root.destroy()
    buttons=tk.Frame(root);buttons.pack(pady=10)
    tk.Button(buttons,text='Так, праворуч тільки мама - продовжити',command=approve).pack(side='left',padx=6)
    tk.Button(buttons,text='Скасувати',command=root.destroy).pack(side='left',padx=6)
    root.protocol('WM_DELETE_WINDOW',root.destroy)
    show();root.lift();root.mainloop()
    return state['approved']


def approve_photo(path,history_root=None):
    before=digest(path)
    image=load_photo(path)
    previous=find_successful_roi(history_root,before,image.size) if history_root is not None else None
    initial=previous if previous is not None else suggested_roi(image.size)
    selected=confirm_roi(image,initial,True) if previous is not None else confirm_roi(image,initial)
    if selected is None:
        raise probe.ProbeError('selection_cancelled','Вибір скасовано. Моделі не запускалися.')
    selected=checked_roi(image.size,selected)
    if digest(path)!=before:
        raise probe.ProbeError('source_changed','Фото змінилося під час вибору. Запустіть тест повторно.')
    return {'approved_sha256':before,'approved_roi':list(selected),'photo_size':list(image.size),
            'selection_confirmed':True,
            'initial_roi_source':'same_photo_successful_history' if previous is not None else 'legacy_suggestion',
            'historical_roi_kept':previous is not None and selected==previous,
            'profile_assumption':'sRGB when untagged; no automatic conversion'}


def approved_photo(path,sha,roi):
    if not isinstance(sha,str) or len(sha)!=64 or roi is None:
        raise probe.ProbeError('approval_missing','Немає підтвердженого вибору обличчя; модель не запускається.')
    if digest(path)!=sha:
        raise probe.ProbeError('source_changed','Локальне фото змінилося після підтвердження; результат відхилено.')
    image=load_photo(path)
    if digest(path)!=sha:
        raise probe.ProbeError('source_changed','Фото змінилося під час читання; модель не запускається.')
    return image,checked_roi(image.size,roi)
