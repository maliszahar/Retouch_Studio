# -*- coding: utf-8 -*-
"""2.0.0: choose up to two square detail crops BEFORE seeing model output."""
import tkinter as tk
from PIL import Image, ImageTk

CROP_SIZE=800


def crop_box(center, size, side=CROP_SIZE):
    width,height=size
    if width<=0 or height<=0 or side<=0:raise ValueError('Invalid size')
    cw,ch=min(side,width),min(side,height)
    x=max(0,min(width-1,int(center[0])));y=max(0,min(height-1,int(center[1])))
    left=max(0,min(width-cw,x-cw//2));top=max(0,min(height-ch,y-ch//2))
    return left,top,left+cw,top+ch


def image_point(u,v,display_size,image_size):
    dw,dh=display_size;w,h=image_size
    if dw<=0 or dh<=0 or w<=0 or h<=0:raise ValueError('Invalid dimensions')
    return min(w-1,max(0,int(u*w/dw))),min(h-1,max(0,int(v*h/dh)))


def select_regions(root,image):
    """Returns None on close (cancel) or a list of up to two boxes in image coords."""
    w,h=image.size
    s=min(1.0,max(200,root.winfo_screenwidth()-100)/w,max(150,root.winfo_screenheight()-260)/h)
    dw,dh=max(1,round(w*s)),max(1,round(h*s))
    win=tk.Toplevel(root);win.title('2.0.0 — виберіть ділянки для детального тесту')
    tk.Label(win,text='До запуску моделей клацніть 1–2 ділянки: наприклад, пальці та край волосся.\nКвадрат: до 800×800 пікселів оригіналу. Можна пропустити.',justify='center',font=('Segoe UI',10)).pack(padx=8,pady=5)
    canvas=tk.Canvas(win,width=dw,height=dh,highlightthickness=0);canvas.pack()
    photo=ImageTk.PhotoImage(image.resize((dw,dh),Image.Resampling.LANCZOS),master=win)
    canvas.create_image(0,0,anchor='nw',image=photo)
    choices=[];items=[];result=[None]
    state=tk.StringVar(value='Вибрано ділянок: 0 з 2')
    tk.Label(win,textvariable=state).pack()
    def click(e):
        if len(choices)>=2:return
        xy=image_point(e.x,e.y,(dw,dh),(w,h));box=crop_box(xy,(w,h))
        choices.append(box)
        x0,y0,x1,y1=box
        items.append(canvas.create_rectangle(x0*dw/w,y0*dh/h,x1*dw/w,y1*dh/h,outline='#ff0000',width=2))
        state.set(f'Вибрано ділянок: {len(choices)} з 2')
    def undo():
        if choices: choices.pop();canvas.delete(items.pop())
        state.set(f'Вибрано ділянок: {len(choices)} з 2')
    def finish():result[0]=list(choices);win.destroy()
    def cancel():win.destroy()
    buttons=tk.Frame(win);buttons.pack(pady=6)
    tk.Button(buttons,text='Прибрати останню',command=undo).pack(side='left',padx=4)
    tk.Button(buttons,text='Далі (або пропустити)',command=finish).pack(side='left',padx=4)
    tk.Button(buttons,text='Скасувати тест',command=cancel).pack(side='left',padx=4)
    canvas.bind('<Button-1>',click);win.protocol('WM_DELETE_WINDOW',cancel)
    # Do not make the window transient to a withdrawn root on Windows.
    win.deiconify();win.lift();win.attributes('-topmost',True);win.update_idletasks();win.focus_force();win.attributes('-topmost',False)
    win.grab_set();root.wait_window(win)
    return result[0]
