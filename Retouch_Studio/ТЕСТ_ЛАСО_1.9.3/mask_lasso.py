# -*- coding: utf-8 -*-
"""
mask_lasso.py — окреме вікно для ручного виправлення маски людини «магнітним ласо».

Запуск:  python mask_lasso.py                       (вікна вибору фото і маски)
         python mask_lasso.py --photo фото.jpg --mask маска_мами.png

Як працює (коротко):
  1. Клік на краю руки (один раз).
  2. Ведіть курсор, кнопку НЕ тримати — лінія сама лягає на найближчий край у межах кола-коридору.
     Стабільні шматки лінії закріплюються самі (жовті), живий хвіст — малиновий.
  3. Enter — замкнути контур. ЧЕРВОНИМ показано, що буде прибрано з маски. Маска ще НЕ змінена.
  4. Y (або кнопка «Підтвердити») — тільки тепер маска змінюється, і тільки всередині контуру.

Фото НЕ змінюється і НЕ записується на диск. Вихідна маска НЕ перезаписується:
результат зберігається поруч як <назва>_fixed.png + <назва>_fixed.png.session.json (журнал контурів).

by malysh
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from lasso_core import (MODE_REMOVE, MODE_RESTORE, LassoSession, MaskDoc, RenderOptions, Settings, Viewport,
                        build_pyramid, load_mask, load_photo, read_mask_size, render, save_result)
from livewire import EdgeField, EdgeParams

APP_VERSION = "1.9.3"
APP_TITLE = f"Retouch Studio {APP_VERSION} · Ласо для маски · by malysh"

# Українська розкладка на Linux/Mac (на Windows клавіші визначаємо за кодом — розкладка не важлива)
CYR = {"н": "y", "у": "e", "к": "r", "в": "d", "ь": "m", "ф": "a", "щ": "o", "р": "h", "я": "z", "і": "s", "ы": "s",
       "х": "bracketleft", "ї": "bracketright", "ъ": "bracketright"}
# Linux/Mac: назви клавіш української розкладки (для Ctrl+…)
CYR_KEYSYM = {"Cyrillic_ya": "z", "Cyrillic_en": "y", "Cyrillic_i": "s", "Ukrainian_i": "s", "Cyrillic_yeru": "s",
              "Cyrillic_ka": "r", "Cyrillic_u": "e"}
WIN_VK = {219: "bracketleft", 221: "bracketright", 189: "minus", 187: "equal", 107: "plus", 109: "minus"}

HELP = """ЯК ПРИБРАТИ РУКУ ДИТИНИ З МАСКИ МАМИ

1. Збільште фото колесом миші (400–800 % біля пальців).
   Зсув: права або середня кнопка миші, або Пробіл + рух (під час обведення ставить паузу).
2. Один раз КЛАЦНІТЬ на краю руки дитини.
3. Ведіть курсор уздовж краю, кнопку НЕ тримайте.
   • Біле коло = «ширина пошуку краю». Лінія шукає край ТІЛЬКИ всередині кола.
     Біля сусіднього пальця зменшіть коло клавішею [ або збільште фото.
   • Жовте = вже закріплено. Малинове = живий хвіст, ще може змінитись.
   • Клік — поставити точку вручну (у складних місцях: кути, перетини пальців).
   • Ctrl (тримати) — пряма лінія без магніту, для місць, де краю НЕ ВИДНО.
   • Backspace — прибрати останній відрізок (можна кілька разів).
4. Ділянки, де рука виходить ЗА маску мами, обводьте як завгодно грубо:
   змінюється тільки те, що є в масці. Точність потрібна лише на межі «рука / живіт».
5. Enter — замкнути контур. ЧЕРВОНЕ = що буде прибрано з маски.
   Маска ще НЕ змінена.
6. Y — підтвердити.   E — повернутись і підправити контур.   Esc — скасувати.
   ПАУЗА: якщо курсор вийшов за вікно, різко стрибнув або фото зсунули — ласо стає на паузу.
   Жовта (закріплена) частина лишається. Клацніть біля КІНЦЯ жовтої лінії (помаранчеве коло),
   щоб вести далі. Колесо миші (збільшення) паузи не викликає — точка під курсором не зсувається.
7. Ctrl+Z / Ctrl+Y — скасувати / повторити зміну маски.
   R — повернути останній контур (наприклад, після Ctrl+Z підправити і застосувати знову).
8. D — режим «Повернути з початкової маски» (зелене): якщо випадково зрізали живіт,
   обведіть це місце — повернеться саме те, що дала модель, нічого «нового».
9. Ctrl+S — зберегти. Початкова маска НЕ перезаписується (_fixed.png поруч).

Інші клавіші: 0 — усе фото, 1/2/4/8 — 100/200/400/800 %, M — магніт вкл/викл,
A — авто-точки вкл/викл, O — вигляд маски (контур / заливка / сховати).

ЧЕСНО ПРО ОБМЕЖЕННЯ: там, де між рукою і животом немає видимої межі (одна тінь, однаковий тон),
жоден алгоритм не знає, де край. Магніт тоді просто йде за мишею. У таких місцях ставте точки
кліками або ведіть з Ctrl, і обов'язково дивіться на червоне перед Y."""


class App:
    def __init__(self, root: tk.Tk, photo_path: str, mask_path: str, exif: str = "auto"):
        self.root = root
        self.photo_path, self.mask_path = photo_path, mask_path
        t0 = time.perf_counter()
        msize = read_mask_size(mask_path)
        rgb, rot_note = load_photo(photo_path, exif=exif, mask_size=msize)
        try:
            mask, mask_note = load_mask(mask_path)
        except ValueError as e:
            messagebox.showerror(APP_TITLE, str(e))
            raise SystemExit(2)
        if mask.shape != rgb.shape[:2]:
            messagebox.showerror(APP_TITLE,
                                 f"Розмір маски {mask.shape[1]}×{mask.shape[0]} не збігається з фото "
                                 f"{rgb.shape[1]}×{rgb.shape[0]} ({rot_note}).\n\n"
                                 "Маска має бути в повній роздільності того ж фото. Інструмент НЕ масштабує маску "
                                 "автоматично, бо це змінило б усю маску.\nСпробуйте запуск з --exif off або --exif on.")
            raise SystemExit(2)
        self.settings = Settings()
        self.field = EdgeField(rgb, self.settings.edge)
        self.doc = MaskDoc(mask)
        self.sess = LassoSession(self.field, self.doc, self.settings)
        self.photo_pyr = build_pyramid(rgb)
        self.mask_pyr = build_pyramid(self.doc.cur)
        self.mask_version = self.doc.version
        self.opt = RenderOptions()
        self.load_note = (f"Фото {rgb.shape[1]}×{rgb.shape[0]} ({rot_note}); маска: {mask_note}; "
                          f"завантажено за {time.perf_counter() - t0:.1f} с")
        print(self.load_note)

        self._pending = False
        self._move = None          # (u, v, ctrl) — останній рух, обробляється один раз на кадр
        self._pan_from = None
        self._space = False
        self._ctrl = False
        self._mouse = (0, 0)
        self.tkimg = None
        self._build_ui()
        self.vp = Viewport(self.doc.w, self.doc.h, 1200, 800)
        self.root.after(50, self._first_fit)

    # ───────────── інтерфейс ─────────────
    def _build_ui(self):
        r = self.root
        r.title(f"{APP_TITLE} — {os.path.basename(self.photo_path)}")
        r.geometry("1500x950")
        r.minsize(900, 600)
        style = ttk.Style()
        try:
            style.theme_use("vista" if sys.platform == "win32" else "clam")
        except tk.TclError:
            pass

        main = ttk.Frame(r)
        main.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(main, bg="#2d2d2d", highlightthickness=0, cursor="tcross")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.img_id = self.canvas.create_image(0, 0, anchor="nw")

        panel = ttk.Frame(main, padding=8, width=320)
        panel.pack(side="right", fill="y")
        panel.pack_propagate(False)

        def btn(text, cmd):
            b = ttk.Button(panel, text=text, command=lambda: (cmd(), self.canvas.focus_set(), self.redraw()), takefocus=0)
            b.pack(fill="x", pady=1)
            return b

        ttk.Label(panel, text="Контур", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        btn("Замкнути контур  (Enter)", self.sess.close)
        self.btn_ok = btn("✔ ПІДТВЕРДИТИ зміну маски  (Y)", self.sess.confirm)
        btn("Редагувати контур  (E)", self.sess.reopen)
        btn("✖ Скасувати контур  (Esc)", self.sess.cancel)
        btn("Останній контур ще раз  (R)", self.sess.restore_last)
        ttk.Separator(panel).pack(fill="x", pady=6)
        ttk.Label(panel, text="Маска", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        btn("↶ Скасувати зміну  (Ctrl+Z)", self.sess.undo)
        btn("↷ Повторити зміну  (Ctrl+Y)", self.sess.redo)
        btn("Зберегти маску  (Ctrl+S)", self.save)

        self.mode_var = tk.StringVar(value=MODE_REMOVE)
        ttk.Label(panel, text="Режим (D):").pack(anchor="w", pady=(6, 0))
        for val, txt in ((MODE_REMOVE, "Прибрати з маски (червоне)"), (MODE_RESTORE, "Повернути з початкової маски (зелене)")):
            ttk.Radiobutton(panel, text=txt, value=val, variable=self.mode_var, command=self._on_mode, takefocus=0).pack(anchor="w")

        ttk.Separator(panel).pack(fill="x", pady=6)
        ttk.Label(panel, text="Пошук краю", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        s = self.settings
        self.w_width = self._slider(panel, "Ширина пошуку краю, пікс. екрана  ([ / ])", 3, 60, s.width_screen, 1,
                                    lambda v: setattr(s, "width_screen", v))
        self.w_trail = self._slider(panel, "Тяжіння до руху миші (0 = тільки край)", 0, 3, s.trail_weight, 0.1,
                                    lambda v: setattr(s, "trail_weight", v))
        self.w_sigma = self._slider(panel, "Ігнорувати пори шкіри (розмиття)", 0.5, 4, s.edge.sigma, 0.1,
                                    self._on_edge_param, on_release=True)
        self.w_contrast = self._slider(panel, "Мінімальний контраст краю", 0.5, 12, s.edge.min_contrast, 0.5,
                                       self._on_edge_param, on_release=True)
        self.w_feather = self._slider(panel, "М'якість краю маски (всередину), пікс.", 0, 4, s.feather_px, 0.5,
                                      self._on_feather, on_release=True)
        self.magnet_var = tk.BooleanVar(value=s.magnet)
        self.auto_var = tk.BooleanVar(value=s.auto_anchor)
        self.corr_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(panel, text="Магніт (M)", variable=self.magnet_var, command=self._on_checks, takefocus=0).pack(anchor="w")
        ttk.Checkbutton(panel, text="Авто-точки (A)", variable=self.auto_var, command=self._on_checks, takefocus=0).pack(anchor="w")
        ttk.Checkbutton(panel, text="Показувати коло пошуку", variable=self.corr_var, command=self._on_checks, takefocus=0).pack(anchor="w")
        self.disp_var = tk.StringVar(value=self.opt.mask_display)
        ttk.Label(panel, text="Маску показувати (O):").pack(anchor="w", pady=(6, 0))
        row = ttk.Frame(panel)
        row.pack(anchor="w")
        for val, txt in (("outline", "контуром"), ("tint", "заливкою"), ("none", "сховати")):
            ttk.Radiobutton(row, text=txt, value=val, variable=self.disp_var, command=self._on_checks, takefocus=0).pack(side="left")
        ttk.Separator(panel).pack(fill="x", pady=6)
        btn("Довідка  (F1)", self.show_help)

        bottom = ttk.Frame(r, padding=(8, 2))
        bottom.pack(side="bottom", fill="x", before=main)
        self.msg = tk.Label(bottom, text="", anchor="w", font=("Segoe UI", 11, "bold"), fg="#1b5e20")
        self.msg.pack(fill="x")
        self.status = ttk.Label(bottom, text="", anchor="w")
        self.status.pack(fill="x")

        c = self.canvas
        c.bind("<Configure>", self._on_configure)
        c.bind("<Enter>", lambda e: c.focus_set())
        c.bind("<Leave>", lambda e: (self.sess.pause("курсор вийшов за межі фото/вікна"), self.redraw()))
        c.bind("<Motion>", self._on_motion)
        c.bind("<B1-Motion>", self._on_motion)        # якщо все ж тримають кнопку — працює так само
        c.bind("<ButtonPress-1>", self._on_click)
        c.bind("<Double-Button-1>", lambda e: (self.sess.close(), self.redraw()))
        for b in ("2", "3"):
            c.bind(f"<ButtonPress-{b}>", self._pan_start)
            c.bind(f"<B{b}-Motion>", self._pan_move)
            c.bind(f"<ButtonRelease-{b}>", lambda e: setattr(self, "_pan_from", None))
        c.bind("<MouseWheel>", self._on_wheel)
        c.bind("<Button-4>", lambda e: self._zoom(e.x, e.y, 1.25))
        c.bind("<Button-5>", lambda e: self._zoom(e.x, e.y, 0.8))
        r.bind("<KeyPress>", self._on_key)
        r.bind("<KeyRelease>", self._on_key_release)
        r.protocol("WM_DELETE_WINDOW", self.quit)

    def _slider(self, parent, label, lo, hi, val, step, setter, on_release=False):
        ttk.Label(parent, text=label).pack(anchor="w", pady=(4, 0))
        row = ttk.Frame(parent)
        row.pack(fill="x")
        var = tk.DoubleVar(value=val)
        txt = ttk.Label(row, width=5, text=f"{val:g}")

        def changed(_=None, final=False):
            v = round(round(var.get() / step) * step, 3)
            txt.config(text=f"{v:g}")
            if not on_release or final:
                setter(v)
                self.redraw()

        sc = ttk.Scale(row, from_=lo, to=hi, variable=var, command=lambda _v: changed(), takefocus=0)
        sc.pack(side="left", fill="x", expand=True)
        txt.pack(side="right")
        if on_release:
            sc.bind("<ButtonRelease-1>", lambda e: changed(final=True))
        var.step, var.setter = step, setter
        return var

    def _set_slider(self, var, v):
        var.set(v)
        var.setter(v)

    # ───────────── обробники ─────────────
    def _first_fit(self):
        self.vp.resize(max(100, self.canvas.winfo_width()), max(100, self.canvas.winfo_height()))
        self.vp.fit()
        self.sess.message = "Збільште фото колесом миші, потім один раз клацніть на краю руки. F1 — довідка."
        self.redraw()

    def _on_configure(self, e):
        if hasattr(self, "vp"):
            if (e.width, e.height) != (self.vp.cw, self.vp.ch):
                self.sess.pause("змінився розмір вікна")
            self.vp.resize(e.width, e.height)
            self.redraw()

    def _on_motion(self, e):
        self._mouse = (e.x, e.y)
        if self._space:
            if self._pan_from is None:
                self._pan_from = (e.x, e.y)
                self.sess.pause("фото зсувається")
            self._pan_move(e)
            return
        self._move = (e.x, e.y, bool(e.state & 0x0004))
        self.redraw()

    def _on_click(self, e):
        if self._space:
            self._pan_from = (e.x, e.y)
            self.sess.pause("фото зсувається")
            return
        self._flush_move()
        self.sess.zoom = self.vp.zoom
        x, y = self.vp.to_image(e.x, e.y)
        self.sess.click(x, y, straight=bool(e.state & 0x0004))
        self.redraw()

    def _pan_start(self, e):
        self._pan_from = (e.x, e.y)
        self.sess.pause("фото зсувається")

    def _pan_move(self, e):
        if self._pan_from is None:
            self._pan_from = (e.x, e.y)
        self.vp.pan(e.x - self._pan_from[0], e.y - self._pan_from[1])
        self._pan_from = (e.x, e.y)
        self.redraw()

    def _on_wheel(self, e):
        if e.delta:
            self._zoom(e.x, e.y, 1.25 ** (e.delta / 120.0))

    def _zoom(self, u, v, f):
        self.vp.zoom_at(u, v, f)
        self.sess.zoom = self.vp.zoom
        self.redraw()

    def _on_mode(self):
        self.settings.mode = self.mode_var.get()
        self.sess.refresh_preview()

    def _on_feather(self, v):
        self.settings.feather_px = v
        self.sess.refresh_preview()

    def _on_edge_param(self, _v=None):
        self.settings.edge = EdgeParams(sigma=self.w_sigma.get(), min_contrast=self.w_contrast.get())
        self.field.set_params(self.settings.edge)
        self.sess.message = "Налаштування краю змінено — діє для наступних рухів."

    def _on_checks(self):
        self.settings.magnet = self.magnet_var.get()
        self.settings.auto_anchor = self.auto_var.get()
        self.opt.show_corridor = self.corr_var.get()
        self.opt.mask_display = self.disp_var.get()
        self.redraw()

    def _key(self, e) -> str:
        ks = e.keysym
        if ks in ("Return", "KP_Enter", "Escape", "BackSpace", "Delete", "space", "F1", "Control_L", "Control_R",
                  "plus", "minus", "equal", "KP_Add", "KP_Subtract", "bracketleft", "bracketright"):
            return ks
        if sys.platform == "win32":
            if 48 <= e.keycode <= 90:
                return chr(e.keycode).lower()
            if e.keycode in WIN_VK:
                return WIN_VK[e.keycode]
        c = (e.char or "").lower()
        if not c or ord(c[0]) < 32:          # Ctrl+літера дає керуючий символ — беремо назву клавіші
            c = CYR_KEYSYM.get(ks, ks.lower() if len(ks) == 1 else "")
        return CYR.get(c, c) or ks.lower()

    def _on_key(self, e):
        k = self._key(e)
        ctrl = bool(e.state & 0x0004)
        s = self.sess
        if k == "space":
            self._space = True
            return "break"
        if k in ("Control_L", "Control_R"):
            if not self._ctrl and self._move is None:
                self._move = (*self._mouse, True)   # одразу показати пряму лінію
            self._ctrl = True
            self.redraw()
            return
        if ctrl:
            if k == "z" and not (e.state & 0x0001):
                s.undo()
            elif k == "y" or k == "z":
                s.redo()
            elif k == "s":
                self.save()
            self.redraw()
            return "break"
        if k in ("Return", "KP_Enter"):
            if s.state == s.PREVIEW:
                s.message = "Контур уже замкнений. Щоб змінити маску — натисніть Y (окреме підтвердження)."
            else:
                self._flush_move()
                s.close()
        elif k == "y":
            s.confirm()
        elif k == "Escape":
            s.cancel()
        elif k in ("BackSpace", "Delete"):
            s.backspace()
        elif k == "e":
            s.reopen()
        elif k == "r":
            s.restore_last()
        elif k == "d":
            self.mode_var.set(MODE_RESTORE if self.mode_var.get() == MODE_REMOVE else MODE_REMOVE)
            self._on_mode()
        elif k == "m":
            self.magnet_var.set(not self.magnet_var.get())
            self._on_checks()
        elif k == "a":
            self.auto_var.set(not self.auto_var.get())
            self._on_checks()
        elif k == "o":
            order = ["outline", "tint", "none"]
            self.disp_var.set(order[(order.index(self.disp_var.get()) + 1) % 3])
            self._on_checks()
        elif k == "bracketleft":
            v = self.w_width.get()
            self._set_slider(self.w_width, max(3, v - (1 if v <= 12 else 3)))
        elif k == "bracketright":
            v = self.w_width.get()
            self._set_slider(self.w_width, min(60, v + (1 if v < 12 else 3)))
        elif k == "0":
            self.sess.pause("фото показано повністю")
            self.vp.fit()
        elif k in ("1", "2", "4", "8"):
            self.vp.set_zoom(float(k), *self._mouse)
        elif k in ("plus", "equal", "KP_Add"):
            self.vp.zoom_at(*self._mouse, 1.25)
        elif k in ("minus", "KP_Subtract"):
            self.vp.zoom_at(*self._mouse, 0.8)
        elif k in ("F1", "h"):
            self.show_help()
        else:
            return
        self.sess.zoom = self.vp.zoom
        self.redraw()
        return "break"

    def _on_key_release(self, e):
        k = e.keysym
        if k == "space":
            self._space = False
            self._pan_from = None
        elif k in ("Control_L", "Control_R"):
            self._ctrl = False
            self._move = (*self._mouse, False)
            self.redraw()

    # ───────────── кадр ─────────────
    def _flush_move(self):
        if self._move is not None:
            u, v, ctrl = self._move
            self._move = None
            self.sess.zoom = self.vp.zoom
            x, y = self.vp.to_image(u, v)
            self.sess.move(x, y, straight=ctrl)

    def redraw(self):
        if not self._pending:
            self._pending = True
            self.root.after_idle(self._draw)

    def _draw(self):
        self._pending = False
        if not hasattr(self, "vp"):
            return
        self._flush_move()
        if self.doc.version != self.mask_version:
            self.mask_pyr = build_pyramid(self.doc.cur)
            self.mask_version = self.doc.version
        frame = render(self.vp, self.photo_pyr, self.mask_pyr, self.sess, self.opt)
        im = Image.fromarray(frame)
        if self.tkimg is not None and (self.tkimg.width(), self.tkimg.height()) == im.size:
            self.tkimg.paste(im)
        else:
            self.tkimg = ImageTk.PhotoImage(im)
            self.canvas.itemconfig(self.img_id, image=self.tkimg)
        self._update_status()

    def _update_status(self):
        s, vp = self.sess, self.vp
        x, y = vp.to_image(*self._mouse)
        mode = "ПРИБРАТИ" if self.settings.mode == MODE_REMOVE else "ПОВЕРНУТИ"
        weak = ""
        if s.state == s.TRACING and s.live_kind == "auto" and s.live is not None and len(s.live) > 15:
            if s.last_edge_share < 0.4:
                weak = " · ⚠ край слабкий — ставте точки кліком або тримайте Ctrl"
        self.status.config(text=(
            f"Збільшення {vp.zoom * 100:.0f} % · x {x:.0f}, y {y:.0f} · коло пошуку {self.settings.width_screen:g} пікс. екрана "
            f"(= {self.settings.width_screen / vp.zoom:.1f} пікс. фото) · магніт {'так' if self.settings.magnet else 'ні'} · "
            f"авто-точки {'так' if self.settings.auto_anchor else 'ні'} · режим {mode} · {s.last_ms:.0f} мс · "
            f"змін маски: {len(self.doc.undo_stack)}{' (не збережено)' if self.doc.dirty else ''}{weak}"))
        color = {"preview": "#b71c1c", "tracing": "#0d47a1"}.get(s.state, "#1b5e20")
        self.msg.config(text=s.message or self.load_note, fg=color)

    # ───────────── файли ─────────────
    def save(self):
        if self.sess.state != self.sess.IDLE:
            self.sess.message = "Спершу підтвердіть (Y) або скасуйте (Esc) поточний контур, потім зберігайте."
            return
        out = save_result(self.doc, self.sess, self.mask_path, self.photo_path)
        self.sess.message = f"Збережено: {out}"
        print("Збережено:", out)

    def show_help(self):
        top = tk.Toplevel(self.root)
        top.title("Довідка — ласо для маски")
        t = tk.Text(top, wrap="word", width=96, height=40, font=("Segoe UI", 10))
        t.insert("1.0", HELP)
        t.config(state="disabled")
        t.pack(fill="both", expand=True)
        ttk.Button(top, text="Закрити", command=top.destroy).pack(pady=4)

    def quit(self):
        if self.doc.dirty:
            ans = messagebox.askyesnocancel(APP_TITLE, "Маску змінено і не збережено. Зберегти перед виходом?")
            if ans is None:
                return
            if ans:
                if self.sess.state != self.sess.IDLE:
                    self.sess.cancel()
                self.save()
        self.root.destroy()


def main():
    ap = argparse.ArgumentParser(description="Ручне виправлення маски людини «магнітним ласо».")
    ap.add_argument("--photo", help="фото (JPG/PNG/TIFF)")
    ap.add_argument("--mask", help="маска людини (PNG, той самий розмір)")
    ap.add_argument("--exif", choices=["auto", "on", "off"], default="auto", help="поворот фото за EXIF")
    a = ap.parse_args()
    if sys.platform == "win32":
        try:  # чіткі пікселі на моніторах з масштабом 125–200 %
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            pass
    root = tk.Tk()
    photo, mask = a.photo, a.mask
    if not photo:
        root.withdraw()
        photo = filedialog.askopenfilename(title="1/2: Виберіть ФОТО",
                                           filetypes=[("Фото", "*.jpg *.jpeg *.png *.tif *.tiff"), ("Усі", "*.*")])
        if not photo:
            return
    if not mask:
        root.withdraw()
        mask = filedialog.askopenfilename(title="2/2: Виберіть МАСКУ людини (PNG)", initialdir=os.path.dirname(photo),
                                          filetypes=[("Маска", "*.png *.tif *.tiff"), ("Усі", "*.*")])
        if not mask:
            return
    root.deiconify()
    root._lasso_app = App(root, photo, mask, a.exif)  # тримаємо посилання до кінця mainloop
    root.mainloop()


if __name__ == "__main__":
    main()
