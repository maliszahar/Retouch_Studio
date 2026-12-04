"""SAM31 Safe Test 1.0.1 — local Windows/Tk launcher. Inference is a killable child."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk
from safe_core import DEFAULT_CHECKPOINT, ROOT, VERSION, load_photo, new_run, sha256, validate_prompts, write_json


class App:
    def __init__(self, root):
        self.root = root
        root.title(f"SAM 3.1 — окремий безпечний тест {VERSION}")
        root.geometry("1100x900")
        self.photo = None
        self.photo_hash = None
        self.image = None
        self.display_image = None
        self.process = None
        self.last_out = None
        self.current_out = None
        self.points = {"1": [], "2": [], "roi": None}
        self.scale = .5
        self.roi_mode = False
        self.roi_start = None
        self.stopped_reason = None
        self.checkpoint = tk.StringVar(value=DEFAULT_CHECKPOINT)
        self.status = tk.StringVar(value="1. Виберіть фото. Оригінал не перезаписується. Native Windows — експериментальний шлях.")
        self.target = tk.StringVar(value="1 — мама (позначаєте ви)")
        self.view = tk.StringVar(value="Фото")
        self.max_side = tk.StringVar(value="2048")
        top = ttk.Frame(root, padding=7); top.pack(fill="x")
        ttk.Label(top, text="Модель .pt:").pack(side="left")
        ttk.Entry(top, textvariable=self.checkpoint).pack(side="left", fill="x", expand=True)
        ttk.Button(top, text="Обрати модель", command=self.choose_model).pack(side="left")
        actions = ttk.Frame(root, padding=7); actions.pack(fill="x")
        ttk.Button(actions, text="Вибрати фото", command=self.choose_photo).pack(side="left")
        ttk.Label(actions, text="Довга сторона копії:").pack(side="left", padx=5)
        ttk.Combobox(actions, textvariable=self.max_side, values=["1600", "2048", "3072"], width=6, state="readonly").pack(side="left")
        ttk.Button(actions, text="Діагностика GPU + SHA", command=lambda:self.launch("diagnose")).pack(side="left", padx=5)
        self.auto_button = ttk.Button(actions, text="1 · Авто: загальна маска людей", command=lambda:self.launch("auto")); self.auto_button.pack(side="left")
        ttk.Button(actions, text="Зупинити тест", command=self.cancel).pack(side="left", padx=5)
        modes = ttk.Frame(root, padding=7); modes.pack(fill="x")
        view = ttk.Combobox(modes, textvariable=self.view, values=["Фото", "Загальна маска", "Окремі люди"], state="readonly", width=20)
        view.pack(side="left"); view.bind("<<ComboboxSelected>>", lambda e:self.select_view())
        ttk.Button(modes, text="2 · Показати окремих людей", command=self.show_instances).pack(side="left", padx=5)
        ttk.Button(modes, text="−", command=lambda:self.zoom(.8)).pack(side="left")
        ttk.Button(modes, text="+", command=lambda:self.zoom(1.25)).pack(side="left")
        ttk.Button(modes, text="Вмістити", command=self.fit).pack(side="left", padx=4)
        ttk.Button(modes, text="Папка результату", command=self.open_results).pack(side="right")
        controls = ttk.Frame(root, padding=7); controls.pack(fill="x")
        ttk.Combobox(controls, textvariable=self.target, state="readonly", width=29,
                     values=["1 — мама (позначаєте ви)", "2 — дитина (позначаєте ви)"]).pack(side="left")
        ttk.Button(controls, text="Прибрати останню точку", command=self.undo).pack(side="left", padx=5)
        ttk.Button(controls, text="Очистити точки", command=self.clear_points).pack(side="left")
        ttk.Button(controls, text="Виділити ділянку рук рамкою", command=self.roi_on).pack(side="left", padx=5)
        ttk.Button(controls, text="3 · Перевірити за точками", command=lambda:self.launch("refine")).pack(side="left")
        ttk.Label(root, text="Ліва кнопка: + своя ділянка; права: − чужа. Оберіть людину перед кліком. Додайте + на тіло й свою руку, − на чужу руку.\nРамка рук лише зберігає збільшені фрагменти; вона не підказка моделі. Авто-ID не означають маму/дитину. Маски потребують огляду.", wraplength=1050).pack(fill="x", padx=8)
        area = ttk.Frame(root); area.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(area, background="#202020", highlightthickness=0)
        vertical = ttk.Scrollbar(area, orient="vertical", command=self.canvas.yview)
        horizontal = ttk.Scrollbar(area, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(xscrollcommand=horizontal.set, yscrollcommand=vertical.set)
        self.canvas.grid(row=0, column=0, sticky="nsew"); vertical.grid(row=0, column=1, sticky="ns"); horizontal.grid(row=1, column=0, sticky="ew")
        area.rowconfigure(0, weight=1); area.columnconfigure(0, weight=1)
        self.canvas.bind("<ButtonPress-1>", self.left_down)
        self.canvas.bind("<B1-Motion>", self.drag_roi)
        self.canvas.bind("<ButtonRelease-1>", self.end_roi)
        self.canvas.bind("<Button-3>", lambda e:self.add_point(e, 0))
        ttk.Label(root, textvariable=self.status, wraplength=1080, padding=8).pack(fill="x")
        root.protocol("WM_DELETE_WINDOW", self.close)

    def choose_model(self):
        if self.process: return
        name = filedialog.askopenfilename(title="Локальний SAM 3.1 Multiplex", filetypes=[("PyTorch checkpoint", "*.pt")])
        if name: self.checkpoint.set(name)

    def choose_photo(self):
        if self.process: return
        name = filedialog.askopenfilename(title="Фото мами з дитиною — лише читання", filetypes=[("Фото", "*.jpg *.jpeg *.png *.tif *.tiff *.webp *.bmp")])
        if not name: return
        try:
            digest = sha256(name)
            image = load_photo(name, int(self.max_side.get()))
            if sha256(name) != digest: raise ValueError("Фото змінилося під час читання.")
            self.photo, self.photo_hash, self.image = name, digest, image
            self.display_image = image
            self.points = {"1": [], "2": [], "roi": None}
            self.last_out = None
            self.view.set("Фото"); self.fit()
            self.status.set("Фото прочитано. Можна зробити авто-тест або додати точки й рамку рук. Це зменшена копія, не редагування оригіналу.")
        except Exception as error: messagebox.showerror("Не вдалося прочитати фото", str(error))

    def fit(self):
        if self.image:
            self.root.update_idletasks()
            self.scale = min(max(200, self.canvas.winfo_width())/self.image.width,
                             max(200, self.canvas.winfo_height())/self.image.height, 1)
            self.draw()

    def zoom(self, factor):
        self.scale = max(.1, min(4, self.scale*factor)); self.draw()

    def draw(self):
        if self.display_image is None: return
        w, h = max(1, round(self.display_image.width*self.scale)), max(1, round(self.display_image.height*self.scale))
        self.bitmap = ImageTk.PhotoImage(self.display_image.resize((w, h), Image.Resampling.LANCZOS))
        self.canvas.delete("all"); self.canvas.create_image(0, 0, image=self.bitmap, anchor="nw")
        self.canvas.configure(scrollregion=(0, 0, w, h))
        self.render_size = (w, h)
        for key in ("1", "2"):
            color = "#40ec91" if key == "1" else "#ff75b2"
            for x, y, label in self.points[key]:
                x, y = x*w, y*h
                self.canvas.create_oval(x-5, y-5, x+5, y+5, outline=color, width=2)
                self.canvas.create_text(x+12, y-8, text=f"{key}{'+' if label else '−'}", fill=color)
        if self.points["roi"]:
            l,t,r,b = self.points["roi"]
            self.canvas.create_rectangle(l*w,t*h,r*w,b*h,outline="#ffe76a",width=2)

    def point(self, event):
        if self.image is None or self.process: return None
        w,h = self.render_size
        x,y = self.canvas.canvasx(event.x)/w, self.canvas.canvasy(event.y)/h
        return [x,y] if 0 <= x <= 1 and 0 <= y <= 1 else None

    def add_point(self, event, label):
        point = self.point(event)
        if point is None or self.roi_mode: return
        key = self.target.get()[0]
        if len(self.points[key]) >= 64:
            messagebox.showwarning("Ліміт", "Не більше 64 точок на людину."); return
        self.points[key].append(point+[label]); self.draw()

    def left_down(self, event):
        if self.roi_mode: self.roi_start = self.point(event)
        else: self.add_point(event, 1)

    def drag_roi(self, event):
        end = self.point(event)
        if self.roi_mode and self.roi_start and end:
            x,y = self.roi_start; r,b = end
            if abs(r-x) > .002 and abs(b-y) > .002:
                self.points['roi'] = [min(x,r),min(y,b),max(x,r),max(y,b)]; self.draw()

    def end_roi(self, event):
        if self.roi_mode and self.roi_start:
            self.drag_roi(event); self.roi_start=None; self.roi_mode=False

    def roi_on(self):
        if self.process: return
        self.roi_mode=True; self.status.set("Обведіть місце дотику рук лівою кнопкою. Для огляду деталей збільшіть фото кнопкою +.")

    def undo(self):
        if self.process: return
        key=self.target.get()[0]
        if self.points[key]: self.points[key].pop(); self.draw()

    def clear_points(self):
        if self.process: return
        self.points={"1":[],"2":[],"roi":None}; self.draw()

    def show_instances(self):
        self.view.set("Окремі люди"); self.select_view()

    def select_view(self):
        if self.image is None: return
        names={"Загальна маска":"general_overlay.png", "Окремі люди":"instances_overlay.png"}
        if self.view.get() == "Фото": self.display_image=self.image
        elif self.last_out and (self.last_out/'masks'/names[self.view.get()]).is_file():
            with Image.open(self.last_out/'masks'/names[self.view.get()]) as src: self.display_image=src.copy()
        else:
            self.view.set("Фото"); self.display_image=self.image
            self.status.set("Спершу виконайте тест. Немає результату, який можна показати.")
        self.draw()

    def launch(self, mode):
        if self.process: return
        try:
            if mode != "diagnose" and not self.photo: raise ValueError("Оберіть фото.")
            if mode == "refine": validate_prompts(self.points)
            out = new_run()
            job={"mode":mode, "checkpoint":self.checkpoint.get().strip().strip('"'),
                 "photo":self.photo, "photo_sha256":self.photo_hash, "max_side":int(self.max_side.get()),
                 "prompts":copy.deepcopy(self.points), "roi":self.points['roi']}
            write_json(out/'job.json',job)
            with (out/'run.log').open('wb') as log:
                self.process=subprocess.Popen([sys.executable,'-u',str(ROOT/'backend.py'),'--job',str(out/'job.json')],
                    cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            self.current_out=out; self.started=time.monotonic(); self.mode=mode; self.stopped_reason=None
            self.status.set("Тест почався. Показую реальну фазу, не вигаданий відсоток…")
            self.root.after(250,self.poll)
        except Exception as error: messagebox.showerror("Не вдалося почати",str(error))

    def poll(self):
        if not self.process: return
        code=self.process.poll()
        try:
            value=json.loads((self.current_out/'status.json').read_text(encoding='utf-8'))
            self.status.set(value['phase']+f" · {int(time.monotonic()-self.started)} с")
        except (OSError,ValueError,KeyError): pass
        if code is None:
            limit=300 if self.mode=='diagnose' else 900
            if time.monotonic()-self.started > limit or (self.current_out/'run.log').stat().st_size > 16*1024*1024:
                self.stop_owned_process("Перевищено 5/15 хв або 16 МіБ журналу; перевірте журнал і ресурси.")
            self.root.after(250,self.poll); return
        self.process=None
        write_json(self.current_out/'launcher_status.json',{'returncode':code,'reason':self.stopped_reason})
        try: report=json.loads((self.current_out/'report.json').read_text(encoding='utf-8'))
        except (OSError,ValueError): report={}
        if code != 0 or report.get('status') != 'completed_not_quality_verified':
            message=report.get('error') or self.stopped_reason or "Процес завершився без звіту. Дивіться run.log (можливі OOM/DLL/Triton)."
            self.status.set(message+f" Результат: {self.current_out}")
            messagebox.showerror("Тест не пройшов",message+f"\n\n{self.current_out}")
        elif self.mode=='diagnose':
            self.status.set(f"Діагностика виконана; це ще не SAM inference. Звіт: {self.current_out}")
        else:
            self.last_out=self.current_out
            with Image.open(self.last_out/'input_copy.png') as image: self.image=image.copy()
            self.view.set('Загальна маска' if self.mode=='auto' else 'Окремі люди'); self.select_view()
            count=report.get('result',{}).get('count',0)
            self.status.set(f"Повернуто об'єктів: {count}. Це не підтвердження правильності рук. Результат: {self.last_out}")

    def stop_owned_process(self, reason):
        if self.process and self.process.poll() is None:
            self.stopped_reason=reason
            try:
                self.process.terminate(); self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill(); self.process.wait(timeout=3)
            except OSError: pass

    def cancel(self):
        self.stop_owned_process("Скасовано користувачем; часткові результати/журнал збережено.")

    def open_results(self):
        path=self.current_out or ROOT/'results'; path.mkdir(parents=True,exist_ok=True)
        if os.name=='nt': os.startfile(str(path))
        else: messagebox.showinfo("Результат",str(path))

    def close(self):
        if self.process and not messagebox.askyesno("Зупинити тест?","Зупинити тільки дочірній процес цього тесту й закрити вікно?"): return
        self.cancel(); self.root.destroy()


if __name__=='__main__':
    root=tk.Tk(); App(root); root.mainloop()
