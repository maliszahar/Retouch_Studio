"""Skin Compare 1.0.0. Original/overlays in RAM; exports mask PNG + numeric report only."""
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import os
from pathlib import Path

from PIL import Image, ImageOps, ImageTk
from core import MODELS, VERSION, MODEL_ROOT, new_run, write_new_json, read_person_alpha
from runner import run_one


class App:
    def __init__(self, root):
        self.root = root; self.photo = None; self.alpha = None; self.original = None
        self.folder = None; self.results = {}; self.busy = False; self.closing = False
        self.cancelled = threading.Event(); self.messages = queue.Queue(); self.display = tk.StringVar(value='original')
        root.title('Retouch Skin Compare ' + VERSION + ' · окремий тест трьох моделей')
        root.geometry('1250x900'); root.minsize(850, 600)
        bar = ttk.Frame(root, padding=8); bar.pack(fill='x')
        self.photo_button = ttk.Button(bar, text='1 · Вибрати оригінальне фото', command=self.choose_photo); self.photo_button.pack(side='left')
        self.alpha_button = ttk.Button(bar, text='Маска людини · необов’язково', command=self.choose_alpha); self.alpha_button.pack(side='left', padx=5)
        self.clear_button = ttk.Button(bar, text='Без обмеження', command=self.clear_alpha); self.clear_button.pack(side='left')
        self.run_button = ttk.Button(bar, text='2 · Перевірити всі три', command=self.start); self.run_button.pack(side='left', padx=8)
        self.cancel_button = ttk.Button(bar, text='Зупинити', command=self.cancelled.set, state='disabled'); self.cancel_button.pack(side='left')
        self.status = tk.StringVar(value='Виберіть фото. Ваги мають бути завантажені через 2_DOWNLOAD_MODELS.bat.')
        ttk.Label(root, textvariable=self.status, padding=(8, 3), wraplength=1200).pack(fill='x')
        self.scope = tk.StringVar(value='Без маски людини: кожна модель аналізує весь кадр; людей між собою не розділяє.')
        ttk.Label(root, textvariable=self.scope, padding=(8, 3), wraplength=1200).pack(fill='x')
        tabs = ttk.Frame(root, padding=6); tabs.pack(fill='x')
        ttk.Radiobutton(tabs, text='Оригінал', variable=self.display, value='original', command=self.redraw).pack(side='left')
        for key, spec in MODELS.items():
            ttk.Radiobutton(tabs, text=spec['name'], variable=self.display, value=key, command=self.redraw).pack(side='left', padx=10)
        self.zoom = tk.DoubleVar(value=1)
        ttk.Label(tabs, text='Масштаб ×1–6; тягніть фото мишею').pack(side='left', padx=8)
        ttk.Scale(tabs, from_=1, to=6, variable=self.zoom, command=lambda _: self.redraw()).pack(side='left', fill='x', expand=True)
        self.mask_only = tk.BooleanVar(value=False)
        ttk.Checkbutton(tabs, text='Тільки маска', variable=self.mask_only, command=self.redraw).pack(side='right')
        self.canvas = tk.Canvas(root, background='#242424', highlightthickness=0); self.canvas.pack(fill='both', expand=True)
        self.canvas.bind('<Configure>', lambda e: self.redraw())
        self.canvas.bind('<ButtonPress-1>', lambda e: self.canvas.scan_mark(e.x, e.y))
        self.canvas.bind('<B1-Motion>', lambda e: self.canvas.scan_dragto(e.x, e.y, gain=1))
        self.details = tk.StringVar(value='Ретушування немає. Очі, брови й борода не захищені. Кращу модель автоматично не обираємо без еталона.')
        ttk.Label(root, textvariable=self.details, padding=8, wraplength=1200).pack(fill='x')
        ttk.Button(root, text='Відкрити папку масок і звіту', command=self.open_results).pack(pady=(0, 8))
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.after(100, self.poll)

    def choose_photo(self):
        if self.busy: return
        path = filedialog.askopenfilename(title='Оригінальне фото, не знімок блакитної маски', filetypes=[('Фото', '*.jpg *.jpeg *.png *.tif *.tiff')])
        if not path: return
        try:
            with Image.open(path) as image:
                if image.width*image.height > 40_000_000: raise ValueError('Ліміт цього тесту — 40 Мп.')
                rgb = ImageOps.exif_transpose(image).convert('RGB')
            self.photo, self.original, self.alpha = Path(path), rgb, None
            self.results = {}; self.display.set('original'); self.clear_alpha()
            self.status.set('Фото завантажено в пам’ять. Натисніть «Перевірити всі три».'); self.redraw()
        except Exception as error: messagebox.showerror('Не вдалося відкрити фото', str(error), parent=self.root)

    def choose_alpha(self):
        if self.busy or self.original is None: return
        path = filedialog.askopenfilename(title='Повнорозмірна alpha людини, не кольорове накладання', filetypes=[('Маска PNG', '*.png')])
        if not path: return
        try:
            read_person_alpha(path, self.original.size)
            self.alpha = Path(path)
            self.scope.set('Однакова область людини + 4% контексту для всіх трьох; результат обмежено її alpha.')
            self.results = {}; self.display.set('original'); self.redraw()
        except Exception as error: messagebox.showerror('Маска', str(error), parent=self.root)

    def clear_alpha(self):
        if self.busy: return
        self.alpha = None; self.results = {}; self.display.set('original')
        self.scope.set('Без маски людини: аналіз усього кадру. Це не перевірка розділення людей між собою.')
        self.redraw()

    def start(self):
        if self.busy or self.photo is None: return
        try: self.folder = new_run()
        except Exception as error:
            messagebox.showerror('Папка результатів', str(error), parent=self.root); return
        self.results = {}; self.busy = True; self.cancelled.clear()
        for button in (self.photo_button, self.alpha_button, self.clear_button, self.run_button): button.config(state='disabled')
        self.cancel_button.config(state='normal')
        photo, alpha, folder = self.photo, self.alpha, self.folder
        def task():
            results = []
            try:
                for key, spec in MODELS.items():
                    if self.cancelled.is_set(): break
                    self.messages.put(('status', spec['name'] + ' · завантаження/перевірка/інференс… Зачекайте.'))
                    try: result = run_one(key, photo, alpha, folder, self.cancelled)
                    except InterruptedError: break
                    except Exception as error: result = {'ok': False, 'model': key, 'error': type(error).__name__}
                    results.append(result); self.messages.put(('result', result))
            finally:
                for key in MODELS:
                    if not any(r['model'] == key for r in results):
                        results.append({'ok': False, 'model': key, 'status': 'not_run', 'error': 'Cancelled before completion'})
                report = {'version': VERSION, 'cancelled': self.cancelled.is_set(), 'models': results,
                    'scope': 'No accuracy measured; no source RGB or photo paths exported. Single run includes cold start.',
                    'person_alpha_used': bool(alpha), 'protection': 'Eyes/brows/beard not protected; no retouching'}
                try: write_new_json(folder / 'report.json', report)
                except Exception: self.messages.put(('status', 'Не вдалося записати звіт. Маски не видалено.'))
                self.messages.put(('finished', None))
        threading.Thread(target=task, daemon=True).start()

    def poll(self):
        try:
            while True:
                kind, value = self.messages.get_nowait()
                if kind == 'status': self.status.set(value)
                elif kind == 'result':
                    self.results[value['model']] = value
                    if value.get('ok'): self.display.set(value['model'])
                    self.redraw()
                elif kind == 'finished':
                    self.busy = False
                    for button in (self.photo_button, self.alpha_button, self.clear_button, self.run_button): button.config(state='normal')
                    self.cancel_button.config(state='disabled')
                    good = sum(bool(r.get('ok')) for r in self.results.values())
                    self.status.set(('Зупинено. ' if self.cancelled.is_set() else 'Завершено. ') + str(good) + '/3 моделей виконано. Перемикайте назви для порівняння; помилки є у report.json.')
        except queue.Empty: pass
        if self.closing and not self.busy: self.root.destroy(); return
        self.root.after(100, self.poll)

    def redraw(self):
        if self.original is None: return
        key = self.display.get(); result = self.results.get(key)
        image = self.original.copy()
        image.thumbnail((max(1, round((self.canvas.winfo_width()-12)*self.zoom.get())), max(1, round((self.canvas.winfo_height()-12)*self.zoom.get()))), Image.Resampling.LANCZOS)
        if result and result.get('ok'):
            path = self.folder / (key + '.png')
            with Image.open(path) as mask: alpha = mask.convert('L').resize(image.size, Image.Resampling.BILINEAR)
            if self.mask_only.get(): image = alpha.convert('RGB')
            else:
                tint = Image.new('RGBA', image.size, (0, 200, 255, 0)); tint.putalpha(alpha.point(lambda x: round(x*.42)))
                image = Image.alpha_composite(image.convert('RGBA'), tint)
            self.details.set(MODELS[key]['name'] + ' · інференс ' + str(result['inference_ms']) + ' мс · пік VRAM allocated/reserved '
                + str(result['peak_allocated_mib']) + '/' + str(result['peak_reserved_mib']) + ' MiB. Очі/брови/борода не захищені; це не оцінка точності.')
        elif result:
            self.details.set(MODELS[key]['name'] + ' · ПОМИЛКА: ' + result.get('error', 'Немає результату'))
        elif key != 'original': self.details.set('Ця модель ще не виконана. Зараз показано оригінал, не її результат.')
        else: self.details.set('Оригінал без змін. Маски та числовий звіт зберігаються окремо; фото не копіюється.')
        self.tk_image = ImageTk.PhotoImage(image)
        self.canvas.delete('all')
        width = max(self.canvas.winfo_width(), image.width); height = max(self.canvas.winfo_height(), image.height)
        self.canvas.config(scrollregion=(0, 0, width, height))
        self.canvas.create_image(width/2, height/2, image=self.tk_image)

    def open_results(self):
        if self.folder and self.folder.is_dir(): os.startfile(str(self.folder))

    def close(self):
        self.closing = True
        if self.busy:
            self.cancelled.set(); self.status.set('Зупиняю поточний процес моделі…')
        else: self.root.destroy()


if __name__ == '__main__':
    root = tk.Tk()
    App(root)
    root.mainloop()
