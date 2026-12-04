"""2.0.33 — BiRefNet, сумісність старих ONNX-запитів та незмінене ласо 1.9.8.

Фото та маски передаються через канали процесу, не через файли. CPU явно.
Алгоритми підготовки ONNX перенесено з onnx_200.py; це НЕ нове порівняння.
by malysh
"""
import time
_WORKER_BOOT = time.perf_counter()
from perf_trace import span, emit

import base64
import json
import os
from pathlib import Path
import sys

MAX_PIXELS = 40_000_000
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", str(MAX_PIXELS))

import cv2
import numpy as np
emit("worker.imports", (time.perf_counter() - _WORKER_BOOT) * 1000)

VERSION = "2.0.33"
MODEL_FILES = {"M": "rtmdet-ins_m_640x640.onnx", "X": "rtmdet-ins_x_640x640.onnx"}


def decode(encoded, mode):
    if not isinstance(encoded, str) or not encoded:
        raise ValueError("Порожні дані зображення")
    raw = base64.b64decode(encoded, validate=True)
    buf = np.frombuffer(raw, np.uint8)
    if buf.size == 0:
        raise ValueError("Порожній буфер зображення")
    if mode == "RGB":
        bgr = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError("Не вдалося прочитати RGB-зображення")
        if bgr.shape[0] * bgr.shape[1] > MAX_PIXELS:
            raise ValueError("Зображення перевищує ліміт 40 Мп цієї збірки")
        return np.ascontiguousarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    if mode == "L":
        gray = cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)
        if gray is None:
            raise ValueError("Не вдалося прочитати маску")
        if gray.shape[0] * gray.shape[1] > MAX_PIXELS:
            raise ValueError("Маска перевищує ліміт 40 Мп цієї збірки")
        return np.ascontiguousarray(gray)
    if mode == "RGBA":
        bgra = cv2.imdecode(buf, cv2.IMREAD_UNCHANGED)
        if bgra is None or bgra.ndim != 3 or bgra.shape[2] != 4:
            raise ValueError("Не вдалося прочитати RGBA-накладання")
        if bgra.shape[0] * bgra.shape[1] > MAX_PIXELS:
            raise ValueError("Накладання перевищує ліміт 40 Мп цієї збірки")
        return np.ascontiguousarray(cv2.cvtColor(bgra, cv2.COLOR_BGRA2RGBA))
    raise ValueError("Невідомий режим декодування")


def png(arr):
    data = np.asarray(arr, np.uint8)
    if data.ndim == 3 and data.shape[2] == 3:
        data = cv2.cvtColor(data, cv2.COLOR_RGB2BGR)
    elif data.ndim == 3 and data.shape[2] == 4:
        data = cv2.cvtColor(data, cv2.COLOR_RGBA2BGRA)
    ok, encoded = cv2.imencode(".png", data)
    if not ok:
        raise ValueError("Не вдалося закодувати PNG")
    return base64.b64encode(encoded.tobytes()).decode("ascii")


def head_from_mask(mask):
    """Верхні 22% маски дають реальну ширину й верх голови без впливу витягнутих рук."""
    height, width = mask.shape
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return {"x": 0.45, "y": 0.2, "w": 0.1, "h": 0.1}
    y0, y1 = int(ys.min()), int(ys.max())
    band_h = max(1, round((y1 - y0 + 1) * 0.22))
    top_ys, top_xs = np.nonzero(mask[y0 : min(height, y0 + band_h), :])
    hx0, hx1 = int(top_xs.min()), int(top_xs.max())
    hy1 = y0 + int(top_ys.max())
    return {
        "x": hx0 / width,
        "y": y0 / height,
        "w": max(1, hx1 - hx0 + 1) / width,
        "h": max(1, hy1 - y0 + 1) / height,
    }


def mask_coverage(mask):
    """Консервативна сітка зайнятості для цифр: жоден піксель маски не губиться.

    Звичайне зменшення може загубити тонке волосся/пальці. logical_or.reduceat
    позначає клітину зайнятою, якщо в ній є хоча б один ненульовий піксель.
    """
    height, width = mask.shape
    cols, rows = min(96, width), min(96, height)
    ys = np.arange(rows, dtype=np.int64) * height // rows
    xs = np.arange(cols, dtype=np.int64) * width // cols
    grid = np.logical_or.reduceat(np.logical_or.reduceat(mask > 0, ys, axis=0), xs, axis=1)
    return {"cols": cols, "rows": rows, "width": width, "height": height,
            "cells": ["".join("1" if value else "0" for value in row) for row in grid]}


def _mask_reply(mask):
    # Маска повнорозмірна, лише кольорове накладання для панелі зменшене.
    height, width = mask.shape
    scale = min(1, 1600 / max(height, width))
    small = cv2.resize(mask, (max(1, round(width * scale)), max(1, round(height * scale))),
                       interpolation=cv2.INTER_AREA)
    overlay = np.zeros((*small.shape, 4), np.uint8)
    overlay[:, :, 1] = 255
    overlay[:, :, 3] = (small.astype(np.float32) * .35).astype(np.uint8)
    empty = not bool(mask.any())
    return {
        "mask": png(mask),
        "overlay": png(overlay),
        "width": width,
        "height": height,
        "empty": empty,
        "head": head_from_mask(mask),
        "maskCoverage": mask_coverage(mask),
    }


def mask_reply(mask):
    with span("worker.mask_png_overlay_geometry", width=int(mask.shape[1]), height=int(mask.shape[0])):
        return _mask_reply(mask)


def coverage_reply(general, masks, include_overlay=False):
    """Never assign unknown pixels or resolve ownership conflicts silently."""
    with span("worker.coverage_review"):
        if len(masks) > 20:
            raise ValueError("Понад 20 масок у перевірці покриття.")
        union = np.zeros(general.shape, bool)
        conflict = np.zeros(general.shape, bool)
        for mask in masks:
            if mask.shape != general.shape:
                raise ValueError("Розміри масок перевірки не збігаються.")
            current = (mask > 0) & (general > 0)
            conflict |= union & current
            union |= current
        missing = (general > 0) & ~union
        review = {"unassigned_pixels":int(missing.sum()), "overlap_pixels":int(conflict.sum())}
        if include_overlay:
            height,width = general.shape
            scale=min(1,1600/max(height,width))
            size=(max(1,round(width*scale)),max(1,round(height*scale)))
            # Float area + >0: even a thin unresolved finger must be visible.
            small_missing=cv2.resize(missing.astype(np.float32),size,interpolation=cv2.INTER_AREA)>0
            small_conflict=cv2.resize(conflict.astype(np.float32),size,interpolation=cv2.INTER_AREA)>0
            overlay=np.zeros((size[1],size[0],4),np.uint8)
            overlay[small_missing]=(255,60,90,200)
            overlay[small_conflict]=(255,190,30,200)
            review["overlay"]=png(overlay)
        return review


def input_mask(payload, shape):
    if payload.get("blank") is True:
        return np.zeros(shape, np.uint8)
    mask = decode(payload["mask"], "L")
    if mask.shape != shape:
        raise ValueError("Розміри фото й маски не збігаються")
    return mask


def session(filename):
    with span("worker.onnxruntime_import"):
        import onnxruntime as ort
    path = Path(os.environ.get("RS_WORKFLOW_MODEL_DIR", r"D:\model AI fotoshop")) / filename
    if not path.is_file():
        raise FileNotFoundError("Не знайдено модель: " + str(path))
    with span("worker.session_load", cpu=True, cache_hit=False):
        value = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    return value


def report_progress(value):
    """Показуємо рушію проценти роботи завдання (на панелі — полоска з секундами)."""
    print("RS_WORKFLOW_PROGRESS:" + str(int(value)), flush=True)


def foreground(rgb):
    report_progress(5)
    sess = session("birefnet_portrait.onnx")
    height, width = rgb.shape[:2]
    with span("worker.preprocess", input_side=1024):
        image = cv2.resize(rgb, (1024, 1024)).astype(np.float32) / 255
        image = (image - np.array([.485, .456, .406], np.float32)) / np.array([.229, .224, .225], np.float32)
    with span("worker.inference", cpu=True):
        arr = np.asarray(sess.run(None, {sess.get_inputs()[0].name: np.ascontiguousarray(image.transpose(2, 0, 1)[None])})[0])
    if arr.shape != (1, 1, 1024, 1024) or not np.isfinite(arr).all():
        raise ValueError("Неочікуваний вихід BiRefNet")
    report_progress(50)
    with span("worker.postprocess"):
        arr = arr[0, 0]
        if arr.min() < 0 or arr.max() > 1:
            arr = 1 / (1 + np.exp(-np.clip(arr, -80, 80)))
        mask = (cv2.resize(arr, (width, height)) >= .5).astype(np.uint8) * 255
    report_progress(85)
    return {**mask_reply(mask), "model": "BiRefNet", "device": "CPU",
            "note": "Передній план, не гарантовано лише люди. Внутрішній розмір 1024×1024."}


def instances(rgb, general, model):
    if model not in MODEL_FILES:
        raise ValueError("Виберіть M або X")
    report_progress(10)
    sess = session(MODEL_FILES[model])
    height, width = rgb.shape[:2]
    with span("worker.preprocess", input_side=640):
        scale = min(640 / width, 640 / height)
        nw, nh = max(1, round(width * scale)), max(1, round(height * scale))
        canvas = np.full((640, 640, 3), 114, np.uint8)
        canvas[:nh, :nw] = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), (nw, nh))
        data = (canvas.astype(np.float32) - np.array([103.53, 116.28, 123.675], np.float32)) / np.array([57.375, 57.12, 58.395], np.float32)
    with span("worker.inference", cpu=True):
        dets, labels, masks = sess.run(None, {sess.get_inputs()[0].name: np.ascontiguousarray(data.transpose(2, 0, 1)[None])})
    with span("worker.instances_postprocess_and_exports"):
        dets, labels, masks = np.asarray(dets)[0], np.asarray(labels)[0], np.asarray(masks)
        if masks.ndim == 4:
            masks = masks[0]
        if dets.ndim != 2 or dets.shape[1] < 5 or labels.ndim != 1 or masks.ndim != 3 or not (len(dets) == len(labels) == len(masks)):
            raise ValueError("Неочікувані виходи RTMDet")
        report_progress(40)
        total = len(dets) or 1
        found = []
        for index, (det, label, mask) in enumerate(zip(dets, labels, masks)):
            if int(label) != 0 or not np.isfinite(det).all() or float(det[4]) < .30:
                continue
            if mask.shape != (640, 640) or not np.isfinite(mask).all():
                raise ValueError("Неочікувана маска RTMDet")
            binary = (cv2.resize(mask[:nh, :nw], (width, height)) > .5).astype(np.uint8) * 255
            # Лише явний перетин із підтвердженою загальною маскою, не змішування M/X.
            binary = np.minimum(binary, general)
            if not binary.any():
                continue
            found.append({**mask_reply(binary), "score": float(det[4]), "confirmed": False})
            if len(found) > 20:
                raise ValueError("Понад 20 людей: потрібна окрема підтримка великих груп")
            report_progress(40 + int(45 * (index + 1) / total))
        found.sort(key=lambda p: p["head"]["x"])
    return {"people": found, "model": model, "device": "CPU",
            "note": "640×640 усередині моделі; цифри приблизні, кількість і маски перевірте вручну."}


def find_lasso_dir(root=None):
    base = Path(root) if root is not None else Path(__file__).resolve().parent.parent
    for candidate in (base / "Retouch_Lasso", base / "Retouch_OLD_TESTS" / "Retouch_Lasso"):
        if (candidate / "mask_lasso.py").is_file():
            return candidate
    raise FileNotFoundError("Не знайдено папку Retouch_Lasso поруч із local_engine")


def edit(rgb, mask, blank=False, people_masks=None, selected=None, general=None, skin_only=False):
    """Те саме ядро 1.9.8; буфер рухів і кеш перегляду лише інтегрованого вікна."""
    report_progress(10)
    lasso_dir = find_lasso_dir()
    if str(lasso_dir) not in sys.path:
        sys.path.insert(0, str(lasso_dir))
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    import tkinter as tk
    from tkinter import messagebox, ttk
    import mask_lasso
    from lasso_core import MODE_ADD

    answer = {"cancelled": True}

    from lasso_motion import responsive_app

    from lasso_window import initial_fit_app
    base_app = initial_fit_app(responsive_app(mask_lasso.App))
    if people_masks is not None:
        from lasso_transfer import transfer_app
        base_app = transfer_app(base_app, people_masks, selected, general)

    class MemoryApp(base_app):
        def save(self):
            if self.sess.state != self.sess.IDLE:
                self.sess.message = "Спершу завершіть контур (Enter) або скасуйте (Esc), потім застосовуйте."
                return
            answer.clear()
            answer.update(mask_reply(self.doc.cur))
            if people_masks is not None:
                answer["source_index"] = selected
                answer["peer_masks"] = [mask_reply(m) if i != selected and not np.array_equal(m, people_masks[i]) else None
                                         for i,m in enumerate(self.doc.masks)]
            report_progress(100)
            answer["cancelled"] = False
            self.doc.saved_version = self.doc.version
            self.root.quit()

        def quit(self):
            if self.doc.dirty or self.sess.state != self.sess.IDLE:
                choice = messagebox.askyesnocancel(
                    "Retouch Studio 2.0.33",
                    "Маску змінено. Застосувати ці правки у плагіні перед закриттям?\n\n"
                    "Так — передати маску у плагін\n"
                    "Ні — повернутися без цих правок\n"
                    "Скасувати — залишитись у вікні ласо",
                    parent=self.root,
                )
                if choice is None:
                    return
                if choice:
                    if self.sess.state != self.sess.IDLE:
                        self.sess.cancel()
                    self.save()
                    return
            self.root.quit()

    root = tk.Tk()
    orig_size, orig_photo, orig_mask = mask_lasso.read_mask_size, mask_lasso.load_photo, mask_lasso.load_mask
    try:
        mask_lasso.read_mask_size = lambda _p: (mask.shape[1], mask.shape[0])
        mask_lasso.load_photo = lambda _p, exif="auto", mask_size=None: (np.ascontiguousarray(rgb), "Photoshop RGB")
        mask_lasso.load_mask = lambda _p: (np.ascontiguousarray(mask), "маска з пам'яті")
        app = MemoryApp(root, "Photoshop", "memory")
    finally:
        mask_lasso.read_mask_size, mask_lasso.load_photo, mask_lasso.load_mask = orig_size, orig_photo, orig_mask

    root._lasso_app = app
    root.title("Retouch Studio 2.0.33 · ласо 1.9.8 · by malysh · редагую")
    if skin_only:
        root.title("Retouch Studio 2.0.33 · ШКІРА · ласо · змінюється тільки маска шкіри")
    if blank:
        app.settings.mode = MODE_ADD
        app.mode_var.set(MODE_ADD)
        app.sess.message = "Режим ДОДАТИ увімкнено: обведіть пропущену людину → Enter → Ctrl+S."

    if skin_only and blank:
        app.sess.message = "Шкіру не знайдено: режим ДОДАТИ. Обведіть шкіру → Enter → Ctrl+S. Маска людини не змінюється."
    bar = ttk.Frame(root, padding=(8, 4))
    bar.pack(side="top", fill="x", before=app.canvas.master)
    ttk.Label(bar, text="Редагування маски — Ctrl+S застосувати, Esc скасувати, Enter завіршити контур",
              foreground="#c9ced8").pack(side="left", fill="x", expand=True, padx=(0, 6))
    ttk.Button(bar, text="✓ Застосувати маску й повернутися у плагін (Ctrl+S)", command=app.save).pack(side="left", padx=(0, 6))
    ttk.Button(bar, text="✖ Повернутися без застосування", command=app.quit).pack(side="right")

    if people_masks is not None:
        transfer_bar = ttk.Frame(root, padding=(8, 4))
        transfer_bar.pack(side="top", fill="x", before=app.canvas.master)
        app.install_transfer_controls(transfer_bar, tk, ttk)

    # Поверх Photoshop навіть якщо server.py запущено приховано через VBS.
    root.update_idletasks()
    root.deiconify()
    from lasso_window import maximize_window
    maximize_window(root)
    try:
        root.lift()
        root.attributes("-topmost", True)
        root.after(250, lambda: root.attributes("-topmost", False))
        root.focus_force()
    except tk.TclError:
        pass

    try:
        root.mainloop()
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass
    return answer


def skin_reply(mask, info=None):
    result = mask_reply(mask)
    # Cyan is a DISPLAY only. Never bake it into source RGB or person alpha.
    overlay = decode(result["overlay"], "RGBA")
    overlay[:,:,:3] = (0,200,255)
    result["overlay"] = png(overlay)
    result["kind"] = "skin"
    result["skin_info"] = info or {}
    return result


def run(payload):
    with span("worker.photo_decode", bytes=len(payload["jpeg"])):
        rgb = decode(payload["jpeg"], "RGB")
    emit("worker.photo_dimensions", 0, width=int(rgb.shape[1]), height=int(rgb.shape[0]))
    op = payload["op"]
    if op == "foreground":
        result = foreground(rgb)
    elif op == "instances":
        result = instances(rgb, input_mask(payload, rgb.shape[:2]), payload["model"])
    elif op == "skin":
        from skin_mask import infer_skin
        mask, info = infer_skin(rgb, input_mask(payload, rgb.shape[:2]), progress=report_progress)
        result = skin_reply(mask, info)
    elif op == "skin_edit":
        if not payload.get("limit") or "people_masks" in payload:
            raise ValueError("Для ласо шкіри потрібна тільки маска вибраної людини.")
        limit = decode(payload["limit"],"L")
        current = input_mask(payload,rgb.shape[:2])
        if limit.shape != current.shape or not limit.any():
            raise ValueError("Невірна маска людини для обмеження шкіри.")
        edited = edit(rgb,current,blank=not bool(current.any()),skin_only=True)
        result = edited if edited.get("cancelled") else {**skin_reply(np.minimum(decode(edited["mask"],"L"),limit), {"edited":True}),"cancelled":False}
    elif op == "edit":
        options = {}
        if "people_masks" in payload:
            values, selected = payload["people_masks"], payload.get("selected")
            if (not isinstance(values,list) or not 2 <= len(values) <= 4 or type(selected) is not int or
                    not 0 <= selected < len(values) or not payload.get("limit") or payload.get("blank")):
                raise ValueError("Невірні маски людей для передавання.")
            peers = [decode(value,"L") for value in values]
            general = decode(payload["limit"],"L")
            if any(m.shape != rgb.shape[:2] for m in peers) or general.shape != rgb.shape[:2]:
                raise ValueError("Розміри масок людей не збігаються з фото.")
            if not np.array_equal(peers[selected],input_mask(payload,rgb.shape[:2])):
                raise ValueError("Маска вибраної людини застаріла.")
            options = {"people_masks":peers,"selected":selected,"general":general}
        result = edit(rgb, input_mask(payload, rgb.shape[:2]), blank=bool(payload.get("blank")), **options)
        if not result.get("cancelled") and payload.get("limit"):
            # Додавання до людини не виходить за підтверджену загальну маску.
            limit = decode(payload["limit"], "L")
            current = decode(result["mask"], "L")
            if limit.shape != current.shape:
                raise ValueError("Невірний розмір загальної маски")
            clipped = np.minimum(current, limit)
            result = {**result, **mask_reply(clipped), "cancelled": False,
                      "clipped": bool(np.any(clipped != current))}
    else:
        raise ValueError("Невідома операція")
    if op == "edit" and not result.get("cancelled") and "people_masks" in payload:
        final_masks = [decode(value,"L") for value in payload["people_masks"]]
        returned = result.get("peer_masks")
        if not isinstance(returned,list) or len(returned) != len(final_masks) or result.get("source_index") != payload["selected"]:
            raise ValueError("Неповний результат передавання масок.")
        for i, changed in enumerate(returned):
            if changed: final_masks[i] = decode(changed["mask"],"L")
        final_masks[payload["selected"]] = decode(result["mask"],"L")
        result["review"] = coverage_reply(decode(payload["limit"],"L"), final_masks, include_overlay=True)
    if op == "edit" and not result.get("cancelled") and "other_masks" in payload:
        others=payload["other_masks"]
        if not isinstance(others,list) or len(others)>19 or not payload.get("limit"):
            raise ValueError("Невірні маски для перевірки покриття.")
        with span("worker.other_masks_decode"):
            masks=[decode(value,"L") for value in others]+[decode(result["mask"],"L")]
            general=decode(payload["limit"],"L")
        result["review"]=coverage_reply(general,masks, include_overlay=payload.get("review_overlay") is True)
    report_progress(100)
    return result


if __name__ == "__main__":
    try:
        with span("worker.stdin_read_json"):
            request = json.loads(sys.stdin.buffer.read(64 * 1024 * 1024 + 1))
        with span("worker.run_total"):
            result = run(request)
        with span("worker.result_json"):
            encoded = json.dumps(result)
        with span("worker.result_pipe_write", bytes=len(encoded)):
            print("RS_WORKFLOW_RESULT:" + encoded, flush=True)
    except Exception as error:
        print(type(error).__name__ + ": " + str(error), file=sys.stderr, flush=True)
        sys.exit(1)
