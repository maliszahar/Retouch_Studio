# -*- coding: utf-8 -*-
"""
replay_result.py — ПОВТОР записаного руху курсора з result.txt тесту 1.9.2 на СПРАВЖНЬОМУ фото.

Що робить:
  1. Читає з result.txt точки, через які йшов курсор (рядки auto_anchor=(x, y) …). 1.9.2 записував
     точку кожні ≥7 пікселів екрана — це і є записаний рух. Між точками рух відновлюється прямими
     (наближення: справжній курсор між двома записами міг трохи вигинатись).
  2. Будує лінію ДВОМА способами на тому самому фото й тому самому русі:
       • як у 1.9.2 (та сама формула з live_lasso_192.py — для порівняння, помаранчева лінія);
       • новим ласо 1.9.3 з коридором (жовто-зелено-червона лінія) — для трьох ширин пошуку.
  3. Малює зображення і пише звіт: де лінія стоїть на видимому краї (зелене), де край слабкий
     і лінія лише йде за курсором (червоне), де лінія далеко відійшла від курсора (можливий
     перескок на сусідній палець/межу) — з координатами, щоб перевірити очима.

ЧЕСНО: програма НЕ знає, де «правильний» край. Зелене = «на видимому краї», а не «на правильному краї».
Справжню точність дає лише порівняння з еталонною маскою (--reference) або ваш огляд очима.

Безпека: фото, маска і result.txt лише читаються. Результати — у НОВІЙ папці REPLAY_1.9.3_<час>.
Увага: зображення-результати містять фрагменти фото (як і 1_BEFORE.png у тесті 1.9.2).

Запуск:  python replay_result.py                                   (вікна вибору)
         python replay_result.py --photo фото.jpg --result result-17.txt --mask 0_MASK_BEFORE.png
         (маску можна дати і як 1_BEFORE.png — тоді вона буде точно витягнута, див. extract_mask.py)
by malysh
"""
from __future__ import annotations

import argparse
import datetime
import heapq
import math
import os
import re
import sys
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from extract_mask import extract
from lasso_core import LassoSession, MaskDoc, Settings, load_mask
from livewire import EdgeField

WIDTHS = (6, 12, 25)        # ширина пошуку краю (пікселі фото) для порівняння
MAIN_W = 12

# ─────────────────────────── 1. читання result.txt ───────────────────────────
RX_PT = re.compile(r"\b(auto_anchor|anchor)=\((\d+),\s*(\d+)\)\s+radius=(\d+)(?:\s+fallback_straight=(\w+))?")
RX_SIZE = re.compile(r"Original photo=(\d+)x(\d+)")


def parse_result(path: str):
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    size = None
    contours: list[dict] = []
    cur: dict = {"points": [], "radius": [], "fallback": 0, "closed": False, "confirmed": None}
    for ln in lines:
        m = RX_SIZE.search(ln)
        if m:
            size = (int(m.group(1)), int(m.group(2)))
        m = RX_PT.search(ln)
        if m:
            cur["points"].append((int(m.group(2)), int(m.group(3))))
            cur["radius"].append(int(m.group(4)))
            cur["fallback"] += int(m.group(5) == "True")
            continue
        s = ln.strip()
        if s.startswith("preview"):
            cur["closed"] = True
            cur["preview_line"] = s
            contours.append(cur)
            cur = {"points": [], "radius": [], "fallback": 0, "closed": False, "confirmed": None}
        elif s.startswith("CONFIRMED") and contours:
            contours[-1]["confirmed"] = s
    if cur["points"]:
        contours.append(cur)
    return size, [c for c in contours if len(c["points"]) >= 3]


# ─────────────────────────── 2. лінія «як у 1.9.2» ───────────────────────────
# Скопійовано з live_lasso_192.py без змін логіки — лише для чесного порівняння на тих самих точках.

def edge_map_192(img: Image.Image) -> np.ndarray:
    return np.asarray(img.filter(ImageFilter.FIND_EDGES).convert("L"), dtype=np.uint8)


def straight(a, b):
    dx = b[0] - a[0]
    dy = b[1] - a[1]
    n = max(abs(dx), abs(dy))
    if n == 0:
        return [a]
    return [(round(a[0] + dx * i / n), round(a[1] + dy * i / n)) for i in range(n + 1)]


def trace_edge_192(edges, start, end, radius=40, max_nodes=90000):
    h, w = edges.shape
    x0, y0 = map(int, start)
    x1, y1 = map(int, end)
    start = (x0, y0)
    end = (x1, y1)
    if start == end:
        return [start], False
    radius = max(2, min(150, int(radius)))
    r2 = radius * radius
    dx = x1 - x0
    dy = y1 - y0
    length2 = dx * dx + dy * dy

    def in_corridor(x, y):
        t = max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / length2))
        ex = x - (x0 + t * dx)
        ey = y - (y0 + t * dy)
        return ex * ex + ey * ey <= r2

    def heuristic(x, y):
        return math.hypot(x - x1, y - y1)
    queue = [(heuristic(x0, y0), 0.0, start)]
    best = {start: 0.0}
    parent = {}
    expanded = 0
    s2 = math.sqrt(2)
    steps = ((1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0), (1, 1, s2), (1, -1, s2), (-1, 1, s2), (-1, -1, s2))
    while queue:
        _, dist, p = heapq.heappop(queue)
        if dist != best.get(p):
            continue
        if p == end:
            path = [p]
            while p != start:
                p = parent[p]
                path.append(p)
            path.reverse()
            return path, False
        expanded += 1
        if expanded > max_nodes:
            return straight(start, end), True
        x, y = p
        for sx, sy, step in steps:
            nx = x + sx
            ny = y + sy
            if nx < 0 or ny < 0 or nx >= w or ny >= h or not in_corridor(nx, ny):
                continue
            val = int(edges[ny, nx])
            cost = step * (1.0 + 5.0 * (255 - val) / 255.0)
            nd = dist + cost
            key = (nx, ny)
            if nd < best.get(key, float("inf")):
                best[key] = nd
                parent[key] = p
                heapq.heappush(queue, (nd + heuristic(nx, ny), nd, key))
    return straight(start, end), True


def replay_192(edges, pts, radii):
    segs, fb = [], 0
    for i in range(1, len(pts)):
        path, f = trace_edge_192(edges, pts[i - 1], pts[i], radii[i], max_nodes=7000)
        segs.append(path)
        fb += int(f)
    closing, f = trace_edge_192(edges, pts[-1], pts[0], radii[-1])
    fb += int(f)
    poly = [pts[0]]
    for s in segs + [closing]:
        for p in s[1:]:
            if p != poly[-1]:
                poly.append(p)
    return np.asarray(poly, np.int32), fb


# ─────────────────────────── 3. лінія 1.9.3 ───────────────────────────

def densify(pts, step=2.0):
    out = [pts[0]]
    for a, b in zip(pts[:-1], pts[1:]):
        d = math.hypot(b[0] - a[0], b[1] - a[1])
        n = max(1, int(d / step))
        for k in range(1, n + 1):
            out.append((a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n))
    return out


def replay_193(field: EdgeField, mask: np.ndarray, pts, width):
    doc = MaskDoc(mask)
    sess = LassoSession(field, doc, Settings(width_screen=float(width)))
    sess.zoom = 1.0   # ширина задається прямо в пікселях фото
    dense = densify(pts)
    sess.click(*dense[0])
    for p in dense[1:]:
        sess.move(*p)
    sess.close()
    return sess


# ─────────────────────────── 4. аналіз і малювання ───────────────────────────

def dist_to_polyline(path: np.ndarray, pts) -> np.ndarray:
    x0 = int(min(path[:, 0].min(), min(p[0] for p in pts))) - 2
    y0 = int(min(path[:, 1].min(), min(p[1] for p in pts))) - 2
    x1 = int(max(path[:, 0].max(), max(p[0] for p in pts))) + 3
    y1 = int(max(path[:, 1].max(), max(p[1] for p in pts))) + 3
    img = np.full((y1 - y0, x1 - x0), 255, np.uint8)
    poly = (np.asarray(pts) - (x0, y0)).astype(np.int32).reshape(-1, 1, 2)
    cv2.polylines(img, [poly], False, 0, 1)
    dt = cv2.distanceTransform(img, cv2.DIST_L2, 3)
    return dt[path[:, 1] - y0, path[:, 0] - x0]


def runs(flag: np.ndarray, min_len: int):
    out, i, n = [], 0, len(flag)
    while i < n:
        if flag[i]:
            j = i
            while j < n and flag[j]:
                j += 1
            if j - i >= min_len:
                out.append((i, j))
            i = j
        else:
            i += 1
    return out


def font(size):
    for name in ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size), True
        except OSError:
            pass
    return ImageFont.load_default(), False


def legend(img: Image.Image, rows):
    f, cyr = font(18)
    h = 26 * len(rows) + 10
    out = Image.new("RGB", (img.width, img.height + h), (30, 30, 30))
    out.paste(img, (0, 0))
    d = ImageDraw.Draw(out)
    for i, (color, uk, en) in enumerate(rows):
        y = img.height + 6 + 26 * i
        d.rectangle([8, y + 4, 34, y + 16], fill=color)
        d.text((44, y), uk if cyr else en, fill=(235, 235, 235), font=f)
    return out


def render_crop(rgb, mask, box, scale, cursor_pts, old_poly, new_poly, strength, new_region, highlight=None):
    x0, y0, x1, y1 = box
    crop = rgb[y0:y1, x0:x1].astype(np.float32)
    m = mask[y0:y1, x0:x1]
    if new_region is not None:
        r = new_region[y0:y1, x0:x1] & m
        crop[r] = crop[r] * 0.45 + np.float32([255, 30, 30]) * 0.55
    crop = crop.astype(np.uint8)
    big = cv2.resize(crop, ((x1 - x0) * scale, (y1 - y0) * scale), interpolation=cv2.INTER_NEAREST) if scale > 1 else crop
    b = m.astype(np.uint8)
    if scale > 1:
        b = cv2.resize(b, (big.shape[1], big.shape[0]), interpolation=cv2.INTER_NEAREST)
    edge = (b ^ cv2.erode(b, np.ones((3, 3), np.uint8))).astype(bool)
    big[edge] = (0, 220, 255)

    def S(p):
        return np.rint((np.asarray(p, np.float64) - (x0, y0) + 0.5) * scale).astype(np.int32)
    if old_poly is not None and len(old_poly) > 1:
        cv2.polylines(big, [S(old_poly).reshape(-1, 1, 2)], True, (255, 140, 0), 1, cv2.LINE_AA)
    if new_poly is not None:
        q = S(new_poly)
        cols = {0: (255, 40, 40), 1: (255, 230, 0), 2: (40, 230, 40)}
        for i in range(len(q) - 1):
            cv2.line(big, tuple(q[i]), tuple(q[i + 1]), cols[int(strength[i])], 2 if scale >= 2 else 1, cv2.LINE_AA)
    for p in S(cursor_pts):
        cv2.circle(big, tuple(p), 2, (255, 255, 255), -1)
        cv2.circle(big, tuple(p), 3, (0, 0, 0), 1)
    if highlight is not None and len(highlight):
        # проблемна ділянка лінії — обведена пунктиром-колом
        c = S([highlight.mean(0)])[0]
        rad = int(max(12, np.hypot(*(highlight.max(0) - highlight.min(0))) * scale / 2 + 10))
        cv2.circle(big, tuple(c), rad, (0, 0, 0), 4, cv2.LINE_AA)
        cv2.circle(big, tuple(c), rad, (255, 0, 255), 2, cv2.LINE_AA)
    return Image.fromarray(big)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--photo")
    ap.add_argument("--result", help="result.txt (наприклад result-17.txt) з тесту 1.9.2")
    ap.add_argument("--mask", help="0_MASK_BEFORE.png або 1_BEFORE.png")
    ap.add_argument("--reference", help="еталонна маска (необов'язково) — тоді рахується справжня точність")
    ap.add_argument("--out", help="папка для результатів (за замовчуванням поруч із result.txt)")
    ap.add_argument("--no-old", action="store_true", help="не будувати лінію 1.9.2 (швидше)")
    a = ap.parse_args()
    photo, result, maskp = a.photo, a.result, a.mask
    if not (photo and result and maskp):
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        photo = photo or filedialog.askopenfilename(title="1/3: ТЕ САМЕ фото, що в тесті 1.9.2",
                                                    filetypes=[("Фото", "*.jpg *.jpeg *.png *.tif *.tiff"), ("Усі", "*.*")])
        if not photo:
            return 0
        result = result or filedialog.askopenfilename(title="2/3: result.txt (або result-17.txt) з тесту 1.9.2",
                                                      initialdir=os.path.dirname(photo), filetypes=[("Текст", "*.txt")])
        if not result:
            return 0
        maskp = maskp or filedialog.askopenfilename(title="3/3: 0_MASK_BEFORE.png або 1_BEFORE.png",
                                                    initialdir=os.path.dirname(result), filetypes=[("PNG", "*.png")])
        if not maskp:
            return 0
        root.destroy()

    t0 = time.perf_counter()
    with Image.open(photo) as src:
        pil = ImageOps.exif_transpose(src).convert("RGB")
    rgb = np.ascontiguousarray(np.asarray(pil))
    H, W = rgb.shape[:2]
    try:
        mask8, note = load_mask(maskp)
        mask = mask8 >= 128
    except ValueError:
        mask, rep = extract(photo, maskp)
        note = "витягнуто з кольорового перегляду: " + rep[-1]
        if mask is None:
            print("\n".join(rep))
            return 1
    if mask.shape != (H, W):
        print(f"Розмір маски {mask.shape[::-1]} ≠ фото {(W, H)}")
        return 1
    size, contours = parse_result(result)
    if size and size != (W, H):
        print(f"result.txt записаний для фото {size[0]}×{size[1]}, а вибране фото {W}×{H}. Потрібне ТЕ САМЕ фото.")
        return 1
    if not contours:
        print("У result.txt не знайдено точок руху (рядків auto_anchor=…).")
        return 1
    ref = None
    if a.reference:
        r8, _ = load_mask(a.reference)
        ref = r8 >= 128

    out_dir = a.out or os.path.dirname(os.path.abspath(result))
    out_dir = os.path.join(out_dir, "REPLAY_1.9.3_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
    os.makedirs(out_dir, exist_ok=False)
    lines: list[str] = []

    def say(s=""):
        print(s, flush=True)
        lines.append(s)

    say("=== Retouch Studio 1.9.3 — повтор записаного руху курсора ===")
    say(f"Фото {W}×{H}; маска: {note}; контурів у result.txt: {len(contours)}")
    say("Позначення: зелене — лінія на чіткому краї; жовте — край помірний; червоне — краю майже немає "
        "(лінія йде за курсором); білі точки — записаний курсор; помаранчеве — лінія як у 1.9.2; "
        "блакитне — межа початкової маски; червона заливка — що 1.9.3 запропонував би прибрати.")
    field = EdgeField(rgb)
    edges192 = None if a.no_old else edge_map_192(pil)
    rows = [((40, 230, 40), "1.9.3: на чіткому краї", "1.9.3: strong edge"),
            ((255, 230, 0), "1.9.3: край помірний", "1.9.3: medium edge"),
            ((255, 40, 40), "1.9.3: краю нема — йде за курсором", "1.9.3: no edge, follows cursor"),
            ((255, 140, 0), "лінія як у 1.9.2 (ті самі точки)", "1.9.2 line (same points)"),
            ((255, 255, 255), "записаний курсор (result.txt)", "recorded cursor"),
            ((0, 220, 255), "межа початкової маски", "initial mask boundary"),
            ((255, 0, 255), "коло на DETAIL = місце, яке треба перевірити очима", "DETAIL circle = check by eye")]

    for ci, c in enumerate(contours, 1):
        pts = c["points"]
        say("")
        say(f"── Контур {ci}: точок курсора {len(pts)}, радіус у 1.9.2 = {sorted(set(c['radius']))} пікс. фото, "
            f"прямих відрізків у 1.9.2: {c['fallback']}; {c.get('confirmed') or 'НЕ підтверджено'}")
        gaps = np.hypot(*np.diff(np.asarray(pts, float), axis=0).T)
        say(f"   Крок між записаними точками: медіана {np.median(gaps):.1f}, макс {gaps.max():.0f} пікс. фото"
            + ("  ⚠ великі розриви — могли бути пауза/скасування точки, вони в result.txt не записані" if gaps.max() > 60 else ""))
        old_poly, old_region, old_fb = None, None, 0
        if edges192 is not None:
            t = time.perf_counter()
            old_poly, old_fb = replay_192(edges192, pts, c["radius"])
            doc_o = MaskDoc(mask.astype(np.uint8) * 255)
            r = doc_o.polygon_region(old_poly)
            old_region = np.zeros((H, W), bool)
            if r:
                old_region[r[1]:r[3], r[0]:r[2]] = r[4]
            say(f"   1.9.2 (відтворено): прибрав би {int((mask & old_region).sum())} пікс.; прямих відрізків {old_fb}; "
                f"{(time.perf_counter() - t):.1f} с")
            d_old = dist_to_polyline(old_poly, pts)
            say(f"   1.9.2: відстань лінії від курсора — середня {d_old.mean():.1f}, макс {d_old.max():.0f} пікс.")
        for wdt in WIDTHS:
            sess = replay_193(field, mask.astype(np.uint8) * 255, pts, wdt)
            poly = sess.polygon()
            region = np.zeros((H, W), bool)
            if sess.preview is not None:
                pv = sess.preview
                region[pv.y0:pv.y1, pv.x0:pv.x1] = pv.region
            px0, py0 = poly.min(0)
            px1, py1 = poly.max(0) + 1
            gx = field.get(py0, py1, px0, px1)[poly[:, 1] - py0, poly[:, 0] - px0]
            mc = field.params.min_contrast
            strength = np.where(gx >= 2 * mc, 2, np.where(gx >= mc, 1, 0))
            d_cur = dist_to_polyline(poly, pts)
            ms = np.asarray(sess.move_ms) if sess.move_ms else np.zeros(1)
            removed = int((mask & region).sum())
            say(f"   1.9.3, ширина {wdt:>2} пікс.: прибрав би {removed} пікс.; на чіткому краї {np.mean(strength == 2):.0%}, "
                f"помірному {np.mean(strength == 1):.0%}, без краю {np.mean(strength == 0):.0%}; від курсора — середня "
                f"{d_cur.mean():.1f}, макс {d_cur.max():.0f} пікс.; авто-точок {sess.stats['auto'] + sess.stats['auto-long']}; "
                f"час лінії: медіана {np.median(ms):.1f} мс, 95% {np.percentile(ms, 95):.1f} мс (ЦЯ машина, не ваша)")
            if old_region is not None:
                a_only = int((mask & old_region & ~region).sum())
                b_only = int((mask & region & ~old_region).sum())
                say(f"      різниця з 1.9.2: тільки 1.9.2 прибрав би {a_only} пікс., тільки 1.9.3 — {b_only} пікс.")
            if ref is not None:
                after = mask & ~region
                zone = np.zeros((H, W), bool)
                x0b, y0b = poly.min(0) - 40
                x1b, y1b = poly.max(0) + 40
                zone[max(0, y0b):y1b, max(0, x0b):x1b] = True
                extra = int((after & ~ref & zone).sum())
                lost = int((~after & ref & zone).sum())
                bb = ref.astype(np.uint8)
                rb = (bb ^ cv2.erode(bb, np.ones((3, 3), np.uint8))).astype(bool)
                dt = cv2.distanceTransform((~rb).astype(np.uint8), cv2.DIST_L2, 5)
                inside_mask = mask[poly[:, 1], poly[:, 0]]
                dd = dt[poly[inside_mask, 1], poly[inside_mask, 0]] if inside_mask.any() else np.zeros(1)
                say(f"      ПРОТИ ЕТАЛОНА: лишилось зайвого {extra} пікс., зрізано потрібного {lost} пікс.; відстань лінії "
                    f"від еталонної межі (лише в масці): середня {dd.mean():.2f}, 95% {np.percentile(dd, 95):.2f} пікс.")
            pad = 60
            bx0, by0 = np.maximum(poly.min(0) - pad, 0)
            bx1, by1 = np.minimum(poly.max(0) + pad, (W, H))
            bw, bh = bx1 - bx0, by1 - by0
            scale = int(max(1, min(4, 1800 // max(bw, bh))))
            img = render_crop(rgb, mask, (bx0, by0, bx1, by1), scale, pts, old_poly, poly, strength, region)
            if img.width > 2400:
                img = img.resize((2400, int(img.height * 2400 / img.width)), Image.Resampling.LANCZOS)
            legend(img, rows).save(os.path.join(out_dir, f"REPLAY_{ci}_W{wdt:02d}.png"))
            if wdt == MAIN_W:
                # проблемні місця: без краю або далеко від курсора — збільшені фрагменти
                weak = runs(strength == 0, 12)
                far = runs(d_cur > 0.6 * wdt, 6)
                issues = [("краю нема — лінія йде за курсором", s, e) for s, e in weak] + \
                         [("лінія відійшла від курсора — або знайшла справжній край, або перескочила; перевірте", s, e) for s, e in far]
                issues.sort(key=lambda t: -(t[2] - t[1]))
                say(f"   Проблемні місця (ширина {wdt}): {len(issues)}" + ("" if issues else " — не знайдено"))
                for k, (what, s, e) in enumerate(issues[:10], 1):
                    seg = poly[s:e]
                    cx, cy = seg.mean(0).astype(int)
                    say(f"     {k}. {what}: довжина {e - s} пікс., центр x={cx}, y={cy} → DETAIL_{ci}_{k}.png")
                    half = 70
                    box = (max(0, cx - half), max(0, cy - half), min(W, cx + half), min(H, cy + half))
                    det = render_crop(rgb, mask, box, 5, pts, old_poly, poly, strength, region, highlight=seg)
                    legend(det, rows).save(os.path.join(out_dir, f"DETAIL_{ci}_{k}.png"))
    say("")
    say("ЯК ЧИТАТИ: відкрийте REPLAY_*_W12.png. Перевірте очима, чи лінія йде САМЕ по межі руки дитини.")
    say("Зелене не гарантує правильність: це видимий край, але може бути край сусіднього пальця чи тіні.")
    say("Червоне означає, що краю на фото майже немає; там потрібні ручні кліки або Ctrl (пряма).")
    say("W06/W12/W25 — вузький/середній/широкий коридор: на широкому частіше перескакує на сусідній край.")
    say(f"Загальний час: {time.perf_counter() - t0:.0f} с. Фото, маска і result.txt не змінювались.")
    with open(os.path.join(out_dir, "replay_report.txt"), "x", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"\nПапка результатів: {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
