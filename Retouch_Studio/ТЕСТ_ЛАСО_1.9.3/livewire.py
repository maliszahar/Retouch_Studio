# -*- coding: utf-8 -*-
"""
livewire.py — «магнітне ласо» (Live-Wire / Intelligent Scissors) з КОРИДОРОМ.

Ідея (Mortensen & Barrett, 1995, «Intelligent Scissors»):
  * кожен піксель має «ціну»: на чіткому краї — дешево, на рівній шкірі — дорого;
  * від останньої закріпленої точки (якоря) до курсора шукаємо НАЙДЕШЕВШИЙ шлях
    (алгоритм Дейкстри) — він сам «лягає» на край;
  * чим ДОВШИЙ відрізок між якорями, тим більше свободи у шляху знайти край.
    Саме тому якорі кожні 4 пікселі не працюють: на 4 пікселях шлях фізично
    не може відійти від руху миші — він просто повторює курсор.

Що додано понад класичний Live-Wire (це головне для «пальці на животі»):
  1. КОРИДОР ПОШУКУ (як «Ширина» у Photoshop). Шлях має право йти лише в межах
     W пікселів від реальної траєкторії курсора. Поза коридором — непрохідно.
     Тому шлях НЕ може перескочити на сусідній палець, якщо той далі, ніж W.
  2. ТЯЖІННЯ ДО РУХУ МИШІ. Додаткова ціна за віддаленість від траєкторії.
     Де краю немає (слабкий контраст) — шлях іде вздовж руки користувачки,
     а не «блукає» шумом шкіри.
  3. ЛОКАЛЬНА НОРМАЛІЗАЦІЯ + ПОРІГ КОНТРАСТУ. Слабкий край між рукою і животом
     підсилюється відносно сусідства, але шум пор нижче порогу не підсилюється.
  4. Край рахується в кольорі Lab (яскравість + відтінок), після легкого
     розмиття (пори шкіри на 22 Мп інакше дають сотні «фальшивих країв»).

Залежності: numpy (BSD), opencv (Apache-2.0), scikit-image (BSD-3, MCP_Geometric —
готова швидка Дейкстра на C/Cython). Нічого не завантажується з інтернету,
нейромереж тут немає.

by malysh
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass

import cv2
import numpy as np
from skimage.graph import MCP_Geometric

TILE = 512  # карта країв рахується «плитками» по запиту — без 3-секундного очікування на старті


@dataclass
class EdgeParams:
    """Налаштування «що вважати краєм». Усі значення — для повної роздільності."""
    sigma: float = 1.5          # розмиття перед пошуком краю (пікселі). Більше → менше шуму пор, але кути пальців круглішають
    color_weight: float = 2.0   # вага різниці відтінку (a,b у Lab) відносно яскравості
    min_contrast: float = 3.0   # нижче цього край вважається шумом (одиниці: рівні L 0..255 на піксель)


@dataclass
class WireParams:
    """Налаштування самого «дроту»."""
    width_px: float = 12.0      # півширина коридору в ПІКСЕЛЯХ ФОТО (UI перераховує з пікселів екрана)
    trail_weight: float = 0.6   # тяжіння до руху миші: 0 = тільки край, 3 = майже повторює рух
    edge_power: float = 2.0     # наскільки різко дешевшає сильний край
    eps: float = 0.03           # мінімальна ціна кроку (щоб шлях не робив безглуздих петель)


class EdgeField:
    """Сила краю для кожного пікселя фото, лениво, плитками TILE×TILE."""

    def __init__(self, rgb: np.ndarray, params: EdgeParams | None = None):
        assert rgb.ndim == 3 and rgb.shape[2] == 3 and rgb.dtype == np.uint8
        self.rgb = rgb
        self.h, self.w = rgb.shape[:2]
        self.params = params or EdgeParams()
        self._tiles: dict[tuple[int, int], np.ndarray] = {}

    def set_params(self, params: EdgeParams) -> None:
        self.params = params
        self._tiles.clear()  # нові налаштування → перерахунок плиток при наступному запиті

    def _compute_tile(self, ty: int, tx: int) -> np.ndarray:
        p = self.params
        pad = int(math.ceil(3 * p.sigma)) + 3
        y0, x0 = ty * TILE, tx * TILE
        y1, x1 = min(self.h, y0 + TILE), min(self.w, x0 + TILE)
        py0, px0 = max(0, y0 - pad), max(0, x0 - pad)
        py1, px1 = min(self.h, y1 + pad), min(self.w, x1 + pad)
        crop = self.rgb[py0:py1, px0:px1]
        lab = cv2.cvtColor(crop, cv2.COLOR_RGB2LAB).astype(np.float32)
        mag2 = np.zeros(crop.shape[:2], np.float32)
        for c, wgt in ((0, 1.0), (1, p.color_weight), (2, p.color_weight)):
            ch = lab[:, :, c]
            if p.sigma > 0:
                ch = cv2.GaussianBlur(ch, (0, 0), p.sigma, borderType=cv2.BORDER_REFLECT)
            # Scharr точніший за Собеля для напрямку; /32 → похідна «на 1 піксель»
            gx = cv2.Scharr(ch, cv2.CV_32F, 1, 0, borderType=cv2.BORDER_REFLECT) / 32.0
            gy = cv2.Scharr(ch, cv2.CV_32F, 0, 1, borderType=cv2.BORDER_REFLECT) / 32.0
            mag2 += (wgt * wgt) * (gx * gx + gy * gy)
        mag = np.sqrt(mag2)
        return mag[y0 - py0:y1 - py0, x0 - px0:x1 - px0].copy()

    def get(self, y0: int, y1: int, x0: int, x1: int) -> np.ndarray:
        """Сила краю у прямокутнику [y0:y1, x0:x1] (обрізається межами фото)."""
        y0, x0 = max(0, y0), max(0, x0)
        y1, x1 = min(self.h, y1), min(self.w, x1)
        out = np.empty((y1 - y0, x1 - x0), np.float32)
        for ty in range(y0 // TILE, (y1 - 1) // TILE + 1):
            for tx in range(x0 // TILE, (x1 - 1) // TILE + 1):
                t = self._tiles.get((ty, tx))
                if t is None:
                    t = self._compute_tile(ty, tx)
                    self._tiles[(ty, tx)] = t
                ty0, tx0 = ty * TILE, tx * TILE
                sy0, sy1 = max(y0, ty0), min(y1, ty0 + t.shape[0])
                sx0, sx1 = max(x0, tx0), min(x1, tx0 + t.shape[1])
                out[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = t[sy0 - ty0:sy1 - ty0, sx0 - tx0:sx1 - tx0]
        return out

    def snap(self, x: float, y: float, radius: float) -> tuple[int, int]:
        """Найсильніший край у маленькому колі навколо кліку (щоб якір стояв саме на краю)."""
        xi, yi = int(round(x)), int(round(y))
        xi = min(max(xi, 0), self.w - 1)
        yi = min(max(yi, 0), self.h - 1)
        r = int(round(radius))
        if r < 1:
            return xi, yi
        y0, y1, x0, x1 = yi - r, yi + r + 1, xi - r, xi + r + 1
        g = self.get(y0, y1, x0, x1)
        yy, xx = np.mgrid[max(0, y0):min(self.h, y1), max(0, x0):min(self.w, x1)]
        d2 = (yy - yi) ** 2 + (xx - xi) ** 2
        g = np.where(d2 <= r * r, g - 0.02 * d2, -1e9)  # трохи віддаємо перевагу ближчим точкам
        k = int(np.argmax(g))
        if g.flat[k] < self.params.min_contrast:  # навколо немає справжнього краю — не стрибаємо
            return xi, yi
        return int(xx.flat[k]), int(yy.flat[k])


def straight_path(a: tuple[int, int], b: tuple[int, int]) -> np.ndarray:
    """Пряма лінія піксель-у-піксель (для «ручного» режиму без магніту)."""
    (x0, y0), (x1, y1) = a, b
    n = max(abs(x1 - x0), abs(y1 - y0)) + 1
    xs = np.rint(np.linspace(x0, x1, n)).astype(np.int32)
    ys = np.rint(np.linspace(y0, y1, n)).astype(np.int32)
    return np.stack([xs, ys], 1)


@dataclass
class WireResult:
    path: np.ndarray          # (N,2) int32, (x,y), від якоря до курсора включно
    ms: float                 # час розрахунку
    edge_share: float         # частка шляху, що лежить на «справжньому» краї (>= min_contrast)
    bbox: tuple[int, int, int, int]  # (x0,y0,x1,y1) розрахункової зони — для налагодження


def live_wire(field: EdgeField, anchor: tuple[int, int], trail: list[tuple[float, float]],
              params: WireParams) -> WireResult:
    """
    Найдешевший шлях від anchor до ОСТАННЬОЇ точки trail (= курсор),
    який не виходить з коридору шириною params.width_px навколо траєкторії trail.
    """
    t0 = time.perf_counter()
    W = max(1.0, float(params.width_px))
    pts = np.asarray([anchor] + list(trail), np.float64)
    end = (int(round(pts[-1, 0])), int(round(pts[-1, 1])))
    end = (min(max(end[0], 0), field.w - 1), min(max(end[1], 0), field.h - 1))
    if end == tuple(anchor):
        return WireResult(np.asarray([anchor], np.int32), 0.0, 0.0, (anchor[0], anchor[1], anchor[0] + 1, anchor[1] + 1))

    pad = int(math.ceil(W)) + 2
    x0 = max(0, int(math.floor(pts[:, 0].min())) - pad)
    y0 = max(0, int(math.floor(pts[:, 1].min())) - pad)
    x1 = min(field.w, int(math.ceil(pts[:, 0].max())) + pad + 1)
    y1 = min(field.h, int(math.ceil(pts[:, 1].max())) + pad + 1)
    bw, bh = x1 - x0, y1 - y0

    # 1) траєкторія курсора тонкою лінією → відстань кожного пікселя до неї
    line = np.full((bh, bw), 255, np.uint8)
    poly = np.rint(pts - (x0, y0)).astype(np.int32).reshape(-1, 1, 2)
    cv2.polylines(line, [poly], False, 0, 1, cv2.LINE_8)
    dist = cv2.distanceTransform(line, cv2.DIST_L2, 3)
    corridor = dist <= W

    # 2) сила краю → ціна. Локальна нормалізація всередині коридору, але не нижче порогу контрасту.
    g = field.get(y0, y1, x0, x1)
    inside = g[corridor]
    ref = float(np.percentile(inside, 97)) if inside.size else 1.0
    ref = max(ref, field.params.min_contrast * 2.0)
    gn = np.clip(g / ref, 0.0, 1.0)
    cost = params.eps + (1.0 - gn) ** params.edge_power
    if params.trail_weight > 0:
        cost += params.trail_weight * (dist / W) ** 2
    cost = cost.astype(np.float64)
    cost[~corridor] = np.inf  # поза коридором — непрохідно (MCP трактує inf як стіну)

    s = (anchor[1] - y0, anchor[0] - x0)
    e = (end[1] - y0, end[0] - x0)
    cost[s] = max(cost[s], params.eps) if np.isfinite(cost[s]) else params.eps
    if not np.isfinite(cost[e]):
        cost[e] = 1.0
    mcp = MCP_Geometric(cost, fully_connected=True)
    mcp.find_costs([s], [e], find_all_ends=True)
    try:
        tb = mcp.traceback(e)
    except ValueError:
        tb = None
    if not tb:
        path = straight_path(tuple(anchor), end)
    else:
        arr = np.asarray(tb, np.int32)
        path = np.stack([arr[:, 1] + x0, arr[:, 0] + y0], 1).astype(np.int32)
    on_edge = g[path[:, 1] - y0, path[:, 0] - x0] >= field.params.min_contrast
    ms = (time.perf_counter() - t0) * 1000.0
    return WireResult(path, ms, float(on_edge.mean()) if len(path) else 0.0, (x0, y0, x1, y1))


def path_length(path: np.ndarray) -> float:
    if len(path) < 2:
        return 0.0
    d = np.diff(path.astype(np.float64), axis=0)
    return float(np.sqrt((d * d).sum(1)).sum())


def common_prefix_len(paths: list[np.ndarray]) -> int:
    """Скільки перших точок однакові в УСІХ шляхах (для «охолодження» шляху)."""
    if not paths:
        return 0
    n = min(len(p) for p in paths)
    if n == 0:
        return 0
    ref = paths[0][:n]
    ok = np.ones(n, bool)
    for p in paths[1:]:
        ok &= np.all(p[:n] == ref, axis=1)
    bad = np.flatnonzero(~ok)
    return int(bad[0]) if bad.size else n
