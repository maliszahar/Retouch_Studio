# -*- coding: utf-8 -*-
"""
selftest_lasso.py — автоматична перевірка ЛОГІКИ (без вікна).

ВАЖЛИВО: це лише перевірка, що механізм працює як задумано (притягування до краю,
коридор, авто-якорі, «змінюється тільки підтверджена ділянка», скасування).
Якість на справжніх фото перевіряється окремо — див. README_uk.md, розділ «Перевірка на реальному фото».

Запуск:  python selftest_lasso.py          (≈ 20–60 с, більшість часу — тест швидкості на 3840×5760)
         python selftest_lasso.py --quick  (без тесту швидкості)
by malysh
"""
from __future__ import annotations

import math
import sys
import time

import numpy as np

from lasso_core import MODE_REMOVE, MODE_RESTORE, LassoSession, MaskDoc, Settings
from livewire import EdgeField, WireParams, live_wire

RNG = np.random.default_rng(7)
FAILS: list[str] = []


def check(cond: bool, name: str, detail: str = "") -> None:
    print(("  OK   " if cond else "  FAIL ") + name + (f"  [{detail}]" if detail else ""))
    if not cond:
        FAILS.append(name)


def skin(h, w, base=(205, 160, 140), noise=4.0):
    """«Шкіра»: рівний колір + дрібний шум (імітація пор)."""
    img = np.empty((h, w, 3), np.float32)
    img[:] = base
    n = RNG.normal(0, noise, (h, w)).astype(np.float32)
    img += n[..., None]
    return img


def to_u8(img):
    return np.clip(img, 0, 255).astype(np.uint8)


def drive(sess: LassoSession, pts, step=2.0):
    """Імітація руху миші БЕЗ натиснутої кнопки: клік на першій точці, далі тільки рух."""
    sess.click(*pts[0])
    ms = []
    prev = pts[0]
    for p in pts[1:]:
        d = math.hypot(p[0] - prev[0], p[1] - prev[1])
        if d < step / sess.zoom:
            continue
        t = time.perf_counter()
        sess.move(*p)
        ms.append((time.perf_counter() - t) * 1000)
        prev = p
    return ms


def test_circle_weak_edge():
    print("\n[1] Слабкий край (ΔL≈12) + шум пор; курсор хитається ±6 пікс. від краю")
    H = W = 700
    img = skin(H, W)
    yy, xx = np.mgrid[:H, :W]
    R, cx, cy = 220.0, 350.0, 350.0
    inside = (xx - cx) ** 2 + (yy - cy) ** 2 <= R * R
    img[inside] -= (12, 10, 9)
    field = EdgeField(to_u8(img))
    doc = MaskDoc(np.zeros((H, W), np.uint8))
    sess = LassoSession(field, doc, Settings(width_screen=14))
    t = np.linspace(0, 2 * math.pi * 0.97, 1400)
    wob = 6.0 * np.sin(t * 9)
    pts = [(cx + (R + wob[i]) * math.cos(t[i]), cy + (R + wob[i]) * math.sin(t[i])) for i in range(len(t))]
    drive(sess, pts)
    sess.close()
    poly = sess.polygon().astype(float)
    d_path = np.abs(np.hypot(poly[:, 0] - cx, poly[:, 1] - cy) - R)
    d_trail = np.abs(wob)
    auto = [s for s in sess.segments if s.kind.startswith("auto")]
    seglen = np.mean([len(s.path) for s in auto]) if auto else 0
    check(d_path.mean() < 1.5, "контур лежить на краю, а не на траєкторії курсора",
          f"середня похибка контуру {d_path.mean():.2f} пікс., 95%: {np.percentile(d_path, 95):.2f}; курсора: {d_trail.mean():.2f}")
    check(len(auto) >= 5 and seglen >= 20, "авто-якорі ставляться рідко, а не кожні 4 пікселі",
          f"авто-відрізків {len(auto)}, середня довжина {seglen:.0f} пікс.")
    # Для порівняння: старий підхід — якір на курсорі кожні ~4 пікс., короткий відрізок між ними
    old = []
    a = (int(round(pts[0][0])), int(round(pts[0][1])))
    for p in pts[1:]:
        if math.hypot(p[0] - a[0], p[1] - a[1]) >= 4:
            seg = live_wire(field, a, [p], WireParams(width_px=14)).path
            old.append(seg)
            a = (int(seg[-1][0]), int(seg[-1][1]))
    op = np.concatenate(old).astype(float)
    d_old = np.abs(np.hypot(op[:, 0] - cx, op[:, 1] - cy) - R)
    print(f"       для порівняння: «якір кожні 4 пікс.» → похибка {d_old.mean():.2f} пікс. (≈ рух курсора {d_trail.mean():.2f}) — "
          "тобто лінія просто повторює мишу")
    check(d_path.mean() < 0.5 * d_old.mean(), "новий спосіб суттєво точніший за «якір кожні 4 пікс.»")


def test_neighbor_edge():
    print("\n[2] Сусідній СИЛЬНІШИЙ край за 12 пікс. (інший палець). Чи не перестрибне?")
    H, W = 400, 400
    img = skin(H, W)
    img[:, 200:] -= (8, 7, 6)      # потрібний слабкий край на x=200
    img[:, 212:] -= (40, 35, 30)   # сильний край на x=212
    field = EdgeField(to_u8(img))
    trail = [(200 + 3 * math.sin(y / 9), float(y)) for y in range(40, 360, 2)]
    res = {}
    for width in (6, 25):
        r = live_wire(field, (200, 40), trail, WireParams(width_px=width, trail_weight=0.6))
        res[width] = np.abs(r.path[:, 0] - 200).mean()
    check(res[6] < 2.0, "вузький коридор (6 пікс.) тримає потрібний слабкий край", f"середня відстань {res[6]:.2f} пікс.")
    print(f"       для порівняння: широкий коридор (25 пікс.) → {res[25]:.2f} пікс. від потрібного краю"
          f" ({'ПЕРЕСКОЧИВ на сильний край — тому ширину треба зменшувати біля пальців' if res[25] > 6 else 'не перескочив'})")


def test_no_edge():
    print("\n[3] Краю немає взагалі (тільки шум): шлях не має блукати")
    H, W = 400, 400
    field = EdgeField(to_u8(skin(H, W)))
    trail = [(50 + x, 200 + 10 * math.sin(x / 30)) for x in np.arange(0, 300, 2.0)]
    width = 10
    r = live_wire(field, (50, 200), trail, WireParams(width_px=width, trail_weight=0.6))
    tr = np.asarray(trail)
    d = np.min(np.hypot(r.path[:, None, 0] - tr[None, :, 0], r.path[:, None, 1] - tr[None, :, 1]), axis=1)
    check(d.max() <= width + 1, "шлях не виходить за коридор", f"макс. відстань від руху миші {d.max():.1f} ≤ {width + 1}")
    check(d.mean() <= 3.0, "без краю шлях іде вздовж руху миші", f"середня {d.mean():.2f} пікс.; частка «на краю» {r.edge_share:.0%}")


def test_mask_flow():
    print("\n[4] Повний сценарій: живіт (маска мами) + рука дитини, що помилково в масці")
    H, W = 600, 600
    img = skin(H, W, noise=3)
    yy, xx = np.mgrid[:H, :W]
    belly = (xx - 300) ** 2 / 230 ** 2 + (yy - 330) ** 2 / 250 ** 2 <= 1
    hand = (xx - 300) ** 2 / 70 ** 2 + (yy - 250) ** 2 / 45 ** 2 <= 1
    img[hand] += (10, 4, 2)               # рука трохи інша за тоном — слабкий край
    mask = (belly * 255).astype(np.uint8)  # модель включила руку в маску мами
    field = EdgeField(to_u8(img))
    doc = MaskDoc(mask)
    sess = LassoSession(field, doc, Settings(width_screen=12))
    t = np.linspace(0, 2 * math.pi * 0.96, 900)
    pts = [(300 + (70 + 4 * math.sin(9 * a)) * math.cos(a), 250 + (45 + 4 * math.sin(9 * a)) * math.sin(a)) for a in t]
    drive(sess, pts)
    before = doc.cur.copy()
    ok = sess.close()
    check(ok and sess.state == sess.PREVIEW, "Enter замикає контур і показує перегляд")
    check(np.array_equal(doc.cur, before), "до підтвердження маска НЕ змінена")
    n_prev = sess.preview.n_changed
    n = sess.confirm()
    check(n == n_prev and n > 0, "підтвердження змінює рівно те, що було показано червоним", f"{n} пікс.")
    poly_region = np.zeros((H, W), bool)
    op = sess.log[-1]
    x0, y0, x1, y1 = op["bbox"]
    ch = doc.undo_stack[-1]
    poly_region[ch.y0:ch.y1, ch.x0:ch.x1] = ch.region
    diff = doc.cur != before
    check(not np.any(diff & ~poly_region), "поза контуром не змінено жодного пікселя")
    hand_removed = np.count_nonzero((doc.cur == 0) & hand) / np.count_nonzero(hand)
    belly_lost = np.count_nonzero((doc.cur == 0) & belly & ~hand)
    check(hand_removed > 0.97, "руку прибрано з маски", f"{hand_removed:.1%}")
    check(belly_lost < 0.02 * np.count_nonzero(hand), "живіт майже не зачеплено", f"втрачено {belly_lost} пікс. живота (межа ±1–2 пікс.)")
    sess.undo()
    check(np.array_equal(doc.cur, before), "Ctrl+Z повертає маску байт-у-байт")
    sess.redo()
    check(np.count_nonzero(doc.cur != before) == n, "Ctrl+Y повторює")
    # режим «повернути з початкової маски»
    sess.s.mode = MODE_RESTORE
    check(sess.restore_last(), "R повертає останній контур")
    n2 = sess.confirm()
    check(np.array_equal(doc.cur, doc.orig), "режим «повернути» відновлює саме початкову маску моделі", f"{n2} пікс.")
    sess.s.mode = MODE_REMOVE
    # Backspace + скасування
    sess.click(100, 100)
    sess.move(140, 110)
    sess.move(180, 130)
    sess.backspace()
    sess.backspace()
    check(sess.state == sess.IDLE, "Backspace прибирає відрізки, потім скасовує контур")
    # м'якість краю лише всередину
    sess.s.feather_px = 3
    sess.restore_last()
    sess.s.mode = MODE_REMOVE
    sess.refresh_preview()
    pv = sess.preview
    check(pv is not None and not np.any(pv.changed & ~pv.region), "м'який край не виходить за контур")
    sess.cancel()


def test_real_photo_smoke():
    print("\n[5] Справжнє фото з набору scikit-image (кава) — лише «чи не ламається», НЕ оцінка якості")
    try:
        from skimage import data
        rgb = data.coffee()
    except Exception as e:  # noqa: BLE001
        print("       пропущено:", e)
        return
    field = EdgeField(np.ascontiguousarray(rgb))
    # обвід краю блюдця: грубе коло навколо чашки
    cx, cy, R = 300, 210, 190
    t = np.linspace(0, 2 * math.pi * 0.95, 600)
    trail = [(cx + R * math.cos(a), cy + 0.8 * R * math.sin(a)) for a in t]
    r = live_wire(field, (int(trail[0][0]), int(trail[0][1])), trail[:120], WireParams(width_px=15))
    check(len(r.path) > 10, "шлях знайдено на справжньому фото", f"{len(r.path)} точок, {r.ms:.0f} мс, на краю {r.edge_share:.0%}")


def test_speed():
    print("\n[6] Швидкість на 3840×5760 (як ваші фото); один рух миші = один розрахунок")
    H, W = 5760, 3840
    small = RNG.normal(0, 18, (H // 8, W // 8)).astype(np.float32)
    import cv2
    base = cv2.resize(small, (W, H), interpolation=cv2.INTER_CUBIC)
    img = np.empty((H, W, 3), np.uint8)
    for c, v in enumerate((200, 160, 140)):
        img[:, :, c] = np.clip(base + v + RNG.normal(0, 3, (H, W)).astype(np.float32), 0, 255)
    t = time.perf_counter()
    field = EdgeField(img)
    doc = MaskDoc(np.zeros((H, W), np.uint8))
    print(f"       підготовка: {(time.perf_counter() - t) * 1000:.0f} мс (карта країв рахується плитками по ходу)")
    for zoom in (0.25, 1.0, 4.0):
        sess = LassoSession(field, doc, Settings())
        sess.zoom = zoom
        L = 1500 / max(zoom, 0.5)
        pts = [(1900 + L / 2 * math.cos(a), 2900 + L / 3 * math.sin(a)) for a in np.linspace(0, math.pi, 3000)]
        ms = np.asarray(drive(sess, pts, step=3.0))
        print(f"       збільшення {zoom * 100:>4.0f} %: рухів {len(ms)}, медіана {np.median(ms):.1f} мс, "
              f"95% {np.percentile(ms, 95):.1f} мс, макс {ms.max():.0f} мс; авто-якорів {sess.stats['auto']}")
        check(np.median(ms) < 40, f"плавно при {zoom * 100:.0f} %", "медіана < 40 мс")


def test_pause_and_recovery():
    print("\n[7] Пауза: стрибок курсора, вихід за вікно, зсув фото; повернення і виправлення")
    H, W = 400, 400
    img = skin(H, W)
    img[:, 200:] -= (30, 25, 20)
    field = EdgeField(to_u8(img))
    doc = MaskDoc(np.full((H, W), 255, np.uint8))
    sess = LassoSession(field, doc, Settings(width_screen=10))
    sess.zoom = 2.0
    pts = [(200 + 2 * math.sin(y / 7), float(y)) for y in np.arange(40, 200, 1.0)]
    drive(sess, pts, step=1.0)
    n_seg = len(sess.segments)
    sess.move(380, 380)  # різкий стрибок (як повернення курсора у вікно в іншому місці)
    check(sess.paused, "різкий стрибок курсора → пауза", sess.message[:60])
    check(len(sess.segments) == n_seg and sess.live is None, "під час паузи нічого не закріплюється і живої лінії немає")
    sess.move(300, 300)
    sess.move(250, 250)
    check(len(sess.segments) == n_seg, "рух під час паузи ігнорується")
    sess.click(350, 350)
    check(sess.paused, "клік ДАЛЕКО від кінця лінії паузу не знімає")
    a = sess.anchor
    sess.click(a[0] + 3, a[1] + 2)
    check(not sess.paused, "клік біля кінця лінії — продовжуємо")
    drive_more = [(200 + 2 * math.sin(y / 7), float(y)) for y in np.arange(a[1], 300, 1.0)]
    for p in drive_more:
        sess.move(*p)
    check(len(sess.segments) > n_seg, "після продовження лінія знову закріплюється сама")
    # помилкова частина: Backspace прибирає відрізки з кінця
    k = len(sess.segments)
    sess.pause("тест")
    sess.backspace()
    check(len(sess.segments) == k - 1 and sess.paused, "Backspace під час паузи прибирає відрізок і лишає паузу")
    # Enter під час паузи — замикає від останньої закріпленої точки (окремий контур із 3 сторін)
    sess.cancel()
    sess.click(150, 100)
    sess.click(250, 100, straight=True)
    sess.click(250, 180, straight=True)
    sess.click(150, 180, straight=True)
    sess.move(170, 170)
    sess.pause("тест")
    sess.close()
    check(sess.state == sess.PREVIEW and np.array_equal(doc.cur, doc.orig), "Enter під час паузи замикає; маска ще не змінена")
    sess.reopen()
    check(sess.state == sess.TRACING and sess.paused, "E (редагувати) повертає контур у паузі, без стрибків")
    sess.cancel()
    # зсув/вихід за вікно — пауза
    sess.click(200, 50)
    sess.move(201, 60)
    sess.pause("курсор вийшов за межі фото/вікна")
    check(sess.paused and "вийшов" in sess.message, "вихід курсора за вікно → пауза з поясненням")
    sess.cancel()
    check(sess.state == sess.IDLE and np.array_equal(doc.cur, doc.orig), "Esc скасовує; маска не змінена")


def test_files_safety():
    print("\n[8] Файли: вихідна маска не перезаписується, наявний _fixed.png не чіпається, кольоровий перегляд відхиляється")
    import hashlib
    import os
    import tempfile
    from PIL import Image
    from lasso_core import load_mask, save_result
    from extract_mask import extract, overlay_like_tests
    d = tempfile.mkdtemp()
    H, W = 120, 160
    m = np.zeros((H, W), np.uint8)
    m[20:100, 30:130] = 255
    mp = os.path.join(d, "мама.png")
    Image.fromarray(m).save(mp)
    h0 = hashlib.sha256(open(mp, "rb").read()).hexdigest()
    old_fixed = os.path.join(d, "мама_fixed.png")
    open(old_fixed, "wb").write(b"old")
    img = to_u8(skin(H, W))
    field = EdgeField(img)
    doc = MaskDoc(load_mask(mp)[0])
    sess = LassoSession(field, doc, Settings())
    sess.click(40, 30)
    sess.move(80, 30, straight=True)
    sess.click(80, 30, straight=True)
    sess.click(80, 70, straight=True)
    sess.click(40, 70, straight=True)
    sess.close()
    sess.confirm()
    out = save_result(doc, sess, mp, "фото.jpg")
    check(hashlib.sha256(open(mp, "rb").read()).hexdigest() == h0, "вихідна маска байт-у-байт та сама")
    check(open(old_fixed, "rb").read() == b"old", "наявний мама_fixed.png не перезаписано")
    check(out.endswith("мама_fixed_2.png") and os.path.exists(out + ".session.json"), "новий файл з новою назвою", os.path.basename(out))
    saved = np.asarray(Image.open(out))
    check(np.array_equal(saved, doc.cur), "збережено саме поточну маску")
    out2 = save_result(doc, sess, mp, "фото.jpg")
    check(out2 != out and np.array_equal(np.asarray(Image.open(out)), saved), "повторне збереження — ще один новий файл")
    # кольоровий перегляд як маска — відмова
    ov = overlay_like_tests(img, m > 0)
    ovp = os.path.join(d, "1_BEFORE.png")
    Image.fromarray(ov).save(ovp)
    try:
        load_mask(ovp)
        ok = False
    except ValueError:
        ok = True
    check(ok, "1_BEFORE.png не можна випадково взяти як маску (відмова з поясненням)")
    # точне відновлення маски з перегляду, фото у JPG з EXIF-поворотом
    ph = os.path.join(d, "фото.jpg")
    pil = Image.fromarray(img)
    exif = pil.getexif()
    exif[0x0112] = 6   # поворот на 90°
    pil.save(ph, quality=90, exif=exif)
    from extract_mask import photo_as_tests_see_it
    seen = photo_as_tests_see_it(ph)
    mm = np.zeros(seen.shape[:2], bool)
    mm[10:90, 20:70] = True
    Image.fromarray(overlay_like_tests(seen, mm)).save(ovp)
    got, rep = extract(ph, ovp)
    check(got is not None and np.array_equal(got, mm), "маска з 1_BEFORE.png відновлена ТОЧНО (JPG + EXIF-поворот)", rep[-1])
    bad = overlay_like_tests(seen, mm)
    bad[0, 0] = (1, 2, 3)
    Image.fromarray(bad).save(ovp)
    got, rep = extract(ph, ovp)
    check(got is None, "якщо перегляд не збігається з формулою — маска НЕ зберігається", rep[-1][:50])


def test_parse_result():
    print("\n[9] Читання result.txt тесту 1.9.2")
    import os
    import tempfile
    from replay_result import parse_result
    txt = "\n".join([
        "Retouch Studio magnetic edge test 1.9.2",
        "Original photo=3840x5760, baseline image=(1067, 1600), face on baseline=(500, 300)",
        "Actions:",
        "  auto_anchor=(100, 200) radius=45 fallback_straight=False",
        "  auto_anchor=(107, 201) radius=45 fallback_straight=True",
        "  auto_anchor=(114, 203) radius=45 fallback_straight=False",
        "  preview anchors=4 radius=45 fallback_closing=False affected=1234",
        "  CONFIRMED removed=1200",
        "  auto_anchor=(500, 500) radius=30 fallback_straight=False",
        "  auto_anchor=(510, 500) radius=30 fallback_straight=False",
        "  auto_anchor=(510, 510) radius=30 fallback_straight=False",
    ])
    p = os.path.join(tempfile.mkdtemp(), "result-17.txt")
    open(p, "w", encoding="utf-8").write(txt)
    size, cs = parse_result(p)
    check(size == (3840, 5760) and len(cs) == 2, "розмір фото і 2 контури", f"{size}, {len(cs)}")
    check(cs[0]["points"][1] == (107, 201) and cs[0]["fallback"] == 1 and cs[0]["confirmed"], "точки, прямі відрізки, підтвердження")
    check(not cs[1]["closed"], "незамкнений останній контур розпізнано")


if __name__ == "__main__":
    t0 = time.time()
    test_circle_weak_edge()
    test_neighbor_edge()
    test_no_edge()
    test_mask_flow()
    test_real_photo_smoke()
    test_pause_and_recovery()
    test_files_safety()
    test_parse_result()
    if "--quick" not in sys.argv:
        test_speed()
    print(f"\nГотово за {time.time() - t0:.0f} с. " + ("ВСЕ ОК / ALL OK" if not FAILS else f"ПРОВАЛЕНО / FAILED: {len(FAILS)} → {FAILS}"))
    sys.exit(1 if FAILS else 0)
