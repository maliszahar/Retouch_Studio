"""Experimental cursor-following edge path. Existing 1.8.8 test models are read-only."""
import sys,time,math,heapq,traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog,messagebox
import numpy as np
from PIL import Image,ImageTk,ImageOps,ImageDraw,ImageFilter
from inference import session,select_rf,SAM2
from test_models import load_image,choose_point,overlay,new_folder,save_png


def original_image(path):
    with Image.open(path) as source:
        return ImageOps.exif_transpose(source).convert('RGB')


def edge_map(img):
    """PIL colour edges; no network, no mask crop and no assumption of sharp edges."""
    return np.asarray(img.filter(ImageFilter.FIND_EDGES).convert('L'),dtype=np.uint8)


def straight(a,b):
    """Return an ordinary line on failure; always visibly flagged to the user."""
    dx=b[0]-a[0];dy=b[1]-a[1];n=max(abs(dx),abs(dy))
    if n==0:return [a]
    return [(round(a[0]+dx*i/n),round(a[1]+dy*i/n)) for i in range(n+1)]


def trace_edge(edges,start,end,radius=40,max_nodes=90000):
    """Approximate image-edge path inside a rounded corridor around two user anchors.

    The corridor only guides this *line search*, not a rectangular photo or mask crop.
    Fallback to a straight line when the search is too large is explicitly reported.
    """
    h,w=edges.shape
    x0,y0=map(int,start);x1,y1=map(int,end)
    if not (0<=x0<w and 0<=y0<h and 0<=x1<w and 0<=y1<h):raise ValueError('Point outside photo')
    start=(x0,y0);end=(x1,y1)
    if start==end:return [start],False
    radius=max(2,min(150,int(radius)));r2=radius*radius
    dx=x1-x0;dy=y1-y0;length2=dx*dx+dy*dy
    def in_corridor(x,y):
        t=max(0.0,min(1.0,((x-x0)*dx+(y-y0)*dy)/length2))
        ex=x-(x0+t*dx);ey=y-(y0+t*dy)
        return ex*ex+ey*ey<=r2
    def heuristic(x,y):return math.hypot(x-x1,y-y1)
    queue=[(heuristic(x0,y0),0.0,start)];best={start:0.0};parent={};expanded=0
    steps=((1,0,1.0),(-1,0,1.0),(0,1,1.0),(0,-1,1.0),(1,1,math.sqrt(2)),(1,-1,math.sqrt(2)),(-1,1,math.sqrt(2)),(-1,-1,math.sqrt(2)))
    while queue:
        _,dist,p=heapq.heappop(queue)
        if dist!=best.get(p):continue
        if p==end:
            path=[p]
            while p!=start:p=parent[p];path.append(p)
            path.reverse();return path,False
        expanded+=1
        if expanded>max_nodes:return straight(start,end),True
        x,y=p
        for sx,sy,step in steps:
            nx=x+sx;ny=y+sy
            if nx<0 or ny<0 or nx>=w or ny>=h or not in_corridor(nx,ny):continue
            # Strong colour transitions are cheaper; weak skin edges may still fail.
            val=int(edges[ny,nx]);cost=step*(1.0+5.0*(255-val)/255.0)
            nd=dist+cost;key=(nx,ny)
            if nd<best.get(key,float('inf')):
                best[key]=nd;parent[key]=p
                heapq.heappush(queue,(nd+heuristic(nx,ny),nd,key))
    return straight(start,end),True


def polygon_mask(shape,segments):
    h,w=shape;points=[]
    for segment in segments:
        for p in segment:
            if not points or p!=points[-1]:points.append(p)
    if len(points)<3:raise ValueError('Потрібно не менше трьох різних точок контуру.')
    if len(set(points))<3:raise ValueError('Контур занадто малий.')
    plane=Image.new('1',(w,h),0);ImageDraw.Draw(plane).polygon(points,fill=1)
    return np.asarray(plane,dtype=bool)


class Lasso:
    def __init__(self,img,mask):
        self.img=img;self.edges=edge_map(img);self.history=[mask.copy()]
        self.points=[];self.segments=[];self.flags=[];self.proposal=None;self.closing=None;self.last_preview=None;self.actions=[]
    @property
    def mask(self):return self.history[-1]
    def add_point(self,point,radius):
        if self.proposal is not None:raise ValueError('Спочатку очистіть або підтвердьте червону область.')
        p=tuple(map(int,point))
        if not (0<=p[0]<self.img.width and 0<=p[1]<self.img.height):raise ValueError('Точка поза фото')
        if self.points and p==self.points[-1]:return False
        if not self.points:self.points.append(p);return False
        path,fallback=trace_edge(self.edges,self.points[-1],p,radius)
        self.points.append(p);self.segments.append(path);self.flags.append(fallback)
        self.actions.append(f'anchor={p} radius={int(radius)} fallback_straight={fallback}')
        return fallback
    def undo_point(self):
        self.proposal=None;self.closing=None
        if self.points:self.points.pop()
        if self.segments:self.segments.pop();self.flags.pop()
    def clear_line(self):self.points=[];self.segments=[];self.flags=[];self.proposal=None;self.closing=None
    def close_preview(self,radius):
        if len(self.points)<3:raise ValueError('Поставте щонайменше три точки навколо руки.')
        closing,fallback=trace_edge(self.edges,self.points[-1],self.points[0],radius)
        candidate=polygon_mask(self.mask.shape,self.segments+[closing])
        self.closing=closing;self.proposal=candidate;self.last_preview=(self.mask.copy(),candidate.copy())
        self.actions.append(f'preview anchors={len(self.points)} radius={int(radius)} fallback_closing={fallback} affected={int((self.mask & candidate).sum())}')
        return fallback
    def apply(self):
        if self.proposal is None:raise ValueError('Спочатку замкніть контур і перевірте червоне.')
        before=self.mask;changed=before & self.proposal
        self.history.append(before & ~self.proposal)
        count=int(changed.sum());self.actions.append(f'CONFIRMED removed={count}')
        self.clear_line();return count
    def undo_mask(self):
        if len(self.history)>1:self.history.pop();self.actions.append('undo confirmed removal')
        self.clear_line()


def preview(img,mask,candidate=None):
    rgb=np.asarray(img,dtype=np.uint8);out=rgb.copy()
    out[mask]=(rgb[mask].astype(np.float32)*.55+np.array([0,255,0],np.float32)*.45).astype(np.uint8)
    if candidate is not None:
        red=mask & candidate
        out[red]=(rgb[red].astype(np.float32)*.30+np.array([255,30,0],np.float32)*.70).astype(np.uint8)
    return Image.fromarray(out)


def save_results(dest,img,edit,work_size,face):
    before=edit.history[0];after=edit.mask
    save_png(dest,'1_BEFORE.png',img,before);save_png(dest,'2_AFTER.png',img,after)
    if edit.last_preview:
        with (dest/'3_PREVIEW.png').open('xb') as f:preview(img,*edit.last_preview).save(f,format='PNG')
    text='\n'.join(['Retouch Studio magnetic edge test 1.9.2',
        'Baseline RF-DETR/SAM2 at reduced resolution; mask enlarged to original photo.',
        'Live lasso samples cursor motion; edge path may differ from the real contour.',
        'No rectangle clips the photo or mask; only confirmed red polygon is subtracted.',
        f'Original photo={img.width}x{img.height}, baseline image={work_size}, face on baseline={face}',
        f'Final removed vs baseline={int((before & ~after).sum())}; added={int((after & ~before).sum())}',
        'Actions:']+['  '+x for x in edit.actions]+[
        '3_PREVIEW.png is the most recent preview, not necessarily applied.',
        'Original photo not modified. No retouch or plugin integration.'])+'\n'
    with (dest/'result.txt').open('x',encoding='utf-8') as f:f.write(text)
    print(text,flush=True)


class Editor:
    def __init__(self,root,img,edit):
        self.root=root;self.img=img;self.edit=edit;self.saved=False;self.busy=False
        self.tracing=False;self.last_motion=None;self.auto_fallbacks=0
        self.win=tk.Toplevel(root);self.win.title('Retouch Studio 1.9.2 — живе магнітне ласо')
        self.win.protocol('WM_DELETE_WINDOW',self.cancel)
        row=tk.Frame(self.win);row.pack(fill='x',padx=4,pady=3)
        tk.Button(row,text='Скасувати точку',command=self.undo_point).pack(side='left')
        tk.Button(row,text='Очистити контур',command=self.clear_line).pack(side='left',padx=3)
        tk.Button(row,text='Замкнути (Enter)',command=self.close_preview).pack(side='left',padx=3)
        tk.Button(row,text='Підтвердити прибирання',command=self.confirm).pack(side='left',padx=3)
        tk.Button(row,text='Скасувати прибирання',command=self.undo_mask).pack(side='left',padx=3)
        row2=tk.Frame(self.win);row2.pack(fill='x',padx=4)
        tk.Button(row2,text='Збільшити +',command=lambda:self.zoom(1.7)).pack(side='left')
        tk.Button(row2,text='Зменшити −',command=lambda:self.zoom(1/1.7)).pack(side='left')
        self.radius=tk.IntVar(value=45)
        tk.Label(row2,text='Ширина пошуку краю:').pack(side='left',padx=3)
        tk.Scale(row2,from_=10,to=150,orient='horizontal',variable=self.radius,length=140).pack(side='left')
        self.visible=tk.BooleanVar(value=True)
        tk.Checkbutton(row2,text='Показати маску',variable=self.visible,command=self.draw).pack(side='left',padx=4)
        tk.Button(row2,text='Зберегти результат',command=self.finish).pack(side='right',padx=4)
        self.text=tk.StringVar(value='Збільште фото, клацніть один раз і ведіть курсор по краю. Enter — замкнути.')
        tk.Label(self.win,textvariable=self.text,wraplength=850).pack(fill='x')
        area=tk.Frame(self.win);area.pack(fill='both',expand=True)
        max_w=max(200,root.winfo_screenwidth()-100);max_h=max(200,root.winfo_screenheight()-260)
        self.fit=min(1.0,max_w/img.width,max_h/img.height);self.scale=self.fit
        self.vw=max(1,round(img.width*self.fit));self.vh=max(1,round(img.height*self.fit))
        self.canvas=tk.Canvas(area,width=self.vw,height=self.vh,highlightthickness=0,bg='#222',cursor='crosshair')
        self.hbar=tk.Scrollbar(area,orient='horizontal',command=self.scroll_x);self.vbar=tk.Scrollbar(area,orient='vertical',command=self.scroll_y)
        self.canvas.configure(xscrollcommand=self.hbar.set,yscrollcommand=self.vbar.set)
        self.canvas.grid(row=0,column=0,sticky='nsew');self.vbar.grid(row=0,column=1,sticky='ns');self.hbar.grid(row=1,column=0,sticky='ew')
        area.grid_rowconfigure(0,weight=1);area.grid_columnconfigure(0,weight=1)
        self.canvas.bind('<Button-1>',self.click)
        self.win.bind('<Return>',self.enter)
        self.win.bind('<KP_Enter>',self.enter)
        self.win.bind('<BackSpace>',lambda _event:self.undo_point())
        self.win.bind('<Escape>',lambda _event:self.clear_line())
        self.win.bind('<space>',self.pause_trace)
        self.canvas.bind('<Motion>',self.show_guide)
        self.canvas.bind('<Leave>',self.leave_canvas)
        self.canvas.bind('<Configure>',lambda _event:self.draw())
        # Tk initially reports width=1 until geometry is laid out. Lay out first,
        # then draw the visible tile, and redraw whenever the viewport changes.
        self.win.deiconify();self.win.update_idletasks();self.set_region();self.draw()
        self.win.lift();self.win.attributes('-topmost',True);self.win.update_idletasks();self.win.focus_force();self.win.grab_set()
        root.wait_window(self.win)
    def set_region(self):
        self.dw=max(1,round(self.img.width*self.scale));self.dh=max(1,round(self.img.height*self.scale))
        self.canvas.configure(scrollregion=(0,0,self.dw,self.dh))
    def scroll_x(self,*args):self.pause_trace();self.canvas.xview(*args);self.draw()
    def scroll_y(self,*args):self.pause_trace();self.canvas.yview(*args);self.draw()
    def draw(self):
        # Only render the visible tile at high zoom, avoiding gigantic resized bitmaps.
        vx=max(0,self.canvas.canvasx(0));vy=max(0,self.canvas.canvasy(0))
        vw=max(1,self.canvas.winfo_width());vh=max(1,self.canvas.winfo_height())
        x0=max(0,int(vx/self.scale));y0=max(0,int(vy/self.scale))
        x1=min(self.img.width,math.ceil((vx+vw+2)/self.scale));y1=min(self.img.height,math.ceil((vy+vh+2)/self.scale))
        if x1<=x0 or y1<=y0:return
        crop=self.img.crop((x0,y0,x1,y1))
        if self.visible.get():
            mask=self.edit.mask[y0:y1,x0:x1]
            cand=self.edit.proposal[y0:y1,x0:x1] if self.edit.proposal is not None else None
            crop=preview(crop,mask,cand)
        size=(max(1,round((x1-x0)*self.scale)),max(1,round((y1-y0)*self.scale)))
        self.pic=ImageTk.PhotoImage(crop.resize(size,Image.Resampling.LANCZOS),master=self.win)
        self.canvas.delete('all');self.canvas.create_image(x0*self.scale,y0*self.scale,anchor='nw',image=self.pic)
        for segment in self.edit.segments+([self.edit.closing] if self.edit.closing else []):
            if len(segment)>1:
                coords=[v for x,y in segment for v in (x*self.scale,y*self.scale)]
                self.canvas.create_line(*coords,fill='#ffff00',width=2)
        for x,y in self.edit.points:
            sx=x*self.scale;sy=y*self.scale
            self.canvas.create_oval(sx-3,sy-3,sx+3,sy+3,fill='#ffff00',outline='#222222')
    def zoom(self,factor):
        was_tracing=self.tracing;self.pause_trace()
        cx=self.canvas.canvasx(self.canvas.winfo_width()/2)/self.dw;cy=self.canvas.canvasy(self.canvas.winfo_height()/2)/self.dh
        self.scale=max(self.fit,min(8.0,self.scale*factor));self.set_region()
        self.canvas.xview_moveto(max(0,cx-self.canvas.winfo_width()/(2*self.dw)));self.canvas.yview_moveto(max(0,cy-self.canvas.winfo_height()/(2*self.dh)))
        self.draw();self.text.set(f'Збільшення: {self.scale*100:.0f}% від оригіналу. '+('Ласо на паузі: клацніть біля кінця лінії.' if was_tracing else 'Смуги прокрутки переміщують фото.'))
    def _point(self,event):
        return (max(0,min(self.img.width-1,int(self.canvas.canvasx(event.x)/self.scale))),
                max(0,min(self.img.height-1,int(self.canvas.canvasy(event.y)/self.scale))))
    def leave_canvas(self,_event):
        self.canvas.delete('guide')
        if self.tracing:
            self.tracing=False;self.last_motion=None
            self.text.set('Ласо призупинено. Клацніть біля останньої точки, щоб продовжити; Enter — замкнути.')
    def pause_trace(self,_event=None):
        if self.tracing:
            self.tracing=False;self.last_motion=None;self.text.set('Ласо призупинено. Клацніть на останній точці, щоб продовжити.')
        return 'break'
    def auto_step(self,p):
        """Commit an automatically sampled short segment; no mouse click required."""
        if not self.edit.points:
            self.edit.points.append(p);return
        previous=self.edit.points[-1]
        if p==previous:return
        path,fallback=trace_edge(self.edit.edges,previous,p,self.radius.get(),max_nodes=7000)
        self.edit.points.append(p);self.edit.segments.append(path);self.edit.flags.append(fallback)
        self.edit.actions.append(f'auto_anchor={p} radius={int(self.radius.get())} fallback_straight={fallback}')
        self.auto_fallbacks+=int(fallback)
        if len(path)>1:
            coords=[v for x,y in path for v in (x*self.scale,y*self.scale)]
            self.canvas.create_line(*coords,fill='#ffff00',width=2)
    def show_guide(self,event):
        # The blue circle is just the edge-search guide. It never edits the mask.
        self.canvas.delete('guide')
        x=self.canvas.canvasx(event.x);y=self.canvas.canvasy(event.y);r=self.radius.get()*self.scale
        self.canvas.create_oval(x-r,y-r,x+r,y+r,outline='#00bfff',width=1,tags='guide')
        if not self.tracing or self.busy:return
        p=self._point(event)
        # Reject skipped pointer events rather than silently drawing a long shortcut.
        last=self.edit.points[-1]
        distance=math.hypot(p[0]-last[0],p[1]-last[1])*self.scale
        if distance>60:
            self.tracing=False;self.last_motion=None
            self.text.set('Курсор стрибнув: ласо на паузі. Клацніть біля кінця лінії й ведіть повільніше.')
            return
        self.last_motion=p
        # Sample in screen pixels, independent of zoom.
        if distance < 7:return
        try:
            self.auto_step(p)
            if self.auto_fallbacks:
                self.text.set('Ласо ведеться. Деякі ділянки прямі: ведіть повільніше і перевірте край. Enter — замкнути.')
            else:self.text.set('Ласо ведеться за курсором. Enter — замкнути; пробіл — пауза.')
        except Exception as e:
            self.tracing=False;print(traceback.format_exc(),flush=True)
            self.text.set('Пошук краю зупинено; маску не змінено.')
            messagebox.showerror('Помилка пошуку краю',str(e),parent=self.win)
    def click(self,event):
        if self.busy:return
        if self.edit.proposal is not None:
            messagebox.showinfo('Контур замкнено','Підтвердьте або очистіть червону область.',parent=self.win);return
        p=self._point(event)
        if self.edit.points and not self.tracing:
            last=self.edit.points[-1]
            if math.hypot(p[0]-last[0],p[1]-last[1])*self.scale>14:
                self.text.set('Для продовження клацніть ближче до кінця жовтої лінії.')
                return
        if self.edit.points and self.tracing:
            last=self.edit.points[-1]
            if math.hypot(p[0]-last[0],p[1]-last[1])*self.scale>60:
                self.pause_trace();self.text.set('Курсор стрибнув: клацніть біля кінця лінії.');return
        try:
            # A click starts or resumes tracing; further clicks are optional anchors.
            self.auto_step(p);self.tracing=True;self.last_motion=p;self.canvas.focus_set();self.draw()
            self.text.set('Ведіть курсор по краю без натискань. Enter — замкнути; пробіл — пауза.')
        except Exception as e:
            self.tracing=False;messagebox.showerror('Помилка',str(e),parent=self.win)
    def enter(self,_event=None):
        self.close_preview();return 'break'
    def undo_point(self):
        self.tracing=False;self.last_motion=None;self.edit.undo_point()
        self.auto_fallbacks=sum(self.edit.flags);self.draw()
        self.text.set('Останню точку скасовано. Клацніть біля кінця лінії, щоб продовжити.')
    def clear_line(self):
        self.tracing=False;self.last_motion=None;self.auto_fallbacks=0
        self.edit.clear_line();self.draw();self.text.set('Контур очищено; маску не змінено.')
    def close_preview(self):
        if self.busy:return
        if self.edit.proposal is not None:
            self.text.set('Контур уже замкнено. Перевірте червоне та підтвердьте або очистіть.')
            return
        if len(self.edit.points)>=3:
            end=self.last_motion if self.last_motion is not None else self.edit.points[-1]
            start=self.edit.points[0]
            if math.hypot(end[0]-start[0],end[1]-start[1])*self.scale>60:
                self.tracing=False;self.last_motion=None
                if not messagebox.askyesno('Довге замикання','Початок і кінець контуру далеко один від одного. Замикання може пройти не по потрібному краю. Продовжити та перевірити червоне?',parent=self.win):
                    self.text.set('Замикання скасовано. Клацніть біля кінця лінії та продовжте обведення.')
                    return
        self.busy=True;self.tracing=False;self.text.set('Замикаємо контур…');self.win.update_idletasks()
        try:
            # Include a final cursor position even if it was less than the sampling distance.
            if self.last_motion is not None and self.edit.points and self.last_motion!=self.edit.points[-1]:
                self.auto_step(self.last_motion)
            fallback=self.edit.close_preview(self.radius.get());self.visible.set(True);self.draw()
            affected=int((self.edit.mask & self.edit.proposal).sum());pct=100*affected/max(1,int(self.edit.mask.sum()))
            warning=' УВАГА: є прямий відрізок, перевірте контур.' if (fallback or any(self.edit.flags)) else ''
            self.text.set(f'Замкнуто. Червоне НЕ стерто: {affected} пікселів ({pct:.1f}%). Перевірте всю область.'+warning)
        except Exception as e:
            messagebox.showerror('Не вдалося замкнути',str(e),parent=self.win)
            self.text.set('Контур не замкнено. Клацніть біля кінця лінії, щоб продовжити; маску не змінено.')
        finally:self.busy=False
    def confirm(self):
        if self.edit.proposal is None:
            messagebox.showinfo('Немає області','Спочатку замкніть контур і перевірте червоне.',parent=self.win);return
        if not self.visible.get():
            self.visible.set(True);self.draw();messagebox.showinfo('Перевірте область','Маску показано. Перевірте червоне й натисніть підтвердження ще раз.',parent=self.win);return
        count=int((self.edit.mask & self.edit.proposal).sum());pct=100*count/max(1,int(self.edit.mask.sum()))
        if count==0:
            messagebox.showinfo('Немає чого прибрати','Усередині контуру немає зеленої маски. Нічого не змінено.',parent=self.win)
            return
        if messagebox.askyesno('Підтвердження',f'Прибрати ЧЕРВОНУ область ({pct:.1f}% маски)?\nПеревірте, чи там немає живота або потрібних частин.',parent=self.win):
            removed=self.edit.apply();self.auto_fallbacks=0;self.last_motion=None
            self.draw();self.text.set(f'ПІДТВЕРДЖЕНО: прибрано {removed} пікселів. Тепер натисніть «Зберегти результат».')
            print('CONFIRMED REMOVAL:',removed,'pixels',flush=True)
    def undo_mask(self):
        self.tracing=False;self.last_motion=None;self.auto_fallbacks=0;self.edit.undo_mask();self.draw();self.text.set('Останнє прибирання скасовано.')
    def finish(self):
        if self.tracing or (self.edit.points and self.edit.proposal is None):
            messagebox.showinfo('Контур не замкнено','Натисніть Enter, перевірте червоне та підтвердіть або очистіть контур.',parent=self.win);return
        if self.edit.proposal is not None and not messagebox.askyesno('Не підтверджено','Зберегти БЕЗ прибирання червоної області?',parent=self.win):return
        self.saved=True;self.win.destroy()
    def cancel(self):
        if messagebox.askyesno('Скасувати?','Закрити без збереження?',parent=self.win):self.win.destroy()


def main():
    root=tk.Tk();root.title('Retouch Studio — тест контуру 1.9.2');root.geometry('600x150');root.resizable(False,False)
    status=tk.StringVar(value='Крок 1: виберіть копію фото.')
    tk.Label(root,textvariable=status,wraplength=550,font=('Arial',12)).pack(expand=True,padx=15,pady=15)
    root.update();root.lift();root.attributes('-topmost',True);root.update();root.attributes('-topmost',False)
    dest=None
    try:
        print('STEP 1: Select a copy of the photo.',flush=True)
        photo=filedialog.askopenfilename(parent=root,title='КРОК 1: виберіть копію фото',filetypes=[('Фото','*.jpg *.jpeg *.png *.tif *.tiff'),('Усі файли','*.*')])
        if not photo:return 0
        status.set('Крок 2: виберіть папку результатів.');root.update()
        out=filedialog.askdirectory(parent=root,title='КРОК 2: виберіть папку для результатів')
        if not out:return 0
        work=load_image(photo);status.set('Крок 3: натисніть на обличчя однієї людини.');root.update()
        face=choose_point(root,work)
        if face is None:return 0
        dest=new_folder(out);print('Results:',dest,flush=True)
        status.set('Готуємо маску і фото на CPU. Зачекайте…');root.update()
        t=time.perf_counter();rf=session('rfdetr-seg-medium.onnx');(_,_,box),count=select_rf(rf,work,face);del rf
        sam=SAM2(work);base,score=sam.predict(face,box=box);del sam
        original=original_image(photo)
        base_img=Image.fromarray(base.astype(np.uint8)*255).resize(original.size,Image.Resampling.NEAREST)
        base_full=np.asarray(base_img)>0
        edit=Lasso(original,base_full)
        print(f'Initial mask {time.perf_counter()-t:.1f} sec; RF matches={count}, SAM score={score:.3f}',flush=True)
        status.set('Збільште фото, клацніть один раз і ведіть по краю. Enter замикає контур.');root.update()
        editor=Editor(root,original,edit)
        if not editor.saved:print('Cancelled: no results saved.',flush=True);return 0
        save_results(dest,original,edit,work.size,face)
        messagebox.showinfo('Збережено',f'Папка: {dest}\nНадішліть усі PNG і result.txt.',parent=root)
        return 0
    except Exception as e:
        error=traceback.format_exc();print(error,flush=True)
        if dest:
            try:
                with (dest/'result.txt').open('x',encoding='utf-8') as f:f.write('Retouch Studio 1.9.2 FAILED\n'+error)
            except OSError:pass
        messagebox.showerror('Помилка тесту',str(e)+'\nНадішліть result.txt або скриншот чорного вікна.',parent=root)
        return 1
    finally:root.destroy()


if __name__=='__main__':sys.exit(main())
