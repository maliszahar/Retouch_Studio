"""Independent CPU test of RF-DETR-Seg, SAM 2.1 and simple guided SAM 2.1."""
import datetime, os, sys, time, traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox
import numpy as np
from PIL import Image, ImageTk, ImageOps
from inference import session, select_rf, SAM2

MAX_SIDE=1600


def load_image(path):
    with Image.open(path) as source:
        img=ImageOps.exif_transpose(source).convert('RGB')
    if max(img.size)>MAX_SIDE:
        scale=MAX_SIDE/max(img.size)
        img=img.resize((max(1,round(img.width*scale)),max(1,round(img.height*scale))),Image.Resampling.LANCZOS)
    return img


def choose_point(root,img):
    w,h=img.size
    scale=min(1.0, max(1,root.winfo_screenwidth()-100)/w, max(1,root.winfo_screenheight()-200)/h)
    dw,dh=max(1,round(w*scale)),max(1,round(h*scale))
    win=tk.Toplevel(root);win.title('Натисніть на обличчя ОДНІЄЇ людини')
    tk.Label(win,text='Натисніть на обличчя людини, яку хочете виділити.').pack()
    pic=ImageTk.PhotoImage(img.resize((dw,dh),Image.Resampling.LANCZOS), master=win)
    canvas=tk.Canvas(win,width=dw,height=dh,highlightthickness=0);canvas.pack()
    canvas.create_image(0,0,anchor='nw',image=pic)
    chosen=[]
    def click(e):
        chosen.append((min(w-1,max(0,int(e.x*w/dw))),min(h-1,max(0,int(e.y*h/dh)))))
        win.destroy()
    canvas.bind('<Button-1>',click);win.protocol('WM_DELETE_WINDOW',win.destroy)
    win.deiconify();win.lift();win.attributes('-topmost',True);win.update_idletasks();win.focus_force();win.grab_set()
    root.wait_window(win)
    return chosen[0] if chosen else None


def overlay(img,mask):
    arr=np.asarray(img,dtype=np.uint8)
    if mask.shape!=arr.shape[:2]: raise ValueError('Mask size differs from photo')
    out=arr.copy();out[mask]=(arr[mask].astype(np.float32)*.55+np.array([0,255,0],np.float32)*.45).astype(np.uint8)
    return Image.fromarray(out)


def new_folder(out):
    stamp=datetime.datetime.now().strftime('Retouch_RF_SAM2_%Y%m%d_%H%M%S')
    for i in range(1000):
        p=Path(out)/(stamp+(f'_{i}' if i else ''))
        try:p.mkdir();return p
        except FileExistsError:pass
    raise FileExistsError('Could not create unique output folder')


def save_png(dest,name,img,mask):
    with (dest/name).open('xb') as f:overlay(img,mask).save(f,format='PNG')


def execute(img,point,dest,notify=lambda _:None):
    lines=['Retouch Studio test 1.8.8','CPU only; selected one face point.',
           'RF-DETR-Seg M; SAM 2.1 Tiny one-point; and RF box + SAM point.',
           'NOT full agent pipeline: no pose, negative clicks, split, seam filling, or retouch.',
           f'Working photo size {img.width}x{img.height}, clicked point {point}.',
           'Timing includes loading and inference; guided SAM reuses encoder.', '']
    successes=0; box=None
    def fail(name):
        err=traceback.format_exc(); print(err,flush=True);lines.append(name+': FAILED\n'+err)
    notify('RF-DETR працює на CPU…');t=time.perf_counter()
    try:
        rf=session('rfdetr-seg-medium.onnx')
        (score,mask,box),count=select_rf(rf,img,point)
        save_png(dest,'RF_DETR_M.png',img,mask);successes+=1
        lines.append(f'RF_DETR_M: OK; {time.perf_counter()-t:.1f} sec; matching masks={count}; score={score:.3f}; empty={not mask.any()}')
        del rf
    except Exception: fail('RF_DETR_M')
    notify('SAM 2.1 працює на CPU…');t=time.perf_counter()
    try:
        sam=SAM2(img)
        mask,score=sam.predict(point)
        save_png(dest,'SAM2_TINY_1point.png',img,mask);successes+=1
        lines.append(f'SAM2_TINY_1point: OK; {time.perf_counter()-t:.1f} sec; predicted score={score:.3f}; clicked inside={bool(mask[point[1],point[0]])}; empty={not mask.any()}')
        if box is not None:
            t=time.perf_counter()
            try:
                mask,score=sam.predict(point,box=box)
                save_png(dest,'RF_BOX_SAM2.png',img,mask);successes+=1
                lines.append(f'RF_BOX_SAM2: OK; {time.perf_counter()-t:.1f} sec with cached SAM encoder; predicted score={score:.3f}; clicked inside={bool(mask[point[1],point[0]])}; empty={not mask.any()}')
            except Exception:fail('RF_BOX_SAM2')
        else:lines.append('RF_BOX_SAM2: SKIPPED; RF-DETR did not identify an unambiguous person.')
    except Exception:fail('SAM2_TINY_1point')
    lines.append('Green is a prediction, not verified accuracy. Original photo not modified.')
    log='\n'.join(lines)+'\n'
    (dest/'result.txt').write_text(log,encoding='utf-8'); print(log,flush=True)
    return successes


def main():
    root=tk.Tk();root.title('Retouch Studio - тест RF-DETR та SAM2 1.8.8')
    root.geometry('580x160');root.resizable(False,False)
    status=tk.StringVar(value='Крок 1: виберіть копію фото.')
    tk.Label(root,textvariable=status,wraplength=540,justify='center',font=('Arial',12)).pack(expand=True,padx=15,pady=15)
    root.update();root.lift();root.attributes('-topmost',True);root.update();root.attributes('-topmost',False)
    dest=None
    try:
        print('STEP 1: Select a copy of the photo.',flush=True)
        photo=filedialog.askopenfilename(parent=root,title='КРОК 1: виберіть копію фото',filetypes=[('Фото','*.jpg *.jpeg *.png *.tif *.tiff'),('Усі файли','*.*')])
        if not photo:return 0
        status.set('Крок 2: виберіть папку для результатів.');root.update()
        out=filedialog.askdirectory(parent=root,title='КРОК 2: виберіть папку для результатів')
        if not out:return 0
        img=load_image(photo)
        status.set('Крок 3: натисніть на обличчя у вікні з фото.');root.update()
        print('STEP 3: Click ONE face.',flush=True)
        point=choose_point(root,img)
        if point is None:return 0
        dest=new_folder(out);print('Results:',dest,flush=True)
        def notify(text):status.set(text+' Зачекайте.');root.update();print(text,flush=True)
        successes=execute(img,point,dest,notify)
        messagebox.showinfo('Тест завершено',f'Результати: {dest}\nНадішліть усі PNG та result.txt.',parent=root)
        return 0 if successes else 1
    except Exception as e:
        error=traceback.format_exc();print(error,flush=True)
        if dest:
            try:(dest/'result.txt').write_text('Retouch Studio 1.8.8 FAILED\n'+error,encoding='utf-8')
            except OSError:pass
        messagebox.showerror('Помилка тесту',str(e)+'\nНадішліть result.txt або скриншот чорного вікна.',parent=root)
        return 1
    finally:root.destroy()


if __name__=='__main__':sys.exit(main())
