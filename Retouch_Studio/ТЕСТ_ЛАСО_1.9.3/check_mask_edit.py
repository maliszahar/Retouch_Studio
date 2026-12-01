# -*- coding: utf-8 -*-
"""
check_mask_edit.py — перевірка результату на СПРАВЖНЬОМУ фото (після роботи в mask_lasso.py).

Що перевіряє:
  A. БЕЗПЕКА (автоматично, без еталона): поза підтвердженими контурами маска змінилась на 0 пікселів.
  B. ТОЧНІСТЬ (якщо є еталон): еталонна маска, акуратно зроблена вручну (наприклад, Pen Tool у Photoshop)
     хоча б для ділянки з руками. Рахується:
       – скільки пікселів руки дитини ЗАЛИШИЛОСЬ у масці мами (недорізано);
       – скільки пікселів живота/мами ЗРІЗАНО помилково (перерізано);
       – відстань межі від еталонної межі: середня і 95 % (у пікселях фото).
     Порівняння тільки в зоні правок (рамки контурів + 40 пікс.), щоб решта маски не «розмивала» цифри.

Запуск:
  python check_mask_edit.py --original мама.png --fixed мама_fixed.png
  python check_mask_edit.py --original мама.png --fixed мама_fixed.png --reference мама_еталон.png
  (за бажанням) --photo фото.jpg --save-crops   → кадри «фото + правки» для огляду очима.
     Увага: --save-crops записує шматки ФОТО на диск. Без цього прапорця фото не записується.

Результати: папка <fixed>_check/ (report.txt + diff_*.png лише з маски).
by malysh
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import cv2
import numpy as np
from PIL import Image

from lasso_core import load_mask, load_photo


def boundary(m: np.ndarray) -> np.ndarray:
    b = m.astype(np.uint8)
    return (b ^ cv2.erode(b, np.ones((3, 3), np.uint8))).astype(bool)


def boundary_dist(a: np.ndarray, b: np.ndarray, zone: np.ndarray) -> np.ndarray:
    """Відстані від межі a до найближчої межі b (у зоні)."""
    ba, bb = boundary(a) & zone, boundary(b)
    if not ba.any() or not bb.any():
        return np.zeros(0)
    dt = cv2.distanceTransform((~bb).astype(np.uint8), cv2.DIST_L2, 5)
    return dt[ba]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--original", help="маска від моделі (до правок), напр. 0_MASK_BEFORE.png")
    ap.add_argument("--fixed", help="маска після ласо (_fixed.png)")
    ap.add_argument("--session", help="журнал контурів (за замовчуванням <fixed>.session.json)")
    ap.add_argument("--reference", help="еталонна маска (вручну, ретельно) — необов'язково")
    ap.add_argument("--photo", help="фото — лише для --save-crops")
    ap.add_argument("--save-crops", action="store_true", help="зберегти кадри фото з правками (пише фото на диск!)")
    ap.add_argument("--margin", type=int, default=40)
    a = ap.parse_args()
    if not a.original or not a.fixed:
        import tkinter as tk
        from tkinter import filedialog, messagebox
        root = tk.Tk()
        root.withdraw()
        a.original = a.original or filedialog.askopenfilename(title="1/3: ПОЧАТКОВА маска (0_MASK_BEFORE.png)",
                                                              filetypes=[("PNG", "*.png")])
        if not a.original:
            return
        a.fixed = a.fixed or filedialog.askopenfilename(title="2/3: ВИПРАВЛЕНА маска (…_fixed.png)",
                                                        initialdir=os.path.dirname(a.original), filetypes=[("PNG", "*.png")])
        if not a.fixed:
            return
        if not a.reference and messagebox.askyesno("Еталон", "Є еталонна маска, зроблена вручну (Pen Tool)?"):
            a.reference = filedialog.askopenfilename(title="3/3: ЕТАЛОННА маска", initialdir=os.path.dirname(a.fixed),
                                                     filetypes=[("PNG", "*.png")]) or None
        root.destroy()

    orig, _ = load_mask(a.original)
    fixed, _ = load_mask(a.fixed)
    if orig.shape != fixed.shape:
        sys.exit(f"Розміри різні: {orig.shape} vs {fixed.shape}")
    H, W = orig.shape
    sess_path = a.session or (a.fixed + ".session.json")
    ops = []
    if os.path.exists(sess_path):
        with open(sess_path, encoding="utf-8") as f:
            ops = json.load(f).get("operations", [])
    import datetime
    out_dir = os.path.splitext(a.fixed)[0] + "_check_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    os.makedirs(out_dir, exist_ok=False)   # завжди нова папка — старі звіти не перезаписуються
    lines: list[str] = []

    def say(s=""):
        print(s)
        lines.append(s)

    diff = orig != fixed
    removed = (fixed < orig)
    restored = (fixed > orig)
    say("=== Перевірка правки маски (Retouch Studio · Mask Lasso) ===")
    say(f"Розмір: {W}×{H}. Змінено пікселів: {int(diff.sum())} (прибрано {int(removed.sum())}, повернуто {int(restored.sum())})")

    # A. безпека: усі зміни всередині підтверджених контурів
    allowed = np.zeros((H, W), np.uint8)
    active = [op for op in ops if not op.get("undone")]
    for op in active:
        poly = np.asarray(op["polygon"], np.int32).reshape(-1, 1, 2)
        cv2.fillPoly(allowed, [poly], 1)
        cv2.polylines(allowed, [poly], True, 1, 2)  # +1 пікс. на спрощення контуру в журналі
    if not ops:
        say("A. Журналу контурів не знайдено — перевірку «тільки в контурах» пропущено.")
    else:
        outside = int((diff & (allowed == 0)).sum())
        say(f"A. Змін ПОЗА підтвердженими контурами: {outside}  →  {'OK' if outside == 0 else 'ПОМИЛКА — так не має бути!'}")
        say(f"   Контурів у журналі: {len(ops)} (діючих {len(active)}). "
            f"Час на контур, с: {[op.get('seconds') for op in active]}")
        st = [op.get("segments", {}) for op in active]
        say(f"   Відрізки (авто / клік / пряма / Backspace): "
            f"{[(s.get('auto', 0) + s.get('auto-long', 0), s.get('click', 0), s.get('straight', 0), s.get('backspace', 0)) for s in st]}")

    # зона правок
    zone = np.zeros((H, W), bool)
    boxes = [op["bbox"] for op in active] if active else []
    if not boxes and diff.any():
        ys, xs = np.nonzero(diff)
        boxes = [[int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]]
    m = a.margin
    for x0, y0, x1, y1 in boxes:
        zone[max(0, y0 - m):min(H, y1 + m), max(0, x0 - m):min(W, x1 + m)] = True

    # візуалізація лише з маски: сіре = маска, червоне = прибрано, зелене = повернуто
    vis = np.dstack([orig // 2] * 3).astype(np.uint8)
    vis[removed] = (230, 40, 40)
    vis[restored] = (40, 220, 80)
    for i, (x0, y0, x1, y1) in enumerate(boxes):
        crop = vis[max(0, y0 - m):min(H, y1 + m), max(0, x0 - m):min(W, x1 + m)]
        Image.fromarray(crop).save(os.path.join(out_dir, f"diff_{i + 1}.png"))

    # B. точність проти еталона
    if a.reference:
        ref, _ = load_mask(a.reference)
        if ref.shape != orig.shape:
            sys.exit("Еталон іншого розміру.")
        R, O, F = ref >= 128, orig >= 128, fixed >= 128
        z = zone
        say("")
        say("B. Порівняння з еталоном у зоні правок:")
        for name, M in (("до правки (модель)", O), ("після правки", F)):
            extra = int((M & ~R & z).sum())
            lost = int((~M & R & z).sum())
            inter, union = int((M & R & z).sum()), int(((M | R) & z).sum())
            d = boundary_dist(M, R, z)
            dd = f"середня {d.mean():.2f}, 95% {np.percentile(d, 95):.2f}, макс {d.max():.1f}" if d.size else "—"
            say(f"   {name:20s}: зайве в масці (рука дитини) {extra:>8d} · зрізано зайвого (мама) {lost:>8d} · "
                f"IoU {inter / max(union, 1):.4f} · відстань межі, пікс.: {dd}")
        d = boundary_dist(F, R, z & diff_dilate(diff))
        if d.size:
            p95 = np.percentile(d, 95)
            verdict = "ІДЕАЛ" if p95 <= 2 else ("ПРИЙНЯТНО, перевірити очима" if p95 <= 4 else "ПОГАНО — треба правити вручну")
            say(f"   Межа саме НОВИХ ділянок: середня {d.mean():.2f}, 95% {p95:.2f} пікс. → {verdict}")
        say("   Ідеал: «зайве» → майже 0, «зрізано зайвого» не росте, 95% відстані ≤ 2 пікс. (на 3840×5760).")
        say("   Погано: «зрізано зайвого» зросло на тисячі пікселів (зачепили живіт) або 95% відстані > 4 пікс.")
        err = (F != R) & z
        ev = np.dstack([(R * 120).astype(np.uint8)] * 3)
        ev[F & ~R] = (255, 160, 0)    # помаранчеве: досі зайве
        ev[~F & R] = (200, 0, 255)    # фіолетове: зрізано помилково
        for i, (x0, y0, x1, y1) in enumerate(boxes):
            sl = (slice(max(0, y0 - m), min(H, y1 + m)), slice(max(0, x0 - m), min(W, x1 + m)))
            Image.fromarray(ev[sl]).save(os.path.join(out_dir, f"vs_reference_{i + 1}.png"))
        say(f"   Помилок пікселів у зоні: {int(err.sum())} (vs_reference_*.png: помаранчеве — досі зайве, фіолетове — зрізано)")

    if a.save_crops and a.photo:
        rgb, _ = load_photo(a.photo, mask_size=(W, H))
        for i, (x0, y0, x1, y1) in enumerate(boxes):
            sl = (slice(max(0, y0 - m), min(H, y1 + m)), slice(max(0, x0 - m), min(W, x1 + m)))
            c = rgb[sl].astype(np.float32)
            c[removed[sl]] = c[removed[sl]] * 0.4 + np.float32([255, 0, 0]) * 0.6
            c[restored[sl]] = c[restored[sl]] * 0.4 + np.float32([0, 255, 0]) * 0.6
            b = boundary(fixed[sl] >= 128)
            c[b] = (0, 230, 255)
            Image.fromarray(c.astype(np.uint8)).save(os.path.join(out_dir, f"photo_crop_{i + 1}.png"))
        say("Збережено кадри фото (photo_crop_*.png) — видаліть їх після огляду.")

    with open(os.path.join(out_dir, "report.txt"), "x", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"\nЗвіт: {os.path.join(out_dir, 'report.txt')}")


def diff_dilate(diff: np.ndarray, r: int = 6) -> np.ndarray:
    """Околиця змінених пікселів — щоб оцінити межу саме там, де працювало ласо."""
    return cv2.dilate(diff.astype(np.uint8), np.ones((2 * r + 1, 2 * r + 1), np.uint8)).astype(bool)


if __name__ == "__main__":
    main()
