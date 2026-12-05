"""Local visual ROI approval. No model, recognition, uploads or mask editing."""
import hashlib
import io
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


def confirm_roi(image,initial):
    import tkinter as tk
    from PIL import Image,ImageTk
    root=tk.Tk();root.title('Підтвердь обличчя мами — ретуш ще НЕ запущено')
    max_height=max(200,min(620,root.winfo_screenheight()-220))
    max_width=max(180,min(460,(root.winfo_screenwidth()-100)//2))
    thumb=image.copy();thumb.thumbnail((max_width,max_height),Image.Resampling.LANCZOS)
    sx=image.width/thumb.width;sy=image.height/thumb.height
    state={'roi':initial,'approved':None,'start':None}
    tk.Label(root,text='Праворуч має бути тільки голова мами, БЕЗ дитини.\nЯкщо рамка не там — обведи голову мами мишею на фото зліва.',wraplength=max_width*2).pack(padx=12,pady=8)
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
    tk.Button(buttons,text='Так, праворуч тільки мама — продовжити',command=approve).pack(side='left',padx=6)
    tk.Button(buttons,text='Скасувати',command=root.destroy).pack(side='left',padx=6)
    root.protocol('WM_DELETE_WINDOW',root.destroy)
    show();root.lift();root.mainloop()
    return state['approved']


def approve_photo(path):
    before=digest(path)
    image=load_photo(path)
    selected=confirm_roi(image,suggested_roi(image.size))
    if selected is None:
        raise probe.ProbeError('selection_cancelled','Вибір скасовано. Моделі не запускалися.')
    selected=checked_roi(image.size,selected)
    if digest(path)!=before:
        raise probe.ProbeError('source_changed','Фото змінилося під час вибору. Запустіть тест повторно.')
    return {'approved_sha256':before,'approved_roi':list(selected),'photo_size':list(image.size),
            'selection_confirmed':True,'profile_assumption':'sRGB when untagged; no automatic conversion'}


def approved_photo(path,sha,roi):
    if not isinstance(sha,str) or len(sha)!=64 or roi is None:
        raise probe.ProbeError('approval_missing','Немає підтвердженого вибору обличчя; модель не запускається.')
    if digest(path)!=sha:
        raise probe.ProbeError('source_changed','Локальне фото змінилося після підтвердження; результат відхилено.')
    image=load_photo(path)
    if digest(path)!=sha:
        raise probe.ProbeError('source_changed','Фото змінилося під час читання; модель не запускається.')
    return image,checked_roi(image.size,roi)
