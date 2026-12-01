"""Experimental smart erase with explicit proposal; no retouch or destructive file edits.
Requires the isolated 1.8.8 test folder and its verified RF-DETR and SAM2 models.
"""
import sys, time, traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox
import numpy as np
from PIL import Image, ImageTk, ImageDraw
from inference import session, select_rf, SAM2, upsample_logits
from test_models import load_image, choose_point, overlay, new_folder, save_png


def sample_stroke(points, limit=6):
    """Use up to six points evenly spaced along the drawn path, in image coordinates."""
    if not points: raise ValueError('Empty stroke')
    unique=[tuple(map(int,points[0]))]
    for p in points[1:]:
        p=tuple(map(int,p))
        if p!=unique[-1]:unique.append(p)
    if len(unique)==1:return unique
    arr=np.asarray(unique,dtype=np.float64)
    lengths=np.concatenate(([0.0],np.cumsum(np.hypot(np.diff(arr[:,0]),np.diff(arr[:,1])))))
    n=min(limit,len(unique))
    indices=np.searchsorted(lengths,np.linspace(0,lengths[-1],n)).clip(0,len(unique)-1)
    return [unique[int(i)] for i in dict.fromkeys(indices)]


def predict_candidate(sam, strokes):
    """Separate SAM selection from hand/protect strokes; never recomputes the person mask."""
    points=[];labels=[]
    for label,stroke in strokes:
        if label not in (0,1):raise ValueError('Invalid stroke label')
        pts=sample_stroke(stroke)
        points.extend(pts);labels.extend([label]*len(pts))
    if not points or 1 not in labels:raise ValueError('Mark the area to remove first')
    if len(points)>60:raise ValueError('Too many marks: clear marks and try again')
    pc=np.asarray(points,dtype=np.float32)*np.array([1024/sam.w,1024/sam.h],np.float32)
    data={**sam.feats,'point_coords':pc[None], 'point_labels':np.asarray([labels],np.float32),
          'mask_input':np.zeros((1,1,256,256),np.float32),'has_mask_input':np.zeros((1,),np.float32)}
    masks,scores=sam.decoder.run(['masks','iou_predictions'],data)
    if masks.ndim!=4 or scores.ndim!=2 or masks.shape[0]!=1 or scores.shape[0]!=1 or masks.shape[1]!=scores.shape[1] or not np.isfinite(masks).all() or not np.isfinite(scores).all():
        raise ValueError(f'Unexpected SAM output: {masks.shape}, {scores.shape}')
    k=int(np.argmax(scores[0]));return upsample_logits(masks[0,k],(sam.w,sam.h)),float(scores[0,k])


def hard_stroke(mask, points, width, add):
    """Hard round brush: only pixels touched by the stroke change."""
    if not points:raise ValueError('Empty stroke')
    points=[tuple(map(int,p)) for p in points]
    width=max(1,int(width));layer=Image.new('L',(mask.shape[1],mask.shape[0]),0);draw=ImageDraw.Draw(layer)
    if len(points)>1:draw.line(points,fill=255,width=width,joint='curve')
    radius=width/2
    for x,y in points:
        draw.ellipse((x-radius,y-radius,x+radius,y+radius),fill=255)
    mark=np.asarray(layer)>0
    out=mask.copy();out[mark]=bool(add);return out


class MaskEditor:
    def __init__(self,sam,mask):
        self.sam=sam;self.history=[mask.copy()];self.strokes=[];self.proposal=None;self.score=None
        self.last_preview=None;self.actions=[]
    @property
    def mask(self):return self.history[-1]
    def propose(self,points,label):
        if label==0 and not any(lab==1 for lab,_ in self.strokes):
            raise ValueError('First mark the area to remove.')
        trial=self.strokes+[(label,list(points))]
        candidate,score=predict_candidate(self.sam,trial)
        # Nothing is committed unless the separate candidate inference succeeded.
        self.strokes=trial;self.proposal=candidate;self.score=score
        self.last_preview=(self.mask.copy(),candidate.copy())
        self.actions.append(f'proposal label={label}, sampled_points={sample_stroke(points)}, affected_pixels={int((self.mask & candidate).sum())}')
    def clear(self):self.strokes=[];self.proposal=None;self.score=None
    def apply(self):
        if self.proposal is None:raise ValueError('No proposed area to remove')
        prev=self.mask;changed=prev & self.proposal
        self.history.append(prev & ~self.proposal)
        self.actions.append(f'smart remove pixels={int(changed.sum())}, proposal score={self.score:.3f}')
        self.clear()
    def hard(self,points,width,add):
        updated=hard_stroke(self.mask,points,width,add)
        changed=int(np.count_nonzero(updated!=self.mask))
        self.history.append(updated)
        self.actions.append(f'hard {"add" if add else "erase"} pixels={changed}, width={int(width)}')
        self.clear()
    def undo(self):
        if len(self.history)>1:
            self.history.pop();self.actions.append('undo')
        self.clear()
    def reset(self):
        self.history=self.history[:1];self.actions.append('reset');self.clear()


def preview(img,mask,candidate=None):
    """Green is kept mask; RED shows exactly which currently masked pixels would be removed."""
    rgb=np.asarray(img,dtype=np.uint8);out=rgb.copy()
    if mask.shape!=rgb.shape[:2] or (candidate is not None and candidate.shape!=mask.shape):raise ValueError('Mask size mismatch')
    out[mask]=(rgb[mask].astype(np.float32)*.55+np.array([0,255,0],np.float32)*.45).astype(np.uint8)
    if candidate is not None:
        red=mask & candidate
        out[red]=(rgb[red].astype(np.float32)*.30+np.array([255,30,0],np.float32)*.70).astype(np.uint8)
    return Image.fromarray(out)


def save_results(dest,img,edit):
    before,after=edit.history[0],edit.mask
    save_png(dest,'1_BEFORE.png',img,before);save_png(dest,'2_AFTER.png',img,after)
    if edit.last_preview is not None:
        with (dest/'3_PREVIEW.png').open('xb') as f:preview(img,*edit.last_preview).save(f,format='PNG')
    removed=int((before & ~after).sum());added=int((after & ~before).sum())
    lines=['Retouch Studio test 1.9.0','CPU only. RF-DETR+SAM2 baseline; separate SAM2 stroke-based selection.',
           'Red preview = proposal intersected with the current mask; applied only on confirmation.',
           'Smart erase changes only the confirmed proposal. Hard brush changes only touched pixels.',
           'No full BBoxMaskPose or other-agent pipeline, no Photoshop or retouch.',
           f'Working photo size={img.width}x{img.height}; removed vs initial={removed}; added={added}',
           'Actions:']+['  '+s for s in edit.actions]
    lines+=['3_PREVIEW.png, if present, is the most recent proposal, not necessarily applied.',
            'The model may select the wrong area. Original photo is not modified.']
    text='\n'.join(lines)+'\n'
    with (dest/'result.txt').open('x',encoding='utf-8') as f:f.write(text)
    print(text,flush=True)


class Editor:
    def __init__(self,root,img,edit):
        self.root=root;self.img=img;self.edit=edit;self.saved=False;self.busy=False;self.drawing=[]
        self.win=tk.Toplevel(root);self.win.title('Retouch Studio 1.9.0 — розумна гумка (тест)')
        self.win.protocol('WM_DELETE_WINDOW',self.cancel)
        self.mode=tk.StringVar(value='smart');self.visible=tk.BooleanVar(value=True);self.width=tk.IntVar(value=20)
        row=tk.Frame(self.win);row.pack(fill='x',padx=4,pady=3)
        for text,value in [('Позначити руку','smart'),('Захистити','protect'),('Гумка','erase'),('Пензель','add')]:
            tk.Radiobutton(row,text=text,variable=self.mode,value=value).pack(side='left')
        tk.Checkbutton(row,text='Показати маску',variable=self.visible,command=self.draw).pack(side='left',padx=4)
        row2=tk.Frame(self.win);row2.pack(fill='x',padx=4)
        tk.Button(row2,text='Підтвердити прибирання',command=self.confirm).pack(side='left')
        tk.Button(row2,text='Очистити позначки',command=self.clear).pack(side='left',padx=3)
        tk.Button(row2,text='Скасувати дію',command=self.undo).pack(side='left',padx=3)
        tk.Button(row2,text='Спочатку',command=self.reset).pack(side='left',padx=3)
        row3=tk.Frame(self.win);row3.pack(fill='x',padx=4)
        tk.Button(row3,text='Збільшити +',command=lambda:self.zoom(1.5)).pack(side='left')
        tk.Button(row3,text='Зменшити −',command=lambda:self.zoom(1/1.5)).pack(side='left')
        tk.Label(row3,text='Розмір пензля:').pack(side='left',padx=4)
        tk.Scale(row3,from_=3,to=100,orient='horizontal',variable=self.width,length=130).pack(side='left')
        tk.Button(row3,text='Зберегти результат',command=self.finish).pack(side='right',padx=4)
        self.text=tk.StringVar(value='Проведіть ВСЕРЕДИНІ чужої руки. Червоне — лише пропозиція, ще не стерто.')
        tk.Label(self.win,textvariable=self.text,wraplength=850).pack(fill='x')
        area=tk.Frame(self.win);area.pack(fill='both',expand=True)
        max_w=max(200,root.winfo_screenwidth()-100);max_h=max(200,root.winfo_screenheight()-300)
        self.fit=min(1.0,max_w/img.width,max_h/img.height);self.scale=self.fit
        self.vw=max(1,round(img.width*self.fit));self.vh=max(1,round(img.height*self.fit))
        self.canvas=tk.Canvas(area,width=self.vw,height=self.vh,highlightthickness=0,bg='#222')
        hbar=tk.Scrollbar(area,orient='horizontal',command=self.canvas.xview);vbar=tk.Scrollbar(area,orient='vertical',command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=hbar.set,yscrollcommand=vbar.set)
        self.canvas.grid(row=0,column=0,sticky='nsew');vbar.grid(row=0,column=1,sticky='ns');hbar.grid(row=1,column=0,sticky='ew')
        area.grid_rowconfigure(0,weight=1);area.grid_columnconfigure(0,weight=1)
        self.canvas.bind('<ButtonPress-1>',self.press);self.canvas.bind('<B1-Motion>',self.move);self.canvas.bind('<ButtonRelease-1>',self.release)
        self.draw();self.win.deiconify();self.win.lift();self.win.attributes('-topmost',True);self.win.update_idletasks();self.win.focus_force();self.win.grab_set()
        root.wait_window(self.win)
    def draw(self):
        image=preview(self.img,self.edit.mask,self.edit.proposal) if self.visible.get() else self.img
        self.dw=max(1,round(self.img.width*self.scale));self.dh=max(1,round(self.img.height*self.scale))
        self.pic=ImageTk.PhotoImage(image.resize((self.dw,self.dh),Image.Resampling.LANCZOS),master=self.win)
        self.canvas.delete('all');self.canvas.create_image(0,0,anchor='nw',image=self.pic)
        self.canvas.configure(scrollregion=(0,0,self.dw,self.dh))
    def zoom(self,factor):
        cx=self.canvas.canvasx(self.canvas.winfo_width()/2)/self.dw;cy=self.canvas.canvasy(self.canvas.winfo_height()/2)/self.dh
        self.scale=max(self.fit,min(self.fit*4,self.scale*factor));self.draw()
        self.canvas.xview_moveto(max(0,cx-self.canvas.winfo_width()/(2*self.dw)));self.canvas.yview_moveto(max(0,cy-self.canvas.winfo_height()/(2*self.dh)))
    def point(self,event):
        x=max(0,min(self.img.width-1,int(self.canvas.canvasx(event.x)*self.img.width/self.dw)))
        y=max(0,min(self.img.height-1,int(self.canvas.canvasy(event.y)*self.img.height/self.dh)))
        return x,y
    def press(self,event):
        if self.busy:return
        self.drawing=[self.point(event)];self.start_mode=self.mode.get()
    def move(self,event):
        if self.busy or not self.drawing:return
        old=self.drawing[-1];new=self.point(event);self.drawing.append(new)
        col={'smart':'#ff3020','protect':'#328aff','erase':'#ff3020','add':'#00ff40'}.get(self.start_mode,'white')
        x1,y1=old;x2,y2=new
        self.canvas.create_line(x1*self.dw/self.img.width,y1*self.dh/self.img.height,x2*self.dw/self.img.width,y2*self.dh/self.img.height,fill=col,width=3,capstyle='round')
    def release(self,event):
        if self.busy or not self.drawing:return
        points=self.drawing+[self.point(event)];self.drawing=[];self.busy=True
        self.text.set('Зачекайте, перевіряємо ділянку…');self.win.update_idletasks()
        try:
            if self.start_mode in ('smart','protect'):
                self.edit.propose(points,1 if self.start_mode=='smart' else 0)
                self.visible.set(True)  # Always show the proposal before it can be confirmed.
                affected=int((self.edit.mask & self.edit.proposal).sum());total=int(self.edit.mask.sum())
                self.text.set(f'Червоне ще НЕ стерто: {affected} пікселів ({100*affected/max(1,total):.1f}% маски). Перевірте перед підтвердженням.')
            else:
                if self.edit.proposal is not None and not messagebox.askyesno('Позначки','Застосування ручного пензля очистить непідтверджену пропозицію. Продовжити?',parent=self.win):
                    self.text.set('Ручний пензель скасовано.');self.draw();return
                self.edit.hard(points,self.width.get(),self.start_mode=='add')
                self.text.set('Ручний штрих застосовано. Можна скасувати дію.')
            self.draw()
        except Exception as e:
            print(traceback.format_exc(),flush=True);self.draw();self.text.set('Дію не застосовано; попередня маска збережена.')
            messagebox.showerror('Помилка',str(e),parent=self.win)
        finally:self.busy=False
    def confirm(self):
        if self.edit.proposal is None:
            messagebox.showinfo('Немає пропозиції','Спершу позначте руку.',parent=self.win);return
        if not self.visible.get():
            self.visible.set(True);self.draw()
            messagebox.showinfo('Перевірте пропозицію','Маску знову показано. Перевірте червоне й натисніть підтвердження ще раз.',parent=self.win)
            return
        count=int((self.edit.mask & self.edit.proposal).sum());pct=100*count/max(1,int(self.edit.mask.sum()))
        if messagebox.askyesno('Підтвердження',f'Прибрати ЧЕРВОНУ область?\nЦе {pct:.1f}% поточної маски. Перевірте, чи не виділено живіт або інші потрібні частини.',parent=self.win):
            self.edit.apply();self.draw();self.text.set('Червону ділянку прибрано. Інші пікселі не перераховувалися.')
    def clear(self):self.edit.clear();self.draw();self.text.set('Позначки очищено; маску не змінено.')
    def undo(self):self.edit.undo();self.draw();self.text.set('Останню дію скасовано; позначки очищено.')
    def reset(self):
        if messagebox.askyesno('Спочатку?','Повернути початкову маску?',parent=self.win):
            self.edit.reset();self.draw();self.text.set('Повернуто початкову маску.')
    def finish(self):
        if self.edit.proposal is not None and not messagebox.askyesno('Пропозицію не підтверджено','Зберегти маску БЕЗ застосування червоної пропозиції?',parent=self.win):return
        self.saved=True;self.win.destroy()
    def cancel(self):
        if messagebox.askyesno('Скасувати?','Закрити без збереження?',parent=self.win):self.win.destroy()


def main():
    root=tk.Tk();root.title('Retouch Studio — тест розумної гумки 1.9.0');root.geometry('600x150');root.resizable(False,False)
    status=tk.StringVar(value='Крок 1: виберіть копію фото.')
    tk.Label(root,textvariable=status,wraplength=550,font=('Arial',12)).pack(expand=True,padx=15,pady=15)
    root.update();root.lift();root.attributes('-topmost',True);root.update();root.attributes('-topmost',False)
    dest=None
    try:
        print('STEP 1: Select a copy of the photo.',flush=True)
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
        start=time.perf_counter();rf=session('rfdetr-seg-medium.onnx')
        (_,_,box),count=select_rf(rf,img,face);del rf
        sam=SAM2(img);mask,score=sam.predict(face,box=box)
        print(f'Initial mask {time.perf_counter()-start:.1f} sec, RF matches={count}, SAM score={score:.3f}',flush=True)
        edit=MaskEditor(sam,mask);status.set('Виправте маску в новому вікні.');root.update()
        editor=Editor(root,img,edit)
        if not editor.saved:print('Cancelled: no results saved.',flush=True);return 0
        save_results(dest,img,edit)
        messagebox.showinfo('Збережено',f'Папка: {dest}\nНадішліть усі PNG і result.txt.',parent=root)
        return 0
    except Exception as e:
        error=traceback.format_exc();print(error,flush=True)
        if dest:
            try:
                with (dest/'result.txt').open('x',encoding='utf-8') as f:f.write('Retouch Studio 1.9.0 FAILED\n'+error)
            except OSError:pass
        messagebox.showerror('Помилка тесту',str(e)+'\nНадішліть result.txt або скриншот чорного вікна.',parent=root)
        return 1
    finally:root.destroy()


if __name__=='__main__':sys.exit(main())
