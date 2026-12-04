"""SAM31 Safe Test 1.0.1. Pure validation/export; no Torch or network imports."""
from __future__ import annotations

import hashlib
import json
import math
import uuid
import warnings
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageOps

VERSION = "1.0.1"
UPSTREAM_COMMIT = "31cb7e624e4fe95301b1be1d4e809111593d2e45"
EXPECTED_SHA256 = "0567debeec80ba4ac6369540c6c248025283cb3ff2b92827509e57e2b3541cb6"
DEFAULT_CHECKPOINT = r"D:\model AI fotoshop\sam3.1_multiplex.pt"
ROOT = Path(__file__).resolve().parent
COLORS = [(30, 210, 100), (255, 90, 170), (70, 155, 255), (240, 190, 20)]


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_checkpoint(path):
    path = Path(path).resolve(strict=True)
    if not path.is_file() or path.suffix.lower() != ".pt":
        raise ValueError("Потрібен локальний .pt, не URL і не інша модель.")
    actual = sha256(path)
    if actual != EXPECTED_SHA256:
        raise ValueError(f"SHA-256 НЕ ЗБІГАЄТЬСЯ. Модель не завантажено. Отримано: {actual}")
    return {"sha256": actual, "bytes": path.stat().st_size}


def new_run(root=None):
    parent = (Path(root) if root else ROOT / "results").resolve()
    parent.mkdir(parents=True, exist_ok=True)
    path = parent / (datetime.now().strftime("run_%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:8])
    path.mkdir(exist_ok=False)
    return path


def write_json(path, data):
    path = Path(path)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    temp.replace(path)


def load_photo(path, max_side=2048):
    if max_side not in (1600, 2048, 3072):
        raise ValueError("Для безпечного тесту довга сторона: 1600, 2048 або 3072.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(path) as source:
            if source.width * source.height > 50_000_000:
                raise ValueError("Фото понад 50 Мп: підготуйте окрему меншу копію JPG/PNG.")
            if getattr(source, "n_frames", 1) != 1:
                raise ValueError("Оберіть одне звичайне фото, не анімацію/багатосторінковий файл.")
            image = ImageOps.exif_transpose(source).convert("RGB")
    image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    # Do not carry EXIF/location into exports.
    return Image.fromarray(np.asarray(image).copy())


def validate_prompts(data):
    if not isinstance(data, dict) or set(data) - {"1", "2", "roi"}:
        raise ValueError("Невірна структура точок.")
    result = {}
    for key in ("1", "2"):
        points = data.get(key, [])
        if not isinstance(points, list) or not 1 <= len(points) <= 64:
            raise ValueError("Для мами й дитини потрібно по 1–64 точки, мінімум одна позитивна.")
        clean = []
        for point in points:
            if not isinstance(point, list) or len(point) != 3:
                raise ValueError("Точка має формат [x, y, label].")
            x, y, label = point
            if any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1 for v in (x, y)):
                raise ValueError("Координати точок мають бути нормовані 0..1.")
            if type(label) is not int or label not in (0, 1):
                raise ValueError("Позначка точки: 1 своя ділянка, 0 чужа.")
            clean.append([float(x), float(y), label])
        if not any(p[2] for p in clean):
            raise ValueError("Для кожної людини потрібна хоча б одна позитивна точка.")
        result[key] = clean
    result["roi"] = validate_roi(data.get("roi"))
    return result


def validate_roi(roi):
    if roi is None:
        return None
    if not isinstance(roi, list) or len(roi) != 4 or any(
        type(v) not in (float, int) or not math.isfinite(v) or not 0 <= v <= 1 for v in roi
    ) or roi[0] >= roi[2] or roi[1] >= roi[3]:
        raise ValueError("Ділянка рук: [left,top,right,bottom] у межах 0..1.")
    return roi


def unpack_outputs(outputs, size):
    if not isinstance(outputs, dict):
        raise ValueError("Модель не повернула словник outputs.")
    def array(value):
        if hasattr(value, "detach"):
            value = value.detach().cpu().numpy()
        return np.asarray(value)
    masks = array(outputs["out_binary_masks"]).copy()
    ids = array(outputs["out_obj_ids"]).reshape(-1).copy()
    scores = array(outputs.get("out_probs", np.zeros(len(ids)))).reshape(-1).copy()
    if masks.ndim == 4 and masks.shape[1] == 1:
        masks = masks[:, 0]
    if masks.shape != (len(ids), size[1], size[0]) or len(scores) != len(ids) or len(ids) > 16:
        raise ValueError(f"Неочікувана форма масок {masks.shape}, розмір фото {size}.")
    if len(set(int(v) for v in ids)) != len(ids):
        raise ValueError("Модель повернула повторні object ID.")
    if masks.dtype != np.bool_:
        if not np.isin(masks, (0, 1)).all():
            raise ValueError("Очікували бінарні маски, не logits/невідомий формат.")
    if not np.isfinite(scores).all():
        raise ValueError("Некоректні оцінки впевненості.")
    return ids.astype(int).tolist(), masks.astype(bool), scores.astype(float).tolist()


def overlay(image, masks):
    rgb = np.asarray(image).copy()
    for i, mask in enumerate(masks):
        color = np.array(COLORS[i % len(COLORS)])
        rgb[mask] = (.58 * rgb[mask] + .42 * color).astype(np.uint8)
    return Image.fromarray(rgb)


def export_masks(folder, image, ids, masks, scores, roi=None, roles=None):
    folder = Path(folder)
    folder.mkdir(exist_ok=False)
    masks = np.asarray(masks, dtype=bool)
    w, h = image.size
    union = masks.any(axis=0) if len(masks) else np.zeros((h, w), dtype=bool)
    overlap = (masks.sum(axis=0) > 1) if len(masks) else union.copy()
    Image.fromarray(union.astype(np.uint8) * 255).save(folder / "general_mask.png")
    general_overlay = overlay(image, [union])
    general_overlay.save(folder / "general_overlay.png")
    instances = overlay(image, masks)
    draw = ImageDraw.Draw(instances)
    objects = []
    for i, (obj_id, mask, score) in enumerate(zip(ids, masks, scores)):
        prefix = f"object_{obj_id}"
        alpha = mask.astype(np.uint8) * 255
        Image.fromarray(alpha).save(folder / f"{prefix}_mask.png")
        cutout = image.copy().convert("RGBA")
        cutout.putalpha(Image.fromarray(alpha))
        cutout.save(folder / f"{prefix}_cutout.png")
        ys, xs = np.nonzero(mask)
        if len(xs):
            x, y = int(xs.mean()), int(ys.mean())
            draw.rectangle((x-3, y-3, x+55, y+15), fill="black")
            draw.text((x, y), f"ID {obj_id}", fill=COLORS[i % len(COLORS)])
        objects.append({"id": obj_id, "role_user_supplied": (roles or {}).get(str(obj_id)),
                        "score_model": score, "pixels": int(mask.sum())})
    instances.save(folder / "instances_overlay.png")
    Image.fromarray(overlap.astype(np.uint8) * 255).save(folder / "overlap.png")
    roi = validate_roi(roi)
    if roi:
        box = (int(roi[0]*w), int(roi[1]*h), min(w, max(int(roi[2]*w), int(roi[0]*w)+1)),
               min(h, max(int(roi[3]*h), int(roi[1]*h)+1)))
        image.crop(box).save(folder / "hands_input.png")
        general_overlay.crop(box).save(folder / "hands_general.png")
        instances.crop(box).save(folder / "hands_instances.png")
        for obj_id in ids:
            with Image.open(folder / f"object_{obj_id}_mask.png") as mask:
                mask.crop(box).save(folder / f"hands_object_{obj_id}_mask.png")
    summary = {"objects": objects, "count": len(ids), "general_pixels": int(union.sum()),
               "overlap_pixels": int(overlap.sum()), "size": [w, h], "hands_roi_normalized": roi,
               "warning": "Нуль overlap НЕ доводить правильного розділення рук. SAM 3.1 має власні non-overlap constraints. Обгортка не ділить маски додатково. Загальна маска — union цих instances, не незалежний foreground-прохід. Маски бінарні, не alpha-matting."}
    write_json(folder / "summary.json", summary)
    return summary
