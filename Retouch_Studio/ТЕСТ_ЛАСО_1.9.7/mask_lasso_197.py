# -*- coding: utf-8 -*-
"""
mask_lasso_197.py — окреме вікно для ручного виправлення маски людини «магнітним ласо».

Запуск:  python mask_lasso_197.py                       (вікна вибору фото і маски)
         python mask_lasso_197.py --photo фото.jpg --mask маска_мами.png

Як працює (коротко):
  1. Клік на краю руки (один раз).
  2. Ведіть курсор, кнопку НЕ тримати — лінія сама лягає на найближчий край у межах кола-коридору.
     Стабільні шматки лінії закріплюються самі (жовті), живий хвіст — малиновий.
  3. Enter — замкнути й одразу застосувати контур без додаткового підтвердження.
  4. Два кліки всередині готового контуру — одразу змінити його дію. Ctrl+Z — скасувати.

Фото НЕ змінюється і НЕ записується на диск. Вихідна маска НЕ перезаписується:
результат зберігається поруч як <назва>_fixed.png + <назва>_fixed.png.session.json (журнал контурів).

by malysh
"""
from __future__ import annotations

import argparse
import os
import math
import sys
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from lasso_core_197 import (MODE_REMOVE, MODE_RESTORE, MODE_ADD, LassoSession, MaskDoc, RenderOptions, Settings, Viewport,
                        build_pyramid, load_mask, load_photo, read_mask_size, render, save_result)
from livewire_197 import EdgeField, EdgeParams

APP_VERSION = "1.9.7"
APP_TITLE = f"Retouch Studio {APP_VERSION} · Ласо для маски · by malysh"

# Українська розкладка на Linux/Mac (на Windows клавіші визначаємо за кодом — розкладка не важлива)
CYR = {"н": "y", "у": "e", "к": "r", "в": "d", "ь": "m", "ф": "a", "щ": "o", "р": "h", "я": "z", "і": "s", "ы": "s",
       "х": "bracketleft", "ї": "bracketright", "ъ": "bracketright"}
# Linux/Mac: назви клавіш української розкладки (для Ctrl+…)
CYR_KEYSYM = {"Cyrillic_ya": "z", "Cyrillic_en": "y", "Cyrillic_i": "s", "Ukrainian_i": "s", "Cyrillic_yeru": "s",
              "Cyrillic_ka": "r", "Cyrillic_u": "e"}
WIN_VK = {219: "bracketleft", 221: "bracketright", 189: "minus", 187: "equal", 107: "plus", 109: "minus"}

HELP = """ЛАСО 1.9.7

1. Виберіть ПРИБРАТИ або ДОДАТИ. Один клік, ведіть курсор без кнопки.
2. Enter одразу замикає і застосовує контур без Y. Обводьте наступну ділянку.
   Якщо кінці далеко — замикання може бути прямим. Помилилися? Ctrl+Z.
3. Двічі швидко клацніть ВСЕРЕДИНІ готової обводки: її дія одразу зміниться
   на протилежну. За межами цієї обводки маска не зміниться. У перетинах із
   іншими контурами спільні пікселі можуть змінитися. Якщо в точці кілька
   контурів, програма нічого не змінить: виберіть місце тільки всередині одного.
4. Ctrl+Z скасовує останню зміну маски. Під час обведення — крок назад і пауза.
   Клік біля кінця жовтої лінії відновлює ведення.
5. Ctrl+S зберігає НОВИЙ файл маски. Обводки видно лише до закриття вікна.
   Слабка зелена заливка та вибір її сили — праворуч.

Ласо може помилятися на слабкому краї. Фото та початковий файл не змінюються.
"""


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
        self._dialog_open = False
        self._double_candidate = None
        self._mouse = (0, 0)
        self.tkimg = None
        self._build_ui()
        self.vp = Viewport(self.doc.w, self.doc.h, 1200, 800)
        self.root.after(50, self._first_fit)

    # ───────────── інтерфейс ─────────────
    def _build_ui(self):
        r = self.root
        r.title(f"{APP_TITLE} — {os.path.basename(self.photo_path)}")
        width = max(700, min(1500, r.winfo_screenwidth() - 50))
        height = max(500, min(950, r.winfo_screenheight() - 80))
        r.geometry(f"{width}x{height}")
        r.minsize(700, 500)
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

        # A scrollable controls panel remains usable on small/Windows-scaled screens.
        side = ttk.Frame(main, width=350)
        side.pack(side="right", fill="y")
        side.pack_propagate(False)
        side_canvas = tk.Canvas(side, highlightthickness=0, width=325)
        side_scroll = ttk.Scrollbar(side, orient="vertical", command=side_canvas.yview)
        side_canvas.configure(yscrollcommand=side_scroll.set)
        side_scroll.pack(side="right", fill="y")
        side_canvas.pack(side="left", fill="both", expand=True)
        panel = ttk.Frame(side_canvas, padding=8)
        panel_id = side_canvas.create_window((0, 0), window=panel, anchor="nw")
        panel.bind("<Configure>", lambda e: side_canvas.configure(scrollregion=side_canvas.bbox("all")))
        side_canvas.bind("<Configure>", lambda e: side_canvas.itemconfigure(panel_id, width=e.width))

        def btn(text, cmd):
            b = ttk.Button(panel, text=text, command=lambda: (cmd(), self.canvas.focus_set(), self.redraw()), takefocus=0)
            b.pack(fill="x", pady=1)
            return b

        ttk.Label(panel, text="Контур", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        btn("↶ Крок назад  (Backspace / Ctrl+Z)", self._undo_action)
        btn("Завершити й застосувати  (Enter)", self._close_action)
        btn("✖ Скасувати поточний контур  (Esc)", self.sess.cancel)
        ttk.Separator(panel).pack(fill="x", pady=6)
        ttk.Label(panel, text="Маска", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        btn("↶ Скасувати підтверджену зміну", self._undo_confirmed)
        btn("↷ Повторити зміну  (Ctrl+Y)", self.sess.redo)
        btn("Зберегти маску  (Ctrl+S)", self.save)
        self.completed_var = tk.BooleanVar(value=self.opt.show_completed)
        ttk.Checkbutton(panel, text="Показувати підтверджені обводки", variable=self.completed_var,
                        command=self._on_completed, takefocus=0).pack(anchor="w", pady=(4, 0))

        self.mode_var = tk.StringVar(value=MODE_REMOVE)
        ttk.Label(panel, text="Режим (D):").pack(anchor="w", pady=(6, 0))
        for val, txt in ((MODE_REMOVE, "ПРИБРАТИ з маски (червоне)"), (MODE_ADD, "ДОДАТИ до маски (блакитне)"), (MODE_RESTORE, "Повернути з початкової маски")):
            ttk.Radiobutton(panel, text=txt, value=val, variable=self.mode_var, command=self._on_mode, takefocus=0).pack(anchor="w")

        self.disp_var = tk.StringVar(value=self.opt.mask_display)
        ttk.Label(panel, text="Показувати маску:").pack(anchor="w", pady=(4, 0))
        row = ttk.Frame(panel)
        row.pack(anchor="w")
        for val, txt in (("tint", "заливка"), ("outline", "контур"), ("none", "сховати")):
            ttk.Radiobutton(row, text=txt, value=val, variable=self.disp_var, command=self._on_checks, takefocus=0).pack(side="left")
        self.w_opacity = self._slider(panel, "Сила зеленої заливки (%)", 5, 60, self.opt.tint_opacity * 100, 5,
                                      lambda v: setattr(self.opt, "tint_opacity", v / 100))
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
        c.bind("<Leave>", self._on_leave)
        c.bind("<Motion>", self._on_motion)
        c.bind("<B1-Motion>", self._on_motion)        # якщо все ж тримають кнопку — працює так само
        c.bind("<ButtonPress-1>", self._on_click)
        c.bind("<Double-Button-1>", self._on_double)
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
                self._double_candidate = None
                self.sess.pause("змінився розмір вікна")
            self.vp.resize(e.width, e.height)
            self.redraw()

    def _on_leave(self, _event):
        if not self._dialog_open:
            self._double_candidate = None
            self.sess.pause("курсор вийшов за межі фото/вікна")
            self.redraw()

    def _on_motion(self, e):
        self._mouse = (e.x, e.y)
        if self._double_candidate and math.hypot(e.x - self._double_candidate[0], e.y - self._double_candidate[1]) > 6:
            self._double_candidate = None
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
            self._double_candidate = None
            self._pan_from = (e.x, e.y)
            self.sess.pause("фото зсувається")
            return
        self._flush_move()
        self.sess.zoom = self.vp.zoom
        x, y = self.vp.to_image(e.x, e.y)
        if not (0 <= x < self.doc.w and 0 <= y < self.doc.h):
            self._double_candidate = None
            self.sess.message = "Клацніть на фото, а не за його межами."
            self.redraw()
            return
        if self.sess.state == self.sess.IDLE:
            hits = self.sess.contours_at(x, y)
            self.sess.click(x, y, straight=bool(e.state & 0x0004))
            # First click may begin a contour; only a matching second click can
            # cancel this just-started contour and invert an existing one.
            self._double_candidate = (e.x, e.y, tuple(hits), self.sess.start, int(e.time))
        else:
            candidate = self._double_candidate
            elapsed = ((int(e.time) - candidate[4]) & 0xffffffff) if candidate else 0
            if candidate and elapsed <= 500 and math.hypot(e.x - candidate[0], e.y - candidate[1]) <= 6:
                return  # Some Tk event sequences also deliver the second single click.
            self._double_candidate = None
            self.sess.click(x, y, straight=bool(e.state & 0x0004))
        self.redraw()

    def _on_double(self, e):
        candidate = self._double_candidate
        self._double_candidate = None
        if not candidate or self._space or self.sess.state != self.sess.TRACING:
            self.redraw()
            return "break"
        elapsed = (int(e.time) - candidate[4]) & 0xffffffff
        if elapsed > 500 or math.hypot(e.x - candidate[0], e.y - candidate[1]) > 6 or self.sess.start != candidate[3] or self.sess.segments:
            self.redraw()
            return "break"
        x, y = self.vp.to_image(e.x, e.y)
        hits = tuple(self.sess.contours_at(x, y))
        # Discard only the uncommitted contour started by the first click.
        self._move = None
        self.sess._reset_contour()
        if not hits:
            self.sess.message = "Тут немає готової обводки. Двічі клацніть усередині потрібної."
            self.redraw()
            return "break"
        if hits != candidate[2] or len(hits) != 1:
            self.sess.message = "Обводки перетинаються або курсор на межі. Клацніть усередині лише однієї."
            self.redraw()
            return "break"
        drawing_mode = self.settings.mode
        try:
            if self.sess.begin_inversion(hits[0]):
                new_mode = self.settings.mode
                if self.sess.preview is None or self.sess.preview.n_changed == 0:
                    self.sess._reset_contour()
                    self.sess.message = "У цій обводці немає пікселів для зміни."
                else:
                    changed = self.sess.confirm()
                    if changed:
                        label = "ПРИБРАТИ" if new_mode == MODE_REMOVE else "ДОДАТИ"
                        self.sess.message = f"Обводку перемкнуто на {label}: {changed} пікс. Ctrl+Z — скасувати."
            elif self.sess.state != self.sess.IDLE:
                # An invalid preview must not leave the UI stuck in PREVIEW.
                message = self.sess.message
                self.sess._reset_contour()
                self.sess.message = message
        finally:
            self.settings.mode = drawing_mode
            self.mode_var.set(drawing_mode)
        self.redraw()
        return "break"

    def _pan_start(self, e):
        self._double_candidate = None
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
        self._double_candidate = None
        self.vp.zoom_at(u, v, f)
        self.sess.zoom = self.vp.zoom
        self.redraw()

    def _close_action(self):
        self._double_candidate = None
        self._flush_move()
        if self.sess.state != self.sess.TRACING:
            self.sess.message = "Спочатку обведіть ділянку."
            return
        was_long = self.sess.needs_long_closure()
        if self.sess.close(allow_long=True):
            if self.sess.preview is not None and self.sess.preview.n_changed == 0:
                self.sess._reset_contour()
                self.sess.message = "У контурі не було пікселів для зміни. Можна обводити наступний."
                return
            changed = self.sess.confirm()
            if changed and was_long:
                self.sess.message = (f"Застосовано {changed} пікс. УВАГА: довге замикання могло бути прямим. "
                                     "Ctrl+Z — скасувати.")
        elif self.sess.state == self.sess.PREVIEW:
            # Failed geometry can enter PREVIEW without a preview; keep the
            # user's trace editable instead of trapping them in that state.
            message = self.sess.message
            self.sess.reopen()
            self.sess.message = message + " Виправте контур або натисніть Esc."

    def _undo_action(self):
        self._double_candidate = None
        self._move = None
        self.sess.undo()

    def _undo_confirmed(self):
        if self.sess.state != self.sess.IDLE:
            self.sess.message = "Спершу завершіть або скасуйте контур. Для його редагування — «Крок назад»."
            return
        self._undo_action()

    def _on_mode(self):
        self.settings.mode = self.mode_var.get()
        self.sess.refresh_preview()
        self.redraw()

    def _on_feather(self, v):
        self.settings.feather_px = v
        self.sess.refresh_preview()

    def _on_edge_param(self, _v=None):
        self.settings.edge = EdgeParams(sigma=self.w_sigma.get(), min_contrast=self.w_contrast.get())
        self.field.set_params(self.settings.edge)
        self.sess.message = "Налаштування краю змінено — діє для наступних рухів."

    def _on_completed(self):
        self.opt.show_completed = self.completed_var.get()
        self.redraw()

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
            self._double_candidate = None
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
                self._undo_action()
            elif k == "y" or k == "z":
                s.redo()
            elif k == "s":
                self.save()
            self.redraw()
            return "break"
        if k in ("Return", "KP_Enter"):
            self._close_action()
        elif k == "Escape":
            self._double_candidate = None
            s.cancel()
        elif k in ("BackSpace", "Delete"):
            self._double_candidate = None
            self._move = None
            s.backspace()
        elif k == "d":
            order = [MODE_REMOVE, MODE_ADD, MODE_RESTORE]
            self.mode_var.set(order[(order.index(self.mode_var.get()) + 1) % len(order)])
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
            self._double_candidate = None
            self.sess.pause("фото показано повністю")
            self.vp.fit()
        elif k in ("1", "2", "4", "8"):
            self._double_candidate = None
            self.vp.set_zoom(float(k), *self._mouse)
        elif k in ("plus", "equal", "KP_Add"):
            self._double_candidate = None
            self.vp.zoom_at(*self._mouse, 1.25)
        elif k in ("minus", "KP_Subtract"):
            self._double_candidate = None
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
        mode = {MODE_REMOVE: "ПРИБРАТИ", MODE_ADD: "ДОДАТИ", MODE_RESTORE: "ПОВЕРНУТИ"}[self.settings.mode]
        weak = ""
        if s.state == s.TRACING and s.live_kind == "auto" and s.live is not None and len(s.live) > 15:
            if s.last_edge_share < 0.4:
                weak = " · ⚠ край слабкий — ставте точки кліком або тримайте Ctrl"
        completed = len(s.active_contours())
        self.status.config(text=(
            f"Обводок: {completed} · Збільшення {vp.zoom * 100:.0f} % · x {x:.0f}, y {y:.0f} · коло пошуку {self.settings.width_screen:g} пікс. екрана "
            f"(= {self.settings.width_screen / vp.zoom:.1f} пікс. фото) · магніт {'так' if self.settings.magnet else 'ні'} · "
            f"авто-точки {'так' if self.settings.auto_anchor else 'ні'} · режим {mode} · {s.last_ms:.0f} мс · "
            f"змін маски: {len(self.doc.undo_stack)}{' (не збережено)' if self.doc.dirty else ''}{weak}"))
        color = {"preview": "#b71c1c", "tracing": "#0d47a1"}.get(s.state, "#1b5e20")
        self.msg.config(text=s.message or self.load_note, fg=color)

    # ───────────── файли ─────────────
    def save(self):
        if self.sess.state != self.sess.IDLE:
            self.sess.message = "Спершу завершіть контур (Enter) або скасуйте (Esc), потім зберігайте."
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
