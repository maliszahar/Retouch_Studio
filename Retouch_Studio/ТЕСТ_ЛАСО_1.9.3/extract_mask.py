# -*- coding: utf-8 -*-
"""
extract_mask.py — ТОЧНО відновлює чорно-білу маску з перегляду 1_BEFORE.png (тести 1.8.8–1.9.2).

Як це можливо: тести 1.8.8–1.9.2 зберігають 1_BEFORE.png як PNG без втрат, де ТІЛЬКИ пікселі маски
перефарбовані формулою  out = (фото * 0.55 + (0,255,0) * 0.45)  (test_models.overlay).
Решта пікселів — байт-у-байт як у фото. Тому:
  маска = пікселі, де 1_BEFORE відрізняється від фото.
Потім ПЕРЕВІРКА: з відновленої маски ще раз рахуємо накладку тією ж формулою і порівнюємо з 1_BEFORE
байт-у-байт. Якщо хоч один піксель не збігається — маску НЕ зберігаємо і пишемо чому.

Безпека: фото і 1_BEFORE.png лише читаються. Моделі не запускаються. Результат — НОВИЙ файл
0_MASK_BEFORE.png поруч з 1_BEFORE.png (наявний файл ніколи не перезаписується: _2, _3 …).

Запуск:  python extract_mask.py                       (вікна вибору)
         python extract_mask.py --photo фото.jpg --overlay 1_BEFORE.png
by malysh
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np
from PIL import Image, ImageOps

GREEN = np.array([0, 255, 0], np.float32)


def photo_as_tests_see_it(path: str) -> np.ndarray:
    """Те саме, що original_image() у live_lasso_192.py: EXIF-поворот + RGB."""
    with Image.open(path) as src:
        return np.asarray(ImageOps.exif_transpose(src).convert("RGB"))


def overlay_like_tests(rgb: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Точна копія формули test_models.overlay (float32, усічення до uint8)."""
    out = rgb.copy()
    out[mask] = (rgb[mask].astype(np.float32) * .55 + GREEN * .45).astype(np.uint8)
    return out


def extract(photo_path: str, overlay_path: str) -> tuple[np.ndarray | None, list[str]]:
    rep: list[str] = []
    rgb = photo_as_tests_see_it(photo_path)
    with Image.open(overlay_path) as im:
        fmt = im.format
        ov = np.asarray(im.convert("RGB"))
    rep.append(f"Фото: {rgb.shape[1]}×{rgb.shape[0]}; перегляд: {ov.shape[1]}×{ov.shape[0]} ({fmt})")
    if fmt != "PNG":
        rep.append("ПОМИЛКА: перегляд має бути PNG (без втрат). JPG не підходить — у ньому пікселі вже змінені стисненням.")
        return None, rep
    if ov.shape != rgb.shape:
        rep.append("ПОМИЛКА: розміри різні. Виберіть те саме фото, з яким робили тест (не зменшену копію).")
        return None, rep
    mask = np.any(ov != rgb, axis=2)
    n = int(mask.sum())
    rep.append(f"Пікселів маски: {n} ({100.0 * n / mask.size:.2f} % фото)")
    if n == 0:
        rep.append("ПОМИЛКА: відмінностей немає — це не перегляд маски або вибрано не те фото.")
        return None, rep
    check = overlay_like_tests(rgb, mask)
    bad = int(np.any(check != ov, axis=2).sum())
    # єдиний піксель, який формула не змінює — чистий (0,255,0): він міг бути в масці, і ми б його не побачили
    pure_green = int(np.all(rgb == (0, 255, 0), axis=2).sum())
    rep.append(f"Перевірка байт-у-байт (маска → накладка → порівняння з 1_BEFORE): розбіжностей {bad}")
    if pure_green:
        rep.append(f"Увага: на фото {pure_green} пікселів чисто зеленого кольору (0,255,0) — для них належність "
                   "до маски визначити неможливо (вважаються «не маска»).")
    if bad:
        rep.append("ПОМИЛКА: перегляд не відповідає формулі тестів 1.8.8–1.9.2 або фото інше. Маску НЕ збережено.")
        return None, rep
    rep.append("OK: маску відновлено ТОЧНО (кожен піксель перевірено).")
    return mask, rep


def save_new(mask: np.ndarray, folder: str) -> str:
    base = os.path.join(folder, "0_MASK_BEFORE")
    k = 1
    while True:
        path = base + (f"_{k}" if k > 1 else "") + ".png"
        try:
            with open(path, "xb") as f:   # 'x' — тільки новий файл, без перезапису
                Image.fromarray((mask * 255).astype(np.uint8)).save(f, format="PNG")
            return path
        except FileExistsError:
            k += 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--photo")
    ap.add_argument("--overlay", help="1_BEFORE.png з тесту 1.8.8–1.9.2")
    a = ap.parse_args()
    photo, ov = a.photo, a.overlay
    if not photo or not ov:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        if not photo:
            photo = filedialog.askopenfilename(title="1/2: Виберіть ТЕ САМЕ фото, що й у тесті 1.9.2",
                                               filetypes=[("Фото", "*.jpg *.jpeg *.png *.tif *.tiff"), ("Усі", "*.*")])
            if not photo:
                return 0
        if not ov:
            ov = filedialog.askopenfilename(title="2/2: Виберіть 1_BEFORE.png з папки результатів тесту",
                                            initialdir=os.path.dirname(photo), filetypes=[("PNG", "*.png")])
            if not ov:
                return 0
        root.destroy()
    mask, rep = extract(photo, ov)
    for line in rep:
        print(line)
    if mask is None:
        print("\nМаску НЕ збережено.")
        return 1
    out = save_new(mask, os.path.dirname(os.path.abspath(ov)))
    print(f"\nЗбережено НОВИЙ файл: {out}")
    print("Фото і 1_BEFORE.png не змінювались. Далі: 2_LASSO.bat (фото + цей файл маски).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
