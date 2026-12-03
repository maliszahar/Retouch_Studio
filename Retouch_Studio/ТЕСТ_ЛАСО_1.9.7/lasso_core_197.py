# -*- coding: utf-8 -*-
"""
lasso_core.py — уся логіка інструмента БЕЗ вікна (щоб її можна було тестувати автоматично).

  MaskDoc       — маска: початкова (тільки читання) + поточна, скасування/повтор ЛИШЕ латками
                  в межах підтвердженої ділянки. Решта маски ніколи не перераховується.
  LassoSession  — стан контуру: клік → рух → (авто-якорі) → Enter → червоний перегляд → підтвердження.
  Viewport      — збільшення/зсув (до 6400 %).
  render()      — малює кадр у numpy (Tk лише показує готову картинку).

by malysh
"""
from __future__ import annotations

import json
import math
import time
from collections import deque
from dataclasses import dataclass, field as dc_field

import cv2
import numpy as np
from PIL import Image, ImageOps

from livewire_197 import (EdgeField, EdgeParams, WireParams, common_prefix_len, live_wire,
                      path_length, straight_path)

MODE_REMOVE = "remove"    # прибрати з маски (червоне)
MODE_RESTORE = "restore"  # повернути лише з початкової маски
MODE_ADD = "add"          # додати також за межами початкової маски


def _ms_stats(ms: list[float]) -> dict:
    """Медіана / 95 % / максимум часу розрахунку лінії — реальний замір на машині користувачки."""
    if not ms:
        return {"n": 0}
    a = np.asarray(ms)
    return {"n": int(a.size), "median": round(float(np.median(a)), 1),
            "p95": round(float(np.percentile(a, 95)), 1), "max": round(float(a.max()), 1)}


def _num(n: int) -> str:
    """1234567 → «1 234 567»."""
    return f"{n:,}".replace(",", " ")


# ───────────────────────────── файли ─────────────────────────────

def load_photo(path: str, exif: str = "auto", mask_size: tuple[int, int] | None = None):
    """Фото → RGB uint8. exif: 'auto' | 'on' | 'off'. Повертає (rgb, опис_повороту)."""
    im = Image.open(path)
    im.load()
    raw_size = im.size
    tr = ImageOps.exif_transpose(im)
    use_tr = True
    if exif == "off":
        use_tr = False
    elif exif == "auto" and mask_size is not None:
        if raw_size == mask_size and tr.size != mask_size:
            use_tr = False
    img = tr if use_tr else im
    note = "EXIF-поворот застосовано" if (use_tr and tr is not im and raw_size != tr.size) else "без повороту"
    return np.ascontiguousarray(np.asarray(img.convert("RGB"))), note


def read_mask_size(path: str) -> tuple[int, int]:
    with Image.open(path) as m:
        return m.size


def load_mask(path: str) -> tuple[np.ndarray, str]:
    """Маска → uint8 (0 = не мама, 255 = мама). PNG сірий / з альфою / 16 біт."""
    m = Image.open(path)
    m.load()
    note = m.mode
    if m.mode in ("RGBA", "LA", "PA") or (m.mode == "P" and "transparency" in m.info):
        a = np.asarray(m.convert("RGBA"))[:, :, 3]
        note += " → взято альфа-канал"
        return np.ascontiguousarray(a), note
    if m.mode in ("I;16", "I;16B", "I;16L", "I"):
        a = np.asarray(m).astype(np.float64)
        mx = 65535.0 if a.max() > 255 else 255.0
        note += " → переведено у 8 біт"
        return np.ascontiguousarray(np.clip(a / mx * 255.0 + 0.5, 0, 255).astype(np.uint8)), note
    if m.mode == "1":
        return np.ascontiguousarray(np.asarray(m.convert("L"))), note
    if m.mode != "L":
        rgb = np.asarray(m.convert("RGB"))
        if not (np.array_equal(rgb[:, :, 0], rgb[:, :, 1]) and np.array_equal(rgb[:, :, 1], rgb[:, :, 2])):
            raise ValueError("Це кольорове зображення, а не чорно-біла маска (схоже на перегляд 1_BEFORE.png "
                             "із зеленою накладкою). Спершу запустіть 1_EXTRACT_MASK.bat — він точно витягне "
                             "маску з 1_BEFORE.png і фото.")
        note += " → сірі пікселі збережені як RGB"
        return np.ascontiguousarray(rgb[:, :, 0]), note
    return np.ascontiguousarray(np.asarray(m)), note


def unique_output_path(mask_path: str) -> str:
    """Ніколи не перезаписуємо вихідну маску: <назва>_fixed.png, _fixed_2.png, …"""
    import os
    base, _ = os.path.splitext(mask_path)
    cand = base + "_fixed.png"
    k = 2
    while os.path.exists(cand):
        cand = f"{base}_fixed_{k}.png"
        k += 1
    return cand


# ───────────────────────────── маска ─────────────────────────────

@dataclass
class Change:
    x0: int
    y0: int
    x1: int
    y1: int
    region: np.ndarray    # bool (h,w) — що всередині контуру
    before: np.ndarray    # uint8 (h,w)
    after: np.ndarray     # uint8 (h,w)
    mode: str
    op_index: int = -1    # номер запису в журналі операцій

    @property
    def changed(self) -> np.ndarray:
        return self.before != self.after

    @property
    def n_changed(self) -> int:
        return int(np.count_nonzero(self.changed))


class MaskDoc:
    def __init__(self, mask: np.ndarray, max_undo: int = 200):
        assert mask.dtype == np.uint8 and mask.ndim == 2
        self.orig = mask.copy()
        self.orig.flags.writeable = False
        self.cur = mask.copy()
        self.h, self.w = mask.shape
        self.undo_stack: list[Change] = []
        self.redo_stack: list[Change] = []
        self.version = 0
        self.saved_version = 0
        self.max_undo = max_undo

    @property
    def dirty(self) -> bool:
        return self.version != self.saved_version

    def polygon_region(self, poly: np.ndarray):
        """Контур (N,2 x,y) → (x0,y0,x1,y1, bool-ділянка). Межа контуру входить у ділянку."""
        x0 = max(0, int(poly[:, 0].min()))
        y0 = max(0, int(poly[:, 1].min()))
        x1 = min(self.w, int(poly[:, 0].max()) + 1)
        y1 = min(self.h, int(poly[:, 1].max()) + 1)
        if x1 <= x0 or y1 <= y0:
            return None
        canvas = np.zeros((y1 - y0, x1 - x0), np.uint8)
        local = (poly - (x0, y0)).astype(np.int32).reshape(-1, 1, 2)
        cv2.fillPoly(canvas, [local], 255, cv2.LINE_8)
        cv2.polylines(canvas, [local], True, 255, 1, cv2.LINE_8)
        return x0, y0, x1, y1, canvas > 0

    def preview(self, poly: np.ndarray, mode: str, feather_px: float = 0.0) -> Change | None:
        r = self.polygon_region(poly)
        if r is None:
            return None
        x0, y0, x1, y1, region = r
        before = self.cur[y0:y1, x0:x1].copy()
        if feather_px > 0:
            # пом'якшення ТІЛЬКИ всередину контуру: за межею контуру нічого не змінюється
            dt = cv2.distanceTransform(np.pad(region.astype(np.uint8), 1), cv2.DIST_L2, 3)[1:-1, 1:-1]
            alpha = np.clip(dt / float(feather_px), 0.0, 1.0)
        else:
            alpha = region.astype(np.float32)
        if mode == MODE_REMOVE:
            after = np.rint(before.astype(np.float32) * (1.0 - alpha)).astype(np.uint8)
        elif mode == MODE_RESTORE:
            src = self.orig[y0:y1, x0:x1].astype(np.float32)
            after = np.maximum(before, np.rint(src * alpha).astype(np.uint8))
        elif mode == MODE_ADD:
            after = np.maximum(before, np.rint(255.0 * alpha).astype(np.uint8))
        else:
            raise ValueError(f"Невідомий режим: {mode}")
        after[~region] = before[~region]  # гарантія: поза контуром — байт-у-байт як було
        return Change(x0, y0, x1, y1, region, before, after, mode)

    def apply(self, ch: Change) -> None:
        cur = self.cur[ch.y0:ch.y1, ch.x0:ch.x1]
        if not np.array_equal(cur, ch.before):  # маску змінили після перегляду — перегляд застарів
            raise RuntimeError("Перегляд застарів: маска змінилась. Натисніть Enter ще раз.")
        cur[...] = ch.after
        self.undo_stack.append(ch)
        if len(self.undo_stack) > self.max_undo:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        self.version += 1

    def undo(self) -> Change | None:
        if not self.undo_stack:
            return None
        ch = self.undo_stack.pop()
        self.cur[ch.y0:ch.y1, ch.x0:ch.x1] = ch.before
        self.redo_stack.append(ch)
        self.version += 1
        return ch

    def redo(self) -> Change | None:
        if not self.redo_stack:
            return None
        ch = self.redo_stack.pop()
        self.cur[ch.y0:ch.y1, ch.x0:ch.x1] = ch.after
        self.undo_stack.append(ch)
        self.version += 1
        return ch


# ───────────────────────────── контур ─────────────────────────────

@dataclass
class Settings:
    width_screen: float = 15.0       # «ширина пошуку краю» у пікселях ЕКРАНА (збільшили фото → коридор вужчий у фото)
    trail_weight: float = 0.6        # тяжіння до руху миші
    magnet: bool = True              # False → тільки прямі відрізки по кліках (полігональне ласо)
    auto_anchor: bool = True         # False → якорі тільки кліками (класичні «ножиці»)
    freeze_screen: float = 30.0      # мінімальна довжина авто-відрізка (пікселі екрана)
    max_seg_screen: float = 500.0    # довший живий шлях примусово закріплюється
    stable_n: int = 5                # скільки оновлень поспіль шлях має не мінятись, щоб закріпитись
    snap_screen: float = 4.0         # радіус «притягування» кліку до краю (пікселі екрана)
    close_screen: float = 10.0       # клік ближче за це до старту — замикає контур
    max_jump_screen: float = 80.0    # рух курсора більший за це між двома подіями = «стрибок» → пауза
    resume_screen: float = 15.0      # після паузи продовжити можна кліком не далі за це від кінця лінії
    feather_px: float = 0.0          # м'якість краю всередину (пікселі фото)
    mode: str = MODE_REMOVE
    edge: EdgeParams = dc_field(default_factory=EdgeParams)


@dataclass
class Segment:
    path: np.ndarray   # (N,2) x,y, від попереднього якоря до нового включно
    kind: str          # auto | click | straight | close-magnet | close-straight | auto-long


class LassoSession:
    IDLE, TRACING, PREVIEW = "idle", "tracing", "preview"

    def __init__(self, field: EdgeField, doc: MaskDoc, settings: Settings | None = None):
        self.field = field
        self.doc = doc
        self.s = settings or Settings()
        self.zoom = 1.0
        self.log: list[dict] = []
        # Full polygons are retained only for visual feedback during this session.
        # The mask itself and the saved JSON remain the authoritative result.
        self.completed_paths: list[np.ndarray] = []
        self.next_contour_id = 0
        self.message = ""
        self.last_ms = 0.0
        self.last_edge_share = 0.0
        self._reset_contour()
        self.last_contour: dict | None = None

    # ---------- службове ----------
    def _reset_contour(self):
        self.state = self.IDLE
        self.start: tuple[int, int] | None = None
        self.segments: list[Segment] = []
        self.closing: Segment | None = None
        self.trail: list[tuple[float, float]] = []
        self.live: np.ndarray | None = None
        self.live_kind = "auto"
        self.recent: deque = deque(maxlen=max(2, self.s.stable_n))
        self.cursor: tuple[float, float] | None = None
        self.preview: Change | None = None
        self.pending_inversion: int | None = None
        self.stats = {"auto": 0, "auto-long": 0, "click": 0, "straight": 0, "backspace": 0, "pauses": 0}
        self.t_start = None
        self.paused = False
        self.move_ms: list[float] = []   # час розрахунку живої лінії на кожен рух (для журналу)
        self._prev_move: tuple[float, float] | None = None

    def px(self, screen_px: float) -> float:
        """Пікселі екрана → пікселі фото при поточному збільшенні."""
        return screen_px / max(self.zoom, 1e-6)

    def wire_params(self) -> WireParams:
        return WireParams(width_px=max(1.5, self.px(self.s.width_screen)), trail_weight=self.s.trail_weight)

    @property
    def anchor(self) -> tuple[int, int] | None:
        if self.segments:
            p = self.segments[-1].path[-1]
            return int(p[0]), int(p[1])
        return self.start

    def _clip(self, x: float, y: float) -> tuple[float, float]:
        return min(max(x, 0.0), self.field.w - 1.0), min(max(y, 0.0), self.field.h - 1.0)

    def anchors(self) -> list[tuple[int, int]]:
        if self.start is None:
            return []
        return [self.start] + [(int(s.path[-1][0]), int(s.path[-1][1])) for s in self.segments]

    # ---------- дії користувачки ----------
    def click(self, x: float, y: float, straight: bool = False) -> None:
        x, y = self._clip(x, y)
        self.cursor = (x, y)
        if self.state == self.PREVIEW:
            self.message = "Контур уже замкнений: Y — підтвердити, E — редагувати, Esc — скасувати."
            return
        magnet = self.s.magnet and not straight
        if self.state == self.IDLE:
            self.start = self.field.snap(x, y, self.px(self.s.snap_screen)) if magnet else (int(round(x)), int(round(y)))
            self.state = self.TRACING
            self.trail = []
            self.live = None
            self.t_start = time.time()
            self.message = "Ведіть курсор уздовж краю (кнопку НЕ тримати). Enter — замкнути."
            return
        # TRACING
        if self.paused:
            a = self.anchor
            if math.hypot(x - a[0], y - a[1]) <= self.px(self.s.resume_screen):
                self.paused = False
                self.trail = [(x, y)]
                self._prev_move = (x, y)
                self.recent.clear()
                self._recompute()
                self.message = "Продовжуємо. Ведіть курсор уздовж краю."
            else:
                self.message = ("ПАУЗА: клацніть біля КІНЦЯ жовтої лінії (помаранчеве коло), щоб продовжити. "
                                "Backspace — прибрати відрізок, Enter — замкнути, Esc — скасувати.")
            return
        if self._near_start(x, y) and len(self.anchors()) >= 3:
            self.message = "Біля початку: натисніть Enter, щоб замкнути й одразу застосувати."
            return
        a = self.anchor
        p = self.field.snap(x, y, self.px(self.s.snap_screen)) if magnet else (int(round(x)), int(round(y)))
        if p == a:
            return
        if magnet:
            path = live_wire(self.field, a, self.trail + [p], self.wire_params()).path
            kind = "click"
        else:
            path = straight_path(a, p)
            kind = "straight"
        self._commit(path, kind)
        self._recompute()

    def move(self, x: float, y: float, straight: bool = False) -> None:
        x, y = self._clip(x, y)
        self.cursor = (x, y)
        if self.state != self.TRACING or self.paused:
            return
        prev = self._prev_move
        self._prev_move = (x, y)
        if prev is not None and math.hypot(x - prev[0], y - prev[1]) > self.px(self.s.max_jump_screen):
            self.pause("курсор стрибнув (швидкий рух або повернення у вікно)")
            return
        step = max(0.5, self.px(0.75))
        if not self.trail or math.hypot(x - self.trail[-1][0], y - self.trail[-1][1]) >= step:
            self.trail.append((x, y))
        self._recompute(straight)
        if self.live_kind == "auto" and self.s.auto_anchor:
            self._cool()

    def pause(self, reason: str) -> None:
        """Пауза обведення: жива лінія зникає, нічого не закріплюється, поки не клацнуть біля кінця лінії."""
        if self.state != self.TRACING or self.paused:
            return
        self.paused = True
        self.live = None
        self.trail = []
        self.recent.clear()
        self._prev_move = None
        self.stats["pauses"] += 1
        self.message = (f"ПАУЗА ({reason}). Закріплена (жовта) частина збережена. Клацніть біля кінця жовтої лінії "
                        "(помаранчеве коло), щоб продовжити; Backspace — прибрати відрізок; Enter — замкнути.")

    def _recompute(self, straight: bool = False) -> None:
        a = self.anchor
        if self.paused:
            self.live = None
            return
        if a is None or self.cursor is None:
            self.live = None
            return
        end = (int(round(self.cursor[0])), int(round(self.cursor[1])))
        if straight or not self.s.magnet:
            self.live = straight_path(a, end)
            self.live_kind = "straight"
            self.recent.clear()
            return
        trail = self.trail if self.trail else [self.cursor]
        r = live_wire(self.field, a, trail, self.wire_params())
        self.live, self.live_kind = r.path, "auto"
        self.last_ms, self.last_edge_share = r.ms, r.edge_share
        self.move_ms.append(r.ms)

    def _cool(self) -> None:
        """«Охолодження» шляху: частина, що не мінялась кілька оновлень поспіль, закріплюється сама."""
        if self.live is None or len(self.live) < 3:
            return
        self.recent.append(self.live)
        if len(self.recent) < self.recent.maxlen:
            return
        k = common_prefix_len(list(self.recent))
        lmin = max(6.0, self.px(self.s.freeze_screen))
        total = path_length(self.live)
        plen = path_length(self.live[:k]) if k >= 2 else 0.0
        # закріплюємо, лише якщо курсор пішов ДАЛІ за стабільну частину (а не повертається назад)
        if plen >= lmin and total - plen >= 0.5 * lmin:
            self._commit(self.live[:k], "auto")
            self._recompute()
        elif total > max(60.0, self.px(self.s.max_seg_screen)):
            cum = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(self.live.astype(float), axis=0).T))])
            idx = int(np.searchsorted(cum, 0.6 * total))
            self._commit(self.live[:max(2, idx)], "auto-long")
            self._recompute()

    def _commit(self, path: np.ndarray, kind: str) -> None:
        if path is None or len(path) < 2:
            return
        self.segments.append(Segment(np.asarray(path, np.int32).copy(), kind))
        self.stats[kind] = self.stats.get(kind, 0) + 1
        a = self.anchor
        if self.trail:
            t = np.asarray(self.trail)
            i = int(np.argmin(np.hypot(t[:, 0] - a[0], t[:, 1] - a[1])))
            self.trail = self.trail[i + 1:]
        if not self.trail and self.cursor is not None:
            self.trail = [self.cursor]
        self.recent.clear()

    def _near_start(self, x: float, y: float) -> bool:
        if self.start is None:
            return False
        return math.hypot(x - self.start[0], y - self.start[1]) <= self.px(self.s.close_screen)

    def backspace(self) -> None:
        """Undo one contour step; pause so it cannot silently redraw under the cursor."""
        self.stats["backspace"] += 1
        if self.state == self.PREVIEW:
            self.reopen()
        if self.state != self.TRACING:
            self.message = "Немає активного контуру. Ctrl+Z скасовує підтверджену зміну."
            return
        self.pause("крок назад")
        if self.segments:
            self.segments.pop()
            self.message = "Крок контуру скасовано. ПАУЗА: клацніть біля кінця жовтої лінії."
        else:
            self.message = "На початку контуру. Клацніть біля початку, щоб продовжити, або Esc — очистити."
        self.live = None
        self.trail = []
        self.recent.clear()
        self._prev_move = None

    def needs_long_closure(self) -> bool:
        if self.state != self.TRACING or self.start is None or self.anchor is None:
            return False
        has_live = not self.paused and self.live is not None and len(self.live) >= 2 and self.cursor is not None
        if len(self.anchors()) + int(has_live) < 3:
            return False
        end = self.live[-1] if has_live else self.anchor
        return math.hypot(float(end[0]) - self.start[0], float(end[1]) - self.start[1]) > self.px(60)

    def close(self, allow_long: bool = False) -> bool:
        """Preview only; a distant endpoint requires explicit user consent."""
        if self.state != self.TRACING:
            return False
        if self.needs_long_closure() and not allow_long:
            self.message = "Кінець далеко від початку. Наблизьтеся або натисніть Enter для підтвердження замикання."
            return False
        if not self.paused and self.live is not None and len(self.live) >= 2 and self.cursor is not None:
            self._commit(self.live, self.live_kind if self.live_kind != "auto" else "click")
        self.paused = False
        a, s = self.anchor, self.start
        if len(self.anchors()) < 3:
            self.message = "Замало точок для контуру — проведіть хоча б уздовж двох сторін."
            return False
        d = math.hypot(a[0] - s[0], a[1] - s[1])
        wp = self.wire_params()
        if a == s:
            self.closing = None
        elif self.s.magnet and d <= 3.0 * wp.width_px + self.px(self.s.close_screen):
            self.closing = Segment(live_wire(self.field, a, [s], wp).path, "close-magnet")
        else:
            self.closing = Segment(straight_path(a, s), "close-straight")
            if d > self.px(60):
                self.message = "Увага: контур замкнено ПРЯМОЮ лінією (курсор був далеко від старту) — перевірте червоне."
        self.state = self.PREVIEW
        self.live = None
        self._build_preview()
        return self.preview is not None

    def polygon(self) -> np.ndarray | None:
        if self.start is None:
            return None
        parts = [np.asarray([self.start], np.int32)]
        for sg in self.segments:
            parts.append(sg.path[1:])
        if self.closing is not None:
            parts.append(self.closing.path[1:-1])
        return np.concatenate([p for p in parts if len(p)], 0)

    def _build_preview(self) -> None:
        poly = self.polygon()
        self.preview = None
        if poly is None or len(np.unique(poly, axis=0)) < 3:
            self.message = "Контур вироджений — спробуйте ще раз."
            return
        self.preview = self.doc.preview(poly, self.s.mode, self.s.feather_px)
        if self.preview is None:
            return
        n = self.preview.n_changed
        what = {MODE_REMOVE: "прибрано з маски (червоне)", MODE_RESTORE: "повернуто з початкової маски (блакитне)", MODE_ADD: "додано до маски (блакитне)"}[self.s.mode]
        if n == 0:
            self.message = "У контурі немає пікселів, які зміняться. E — редагувати, Esc — скасувати."
        else:
            warning = " УВАГА: замикання прямою — перевірте всю область!" if self.closing is not None and self.closing.kind == "close-straight" else ""
            self.message = f"Буде {what}: {_num(n)} пікс. Y — ПІДТВЕРДИТИ, E — редагувати, Esc — скасувати." + warning

    def refresh_preview(self) -> None:
        """Після зміни режиму / м'якості краю."""
        if self.state == self.PREVIEW:
            self._build_preview()

    def reopen(self) -> None:
        if self.state != self.PREVIEW:
            return
        self.closing = None
        self.preview = None
        # Once the shape is manually edited it becomes a separate new contour.
        self.pending_inversion = None
        self.state = self.TRACING
        self.paused = True   # після повернення продовжуємо лише кліком біля кінця — без несподіваних стрибків
        self.trail = []
        self.recent.clear()
        self._recompute()
        self.message = ("Редагування контуру: Backspace прибирає відрізки з кінця; клік біля кінця жовтої лінії — "
                        "вести далі; Enter — замкнути знову.")

    def _snapshot(self) -> dict:
        return {"start": self.start, "segments": [Segment(s.path.copy(), s.kind) for s in self.segments],
                "closing": Segment(self.closing.path.copy(), self.closing.kind) if self.closing else None,
                "stats": dict(self.stats)}

    def cancel(self) -> None:
        if self.start is not None and self.state == self.PREVIEW:
            self.last_contour = self._snapshot()
        self._reset_contour()
        self.message = "Контур скасовано. R — повернути останній контур."

    def confirm(self) -> int:
        """Y: окреме підтвердження — ТІЛЬКИ тепер маска змінюється, і лише всередині контуру."""
        if self.state != self.PREVIEW or self.preview is None:
            return 0
        ch = self.preview
        n = ch.n_changed
        if n == 0:
            self.message = "Нічого не змінено (у контурі не було що міняти)."
            return 0
        try:
            self.doc.apply(ch)
        except RuntimeError as e:
            self.message = str(e)
            self._build_preview()
            return 0
        ch.op_index = len(self.log)
        contour_id = self.pending_inversion
        if contour_id is None:
            contour_id = self.next_contour_id
            self.next_contour_id += 1
        was_inversion = self.pending_inversion is not None
        poly = self.polygon()
        simple = cv2.approxPolyDP(poly.reshape(-1, 1, 2), 0.5, True).reshape(-1, 2)
        self.log.append({
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "mode": ch.mode, "changed_px": n, "undone": False,
            "contour_id": contour_id, "inversion": was_inversion,
            "bbox": [ch.x0, ch.y0, ch.x1, ch.y1],
            "feather_px": self.s.feather_px,
            "width_screen": self.s.width_screen, "zoom": round(self.zoom, 4),
            "trail_weight": self.s.trail_weight, "edge": self.s.edge.__dict__,
            "segments": dict(self.stats),
            "closing": self.closing.kind if self.closing else None,
            "seconds": round(time.time() - (self.t_start or time.time()), 1),
            "line_ms": _ms_stats(self.move_ms),
            "polygon": simple.astype(int).tolist(),
        })
        self.completed_paths.append(poly.copy())
        self.last_contour = self._snapshot()
        self._reset_contour()
        self.message = f"Застосовано: {_num(n)} пікс. Контур видно; можна обводити наступний. Ctrl+Z — скасувати."
        return n

    def active_contours(self) -> list[tuple[int, int]]:
        """(contour id, latest active operation index), one entry per contour."""
        latest = {}
        for i, op in enumerate(self.log):
            if not op.get("undone", False):
                latest[op.get("contour_id", i)] = i
        return sorted(latest.items())

    def contours_at(self, x: float, y: float) -> list[int]:
        """Return active contours containing the photo-space point (no mask changes)."""
        if not (0 <= x < self.doc.w and 0 <= y < self.doc.h):
            return []
        hits = []
        for contour_id, index in self.active_contours():
            path = self.completed_paths[index]
            if len(path) >= 3 and cv2.pointPolygonTest(path.reshape(-1, 1, 2).astype(np.int32), (float(x), float(y)), False) >= 0:
                hits.append(contour_id)
        return hits

    def begin_inversion(self, contour_id: int) -> bool:
        """Preview the opposite operation inside ONE selected contour, not its complement.

        It is a new correction of the current mask; overlapping regions are shared
        and can therefore change too. Nothing is applied until confirm().
        """
        if self.state != self.IDLE:
            self.message = "Спершу підтвердьте або скасуйте поточний контур."
            return False
        active = dict(self.active_contours())
        if contour_id not in active:
            self.message = "Виберіть підтверджену обводку зі списку."
            return False
        index = active[contour_id]
        old_mode = self.log[index]["mode"]
        if old_mode not in (MODE_ADD, MODE_REMOVE):
            self.message = "Інверсія доступна для «ДОДАТИ» і «ПРИБРАТИ», не для «Повернути»."
            return False
        path = self.completed_paths[index].copy()
        if len(path) < 3:
            self.message = "Цей контур неможливо показати."
            return False
        self._reset_contour()
        self.start = tuple(map(int, path[0]))
        self.segments = [Segment(np.vstack((path, path[:1])), "click")]
        self.s.mode = MODE_REMOVE if old_mode == MODE_ADD else MODE_ADD
        self.pending_inversion = contour_id
        self.state = self.PREVIEW
        self.t_start = time.time()
        self._build_preview()
        if self.preview is not None:
            self.message = "УВАГА: у перетинах з іншими обводками пікселі теж можуть змінитися! " + self.message
        return self.preview is not None

    def restore_last(self) -> bool:
        """R: повернути останній контур (застосований або скасований) — підправити й застосувати ще раз."""
        if self.last_contour is None or self.state != self.IDLE:
            self.message = "Немає збереженого контуру." if self.last_contour is None else "Спершу завершіть поточний контур."
            return False
        lc = self.last_contour
        self._reset_contour()
        self.start = lc["start"]
        self.segments = [Segment(s.path.copy(), s.kind) for s in lc["segments"]]
        self.closing = Segment(lc["closing"].path.copy(), lc["closing"].kind) if lc["closing"] else None
        self.stats = dict(lc["stats"])
        self.t_start = time.time()
        self.state = self.PREVIEW
        self._build_preview()
        return True

    def undo(self) -> None:
        if self.state != self.IDLE:
            self.backspace()
            return
        ch = self.doc.undo()
        if ch is not None and 0 <= ch.op_index < len(self.log):
            self.log[ch.op_index]["undone"] = True
        self.message = "Скасовано останню зміну маски та її обводку." if ch else "Нема чого скасовувати."

    def redo(self) -> None:
        if self.state != self.IDLE:
            self.message = "Спершу підтвердіть або скасуйте поточний контур (Esc)."
            return
        ch = self.doc.redo()
        if ch is not None and 0 <= ch.op_index < len(self.log):
            self.log[ch.op_index]["undone"] = False
        self.message = "Зміну та її обводку повторено." if ch else "Нема чого повторювати."


# ───────────────────────────── перегляд ─────────────────────────────

class Viewport:
    MIN_ZOOM, MAX_ZOOM = 0.02, 64.0

    def __init__(self, img_w: int, img_h: int, cw: int = 1200, ch: int = 800):
        self.iw, self.ih = img_w, img_h
        self.cw, self.ch = cw, ch
        self.zoom, self.x0, self.y0 = 1.0, 0.0, 0.0
        self.fit()

    def resize(self, cw: int, ch: int) -> None:
        cx, cy = self.to_image(self.cw / 2, self.ch / 2)
        self.cw, self.ch = max(50, cw), max(50, ch)
        self.center_on(cx, cy)

    def fit(self) -> None:
        self.zoom = min(self.cw / self.iw, self.ch / self.ih) * 0.97
        self.center_on(self.iw / 2, self.ih / 2)

    def center_on(self, x: float, y: float) -> None:
        self.x0 = x - self.cw / 2 / self.zoom
        self.y0 = y - self.ch / 2 / self.zoom

    def to_image(self, u: float, v: float) -> tuple[float, float]:
        return u / self.zoom + self.x0, v / self.zoom + self.y0

    def to_screen(self, pts: np.ndarray) -> np.ndarray:
        return (np.asarray(pts, np.float64) - (self.x0, self.y0)) * self.zoom

    def zoom_at(self, u: float, v: float, factor: float) -> None:
        x, y = self.to_image(u, v)
        self.zoom = float(np.clip(self.zoom * factor, self.MIN_ZOOM, self.MAX_ZOOM))
        self.x0, self.y0 = x - u / self.zoom, y - v / self.zoom

    def set_zoom(self, z: float, u: float | None = None, v: float | None = None) -> None:
        u = self.cw / 2 if u is None else u
        v = self.ch / 2 if v is None else v
        self.zoom_at(u, v, z / self.zoom)

    def pan(self, du: float, dv: float) -> None:
        self.x0 -= du / self.zoom
        self.y0 -= dv / self.zoom


def build_pyramid(img: np.ndarray, min_side: int = 600) -> list[np.ndarray]:
    lv = [img]
    while min(lv[-1].shape[:2]) > min_side * 2:
        h, w = lv[-1].shape[:2]
        lv.append(cv2.resize(lv[-1], ((w + 1) // 2, (h + 1) // 2), interpolation=cv2.INTER_AREA))
    return lv


@dataclass
class RenderOptions:
    mask_display: str = "tint"       # outline | tint | none
    tint_opacity: float = 0.20      # viewing only, never alters the mask
    show_completed: bool = True    # session contours, never alters the mask
    selected_contour: int | None = None
    show_corridor: bool = True
    show_trail: bool = False


def _warp_level(pyr: list[np.ndarray], vp: Viewport, border):
    k = int(np.clip(math.floor(math.log2(max(1.0 / vp.zoom, 1.0))), 0, len(pyr) - 1))
    f = float(2 ** k)
    z = vp.zoom
    M = np.float32([[f * z, 0, ((f - 1) / 2 - vp.x0) * z], [0, f * z, ((f - 1) / 2 - vp.y0) * z]])
    interp = cv2.INTER_NEAREST if f * z >= 1.0 else cv2.INTER_LINEAR
    return cv2.warpAffine(pyr[k], M, (vp.cw, vp.ch), flags=interp, borderMode=cv2.BORDER_CONSTANT, borderValue=border)


def _warp_patch(patch: np.ndarray, px0: int, py0: int, vp: Viewport) -> np.ndarray:
    z = vp.zoom
    M = np.float32([[z, 0, (px0 - vp.x0) * z], [0, z, (py0 - vp.y0) * z]])
    interp = cv2.INTER_NEAREST if z >= 1.0 else cv2.INTER_LINEAR
    return cv2.warpAffine(patch, M, (vp.cw, vp.ch), flags=interp, borderMode=cv2.BORDER_CONSTANT, borderValue=0)


def _polyline(canvas, pts_img, vp, color, thick, closed=False):
    if pts_img is None or len(pts_img) < 2:
        return
    p = np.rint(vp.to_screen(pts_img)).astype(np.int32).reshape(-1, 1, 2)
    cv2.polylines(canvas, [p], closed, (0, 0, 0), thick + 2, cv2.LINE_AA)
    cv2.polylines(canvas, [p], closed, color, thick, cv2.LINE_AA)


def render(vp: Viewport, photo_pyr, mask_pyr, sess: LassoSession, opt: RenderOptions) -> np.ndarray:
    canvas = _warp_level(photo_pyr, vp, (45, 45, 45))
    m = _warp_level(mask_pyr, vp, 0)
    if opt.mask_display == "tint":
        a = (m.astype(np.float32) / 255.0 * max(0.0, min(1.0, opt.tint_opacity)))[..., None]
        canvas = (canvas * (1 - a) + np.float32([0, 255, 0]) * a).astype(np.uint8)
    elif opt.mask_display == "outline":
        b = (m >= 128).astype(np.uint8)
        edge = (b ^ cv2.erode(b, np.ones((3, 3), np.uint8))).astype(bool)
        canvas[edge] = (0, 230, 255)

    pv = sess.preview
    if pv is not None:
        ch = _warp_patch(pv.changed.astype(np.uint8) * 255, pv.x0, pv.y0, vp)
        a = (ch.astype(np.float32) / 255.0 * 0.6)[..., None]
        col = np.float32([255, 30, 30]) if pv.mode == MODE_REMOVE else np.float32([0, 200, 255])
        canvas = (canvas * (1 - a) + col * a).astype(np.uint8)

    # Draw approved session outlines behind the active yellow/magenta contour.
    # A contour is only an edit boundary, not necessarily the current mask edge.
    if opt.show_completed:
        for contour_id, index in sess.active_contours():
            op, path = sess.log[index], sess.completed_paths[index]
            selected = opt.selected_contour == contour_id
            colour = (255, 255, 255) if selected else ((255, 110, 110) if op["mode"] == MODE_REMOVE else (80, 210, 255))
            _polyline(canvas, path, vp, colour, 2 if selected else 1, closed=True)


    thick = 2 if vp.zoom >= 2 else 1
    for sg in sess.segments:
        _polyline(canvas, sg.path, vp, (255, 215, 0) if sg.kind != "straight" else (255, 150, 0), thick)
    if sess.closing is not None:
        _polyline(canvas, sess.closing.path, vp, (255, 215, 0) if sess.closing.kind == "close-magnet" else (255, 150, 0), thick)
    if sess.live is not None:
        _polyline(canvas, sess.live, vp, (255, 60, 255) if sess.live_kind == "auto" else (255, 150, 0), thick)
    if opt.show_trail and sess.trail:
        for q in np.rint(vp.to_screen(sess.trail)).astype(int):
            cv2.circle(canvas, tuple(q), 1, (200, 200, 200), -1)
    for i, q in enumerate(np.rint(vp.to_screen(sess.anchors())).astype(int) if sess.start else []):
        if i == 0:
            cv2.circle(canvas, tuple(q), int(sess.s.close_screen), (0, 0, 0), 3, cv2.LINE_AA)
            cv2.circle(canvas, tuple(q), int(sess.s.close_screen), (0, 255, 120), 1, cv2.LINE_AA)
        else:
            cv2.rectangle(canvas, (q[0] - 2, q[1] - 2), (q[0] + 2, q[1] + 2), (0, 0, 0), -1)
            cv2.rectangle(canvas, (q[0] - 1, q[1] - 1), (q[0] + 1, q[1] + 1), (255, 255, 255), -1)
    if sess.paused and sess.anchor is not None:
        q = tuple(np.rint(vp.to_screen([sess.anchor])[0]).astype(int))
        rr = int(sess.s.resume_screen)
        cv2.circle(canvas, q, rr, (0, 0, 0), 4, cv2.LINE_AA)
        cv2.circle(canvas, q, rr, (255, 140, 0), 2, cv2.LINE_AA)
    if opt.show_corridor and sess.cursor is not None and sess.state != LassoSession.PREVIEW and not sess.paused:
        c = tuple(np.rint(vp.to_screen([sess.cursor])[0]).astype(int))
        r = int(round(sess.s.width_screen))
        cv2.circle(canvas, c, r, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.circle(canvas, c, r, (255, 255, 255), 1, cv2.LINE_AA)
    return canvas


# ───────────────────────────── збереження ─────────────────────────────

def save_result(doc: MaskDoc, sess: LassoSession, mask_path: str, photo_path: str, out_path: str | None = None) -> str:
    # 'xb' = створити НОВИЙ файл; якщо такий уже є — помилка, а не перезапис (захист від гонки імен)
    out = out_path or unique_output_path(mask_path)
    while True:
        try:
            with open(out, "xb") as f:
                Image.fromarray(np.ascontiguousarray(doc.cur)).save(f, format="PNG", optimize=False)
            break
        except FileExistsError:
            if out_path:
                raise
            out = unique_output_path(mask_path)
    diff = doc.cur != doc.orig
    # Do not infer undone state from redo_stack: a new edit clears redo_stack,
    # but earlier undone operations must stay marked as undone in the journal.
    ops = [dict(op) for op in sess.log]
    meta = {
        "tool": "Retouch Studio 1.9.7 · Mask Lasso (based on by malysh)",
        "photo": photo_path, "mask_original": mask_path, "mask_fixed": out,
        "size": [doc.w, doc.h],
        "changed_px_total": int(np.count_nonzero(diff)),
        "operations": ops,
    }
    with open(out + ".session.json", "x", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    doc.saved_version = doc.version
    return out
