"""Isolated interactive point-prompt experiment; uses 1.8.8's verified models and environment."""
import sys, time, traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox
import numpy as np
from PIL import Image, ImageTk
from inference import session, select_rf, SAM2, upsample_logits
from test_models import load_image, choose_point, overlay, new_folder, save_png


def predict(sam, face, box, corrections):
    """Same image embedding and RF box; accumulated positive/negative point prompts."""
    w,h=sam.w,sam.h
    x1,y1,x2,y2=box
    x1=max(0,min(w,x1));x2=max(0,min(w,x2))
    y1=max(0,min(h,y1));y2=max(0,min(h,y2))
    if x2<=x1 or y2<=y1: raise ValueError('Invalid detector prompt')
    points=[(x1,y1),(x2,y2),face]+[p for p,_ in corrections]
    labels=[2,3,1]+[label for _,label in corrections]
    if any(label not in (0,1) for _,label in corrections): raise ValueError('Invalid point label')
    pc=np.asarray(points,dtype=np.float32)*np.array([1024/w,1024/h],np.float32)
    values={**sam.feats, 'point_coords':pc[None], 'point_labels':np.asarray([labels],np.float32),
            'mask_input':np.zeros((1,1,256,256),np.float32), 'has_mask_input':np.zeros((1,),np.float32)}
    masks,scores=sam.decoder.run(['masks','iou_predictions'],values)
    if masks.ndim!=4 or scores.ndim!=2 or masks.shape[0]!=1 or scores.shape[0]!=1 or masks.shape[1]!=scores.shape[1] or not np.isfinite(scores).all() or not np.isfinite(masks).all():
        raise ValueError(f'Unexpected SAM output: {masks.shape}, {scores.shape}')
    k=int(np.argmax(scores[0])); return upsample_logits(masks[0,k],(w,h)),float(scores[0,k])


class Correction:
    def __init__(self, sam, face, box):
        self.sam=sam;self.face=face;self.box=box;self.points=[]
        mask,score=predict(sam,face,box,[])
        self.history=[(mask,score)]
    @property
    def mask(self):return self.history[-1][0]
    @property
    def score(self):return self.history[-1][1]
    def apply(self, point, label):
        if len(self.points)>=30:raise ValueError('Maximum 30 correction points; use Undo or Reset')
        x,y=point
        if not (0<=x<self.sam.w and 0<=y<self.sam.h):raise ValueError('Point outside image')
        trial=self.points+[(point,label)]
        mask,score=predict(self.sam,self.face,self.box,trial)
        # A failed decode must never destroy the previous preview.
        self.points=trial;self.history.append((mask,score))
    def undo(self):
        if self.points:self.points.pop();self.history.pop()
    def reset(self):
        self.points.clear();self.history=self.history[:1]


def save_results(dest,img,edit):
    before=edit.history[0][0];after=edit.mask
    save_png(dest,'1_BEFORE.png',img,before)
    save_png(dest,'2_AFTER.png',img,after)
    removed=int(np.logical_and(before,~after).sum());added=int(np.logical_and(after,~before).sum())
    lines=['Retouch Studio test 1.8.9','RF-DETR + SAM2 Tiny on CPU; NOT full agent pipeline or retouch.',
           'Model recomputes mask using face, RF box, and accumulated correction points.',
           'RF box is a model prompt only; output mask is NOT cropped to the box.',
           'Whole mask may change, not just clicked body part.',
           f'Photo {img.width}x{img.height}; face={edit.face}',
           f'Correction points (x,y,label: 0 remove, 1 add): {edit.points}',
           f'Predicted score before={edit.history[0][1]:.3f}; after={edit.score:.3f}',
           f'Pixels removed={removed}; added={added}; empty after={not after.any()}',
           'Green is a visual overlay, not verified accuracy. Original photo was not modified.']
    log='\n'.join(lines)+'\n'
    with (dest/'result.txt').open('x',encoding='utf-8') as f:f.write(log)
    print(log,flush=True)


class Editor:
    def __init__(self,root,img,edit):
        self.root=root;self.img=img;self.edit=edit;self.saved=False;self.busy=False
        self.win=tk.Toplevel(root);self.win.title('Retouch Studio 1.8.9 — виправлення маски')
        self.win.protocol('WM_DELETE_WINDOW',self.cancel)
        header=tk.Frame(self.win);header.pack(fill='x',padx=4,pady=3)
        self.mode=tk.IntVar(value=0);self.visible=tk.BooleanVar(value=True)
        tk.Radiobutton(header,text='Прибрати',variable=self.mode,value=0).pack(side='left')
        tk.Radiobutton(header,text='Додати',variable=self.mode,value=1).pack(side='left')
        tk.Button(header,text='Скасувати клік',command=self.undo).pack(side='left',padx=3)
        tk.Button(header,text='Спочатку',command=self.reset).pack(side='left',padx=3)
        tk.Checkbutton(header,text='Показати маску',variable=self.visible,command=self.draw).pack(side='left',padx=3)
        zoom=tk.Frame(self.win);zoom.pack(fill='x',padx=4)
        tk.Button(zoom,text='Збільшити +',command=lambda:self.zoom(1.5)).pack(side='left')
        tk.Button(zoom,text='Зменшити −',command=lambda:self.zoom(1/1.5)).pack(side='left')
        tk.Button(zoom,text='Зберегти результат',command=self.finish).pack(side='right',padx=4)
        self.text=tk.StringVar(value='Оберіть «Прибрати» і натисніть на чужу руку. Зелений — поточна маска.')
        tk.Label(self.win,textvariable=self.text,wraplength=850).pack(fill='x')
        area=tk.Frame(self.win);area.pack(fill='both',expand=True)
        max_w=max(200,root.winfo_screenwidth()-100);max_h=max(200,root.winfo_screenheight()-250)
        self.fit=min(1.0,max_w/img.width,max_h/img.height);self.scale=self.fit
        self.vw=max(1,round(img.width*self.fit));self.vh=max(1,round(img.height*self.fit))
        self.canvas=tk.Canvas(area,width=self.vw,height=self.vh,highlightthickness=0,bg='#222')
        hbar=tk.Scrollbar(area,orient='horizontal',command=self.canvas.xview)
        vbar=tk.Scrollbar(area,orient='vertical',command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=hbar.set,yscrollcommand=vbar.set)
        self.canvas.grid(row=0,column=0,sticky='nsew');vbar.grid(row=0,column=1,sticky='ns');hbar.grid(row=1,column=0,sticky='ew')
        area.grid_rowconfigure(0,weight=1);area.grid_columnconfigure(0,weight=1)
        self.canvas.bind('<Button-1>',self.click)
        self.draw()
        self.win.deiconify();self.win.lift();self.win.attributes('-topmost',True);self.win.update_idletasks();self.win.focus_force();self.win.grab_set()
        root.wait_window(self.win)
    def draw(self):
        image=overlay(self.img,self.edit.mask) if self.visible.get() else self.img
        self.dw=max(1,round(self.img.width*self.scale));self.dh=max(1,round(self.img.height*self.scale))
        display=image.resize((self.dw,self.dh),Image.Resampling.LANCZOS)
        self.pic=ImageTk.PhotoImage(display,master=self.win)
        self.canvas.delete('all');self.canvas.create_image(0,0,anchor='nw',image=self.pic)
        self.canvas.configure(scrollregion=(0,0,self.dw,self.dh))
    def zoom(self,factor):
        # Preserve the centre of the current viewport so zooming does not jump away.
        cx=(self.canvas.canvasx(self.canvas.winfo_width()/2)/self.dw)
        cy=(self.canvas.canvasy(self.canvas.winfo_height()/2)/self.dh)
        self.scale=max(self.fit,min(self.fit*4,self.scale*factor));self.draw()
        self.canvas.xview_moveto(max(0,cx-self.canvas.winfo_width()/(2*self.dw)))
        self.canvas.yview_moveto(max(0,cy-self.canvas.winfo_height()/(2*self.dh)))
    def click(self,event):
        if self.busy:return
        x=max(0,min(self.img.width-1,int(self.canvas.canvasx(event.x)*self.img.width/self.dw)))
        y=max(0,min(self.img.height-1,int(self.canvas.canvasy(event.y)*self.img.height/self.dh)))
        label=int(self.mode.get());self.busy=True
        self.text.set('Перераховуємо маску…');self.win.update_idletasks()
        try:
            t=time.perf_counter();self.edit.apply((x,y),label);self.draw()
            self.text.set(f'Кліків: {len(self.edit.points)}. Перевірте всю маску; вона могла змінитися і в інших місцях.')
            print('Correction',('ADD' if label else 'REMOVE'),(x,y),f'{time.perf_counter()-t:.2f} sec',flush=True)
        except Exception as e:
            print(traceback.format_exc(),flush=True)
            self.text.set('Клік не застосовано. Попередня маска збережена.')
            messagebox.showerror('Помилка перерахунку',str(e),parent=self.win)
        finally:self.busy=False
    def undo(self):self.edit.undo();self.draw();self.text.set('Останній клік скасовано.')
    def reset(self):self.edit.reset();self.draw();self.text.set('Повернуто початкову маску.')
    def finish(self):self.saved=True;self.win.destroy()
    def cancel(self):
        if messagebox.askyesno('Скасувати?', 'Закрити без збереження результатів?',parent=self.win):self.win.destroy()


def main():
    root=tk.Tk();root.title('Retouch Studio — тест кліку 1.8.9');root.geometry('570x150');root.resizable(False,False)
    status=tk.StringVar(value='Крок 1: виберіть копію фото.')
    tk.Label(root,textvariable=status,wraplength=530,font=('Arial',12)).pack(expand=True,padx=15,pady=15)
    root.update();root.lift();root.attributes('-topmost',True);root.update();root.attributes('-topmost',False)
    dest=None
    try:
        print('STEP 1: Select photo copy.',flush=True)
        photo=filedialog.askopenfilename(parent=root,title='КРОК 1: виберіть копію фото',filetypes=[('Фото','*.jpg *.jpeg *.png *.tif *.tiff'),('Усі файли','*.*')])
        if not photo:return 0
        status.set('Крок 2: виберіть папку результатів.');root.update()
        output=filedialog.askdirectory(parent=root,title='КРОК 2: виберіть папку для результатів')
        if not output:return 0
        img=load_image(photo);status.set('Крок 3: натисніть на обличчя однієї людини.');root.update()
        face=choose_point(root,img)
        if face is None:return 0
        dest=new_folder(output);print('Results:',dest,flush=True)
        status.set('Готуємо початкову маску на CPU. Зачекайте…');root.update()
        t=time.perf_counter();rf=session('rfdetr-seg-medium.onnx')
        (_,_,box),count=select_rf(rf,img,face);del rf
        sam=SAM2(img);edit=Correction(sam,face,box)
        print('Initial mask:',f'{time.perf_counter()-t:.1f} sec',f'RF matches={count}',flush=True)
        status.set('Виправте маску в новому вікні.');root.update()
        editor=Editor(root,img,edit)
        if not editor.saved:
            print('Cancelled: no results saved.',flush=True);return 0
        save_results(dest,img,edit)
        messagebox.showinfo('Збережено',f'Папка: {dest}\nНадішліть 1_BEFORE.png, 2_AFTER.png і result.txt.',parent=root)
        return 0
    except Exception as e:
        error=traceback.format_exc();print(error,flush=True)
        if dest:
            try:
                with (dest/'result.txt').open('x',encoding='utf-8') as f:f.write('Retouch Studio 1.8.9 FAILED\n'+error)
            except OSError:pass
        messagebox.showerror('Помилка тесту',str(e)+'\nНадішліть result.txt або скриншот чорного вікна.',parent=root)
        return 1
    finally:root.destroy()


if __name__=='__main__':sys.exit(main())
