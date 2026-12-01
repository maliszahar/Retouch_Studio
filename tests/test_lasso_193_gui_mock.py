"""Тест 1.9.3: вікно mask_lasso.py з ІМІТАЦІЄЮ Tkinter (у пісочниці немає екрана).
Перевіряє, що обробники подій (рух, клік, клавіші, вихід за вікно, зсув, збереження) не падають
і роблять те, що треба. Справжній Tk на Windows цим НЕ перевірено."""
import os
import sys
import tempfile
import types
from pathlib import Path

import numpy as np
from PIL import Image

folder = Path(__file__).resolve().parents[1] / "Retouch_Studio" / "ТЕСТ_ЛАСО_1.9.3"
sys.path.insert(0, str(folder))


class Var:
    def __init__(self, value=None, **kw):
        self.v = value

    def get(self):
        return self.v

    def set(self, v):
        self.v = v


class W:
    """Будь-який віджет: приймає все, запам'ятовує прив'язки."""
    def __init__(self, *a, **kw):
        self.binds = {}
        self.kw = kw

    def __getattr__(self, name):
        return lambda *a, **kw: None

    def bind(self, ev, fn, *a):
        self.binds[ev] = fn

    def winfo_width(self):
        return 900

    def winfo_height(self):
        return 700

    def create_image(self, *a, **kw):
        return 1


tk = types.ModuleType("tkinter")
for n in ("Tk", "Canvas", "Label", "Toplevel", "Text", "Frame"):
    setattr(tk, n, W)
tk.StringVar = tk.DoubleVar = tk.BooleanVar = Var
tk.TclError = Exception
ttk = types.ModuleType("tkinter.ttk")
for n in ("Frame", "Label", "Button", "Separator", "Radiobutton", "Checkbutton", "Scale", "Style"):
    setattr(ttk, n, W)
msgs = []
messagebox = types.SimpleNamespace(showerror=lambda *a, **k: msgs.append(a), askyesnocancel=lambda *a, **k: False)
tk.ttk, tk.messagebox = ttk, messagebox
tk.filedialog = types.SimpleNamespace()
sys.modules.update({"tkinter": tk, "tkinter.ttk": ttk, "tkinter.messagebox": messagebox,
                    "tkinter.filedialog": tk.filedialog})
imagetk = types.ModuleType("PIL.ImageTk")


class Photo:
    def __init__(self, im):
        self.size = im.size

    def width(self):
        return self.size[0]

    def height(self):
        return self.size[1]

    def paste(self, im):
        assert im.size == self.size


imagetk.PhotoImage = Photo
sys.modules["PIL.ImageTk"] = imagetk
import PIL  # noqa: E402
PIL.ImageTk = imagetk

import mask_lasso as ml  # noqa: E402


class Root(W):
    def after(self, ms, fn):
        fn()

    def after_idle(self, fn):
        fn()


def ev(**kw):
    d = dict(x=0, y=0, state=0, keysym="", char="", keycode=0, delta=0, width=900, height=700)
    d.update(kw)
    return types.SimpleNamespace(**d)


d = tempfile.mkdtemp()
H, Wd = 300, 400
img = np.full((H, Wd, 3), 200, np.uint8)
img[:, 200:] = 120
photo = os.path.join(d, "фото.png")
Image.fromarray(img).save(photo)
m = np.full((H, Wd), 255, np.uint8)
maskp = os.path.join(d, "маска.png")
Image.fromarray(m).save(maskp)

root = Root()
app = ml.App(root, photo, maskp)
app._first_fit()
c = app.canvas
s = app.sess
c.binds["<Configure>"](ev(width=900, height=700))
vp = app.vp
assert vp.zoom > 0
# клік і рух БЕЗ кнопки уздовж краю x=200
u, v = (np.array([200, 40]) - (vp.x0, vp.y0)) * vp.zoom
c.binds["<ButtonPress-1>"](ev(x=u, y=v))
assert s.state == s.TRACING
for y in range(40, 260, 2):
    u, v = (np.array([200.0, y]) - (vp.x0, vp.y0)) * vp.zoom
    c.binds["<Motion>"](ev(x=u, y=v))
assert len(s.segments) > 0 and s.live is not None, "лінія ведеться рухом"
# вихід за вікно → пауза
c.binds["<Leave>"](ev())
assert s.paused
a = s.anchor
u, v = (np.array(a, float) - (vp.x0, vp.y0)) * vp.zoom
c.binds["<ButtonPress-1>"](ev(x=u + 2, y=v + 2))
assert not s.paused, "клік біля кінця знімає паузу"
# зсув правою кнопкою → пауза
c.binds["<ButtonPress-3>"](ev(x=10, y=10))
assert s.paused
c.binds["<ButtonRelease-3>"](ev())
# клавіші: [ ] зменшують/збільшують коло
w0 = app.settings.width_screen
root.binds["<KeyPress>"](ev(keysym="bracketleft", keycode=219))
assert app.settings.width_screen < w0
# повертаємо траєкторію по колу: кліки прямими (Ctrl)
for x, y in ((300, 260), (300, 40)):
    u, v = (np.array([x, y], float) - (vp.x0, vp.y0)) * vp.zoom
    c.binds["<ButtonPress-1>"](ev(x=u, y=v, state=0x0004))
before = s.doc.cur.copy()
root.binds["<KeyPress>"](ev(keysym="Return"))
assert s.state == s.PREVIEW and np.array_equal(s.doc.cur, before), "Enter: перегляд, маска не змінена"
# українська розкладка: «н» = Y
root.binds["<KeyPress>"](ev(keysym="Cyrillic_en", char="н", keycode=89))
assert s.state == s.IDLE and not np.array_equal(s.doc.cur, before), "Y підтвердив"
# Windows: клавіші за кодом (розкладка не важлива); Linux: за символом/назвою
ml.sys.platform = "win32"
root.binds["<KeyPress>"](ev(keysym="Cyrillic_ya", char="\x1a", keycode=90, state=0x0004))
assert np.array_equal(s.doc.cur, before), "Ctrl+Z (Windows, укр. розкладка) повернув маску"
root.binds["<KeyPress>"](ev(keysym="y", char="\x19", keycode=89, state=0x0004))
ml.sys.platform = "linux"
root.binds["<KeyPress>"](ev(keysym="z", char="\x1a", keycode=90, state=0x0004))
assert np.array_equal(s.doc.cur, before), "Ctrl+Z повернув маску"
root.binds["<KeyPress>"](ev(keysym="y", char="\x19", keycode=89, state=0x0004))
assert not np.array_equal(s.doc.cur, before), "Ctrl+Y повторив"
root.binds["<KeyPress>"](ev(keysym="s", char="\x13", keycode=83, state=0x0004))
out = os.path.join(d, "маска_fixed.png")
assert os.path.exists(out) and os.path.exists(out + ".session.json"), "Ctrl+S зберіг новий файл"
assert np.array_equal(np.asarray(Image.open(maskp)), m), "вихідна маска не змінилась"
c.binds["<MouseWheel>"](ev(x=100, y=100, delta=120))
app._draw()
# кольоровий перегляд замість маски → зрозуміла відмова
ov = img.copy()
ov[:, :50] = (0, 200, 0)
ovp = os.path.join(d, "1_BEFORE.png")
Image.fromarray(ov).save(ovp)
try:
    ml.App(Root(), photo, ovp)
    raise AssertionError("мала бути відмова")
except SystemExit:
    assert msgs and "1_EXTRACT_MASK" in msgs[-1][1]
print("GUI-mock 1.9.3: OK")
