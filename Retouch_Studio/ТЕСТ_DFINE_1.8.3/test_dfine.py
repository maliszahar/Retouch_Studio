"""Experimental local person-mask comparison, no retouch, CPU only."""
import base64
import datetime
import hashlib
import os
import sys
import time
import traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox
import cv2
import numpy as np
from dfine_seg import load_model
from dfine_seg.api.coco_names import COCO_NAMES

MODEL_PATH = Path(r'D:\model AI fotoshop\dfine_seg_m_coco.pt')
EXPECTED_SHA256 = 'babb166b9cdcfaba475485bd0152aeeae8dc351561b9ec6f7b37542368800dde'
MAX_SIDE = 1600


def load_image(path):
    image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError('Cannot read photo. Use JPEG or PNG.')
    h, w = image.shape[:2]
    scale = min(1.0, MAX_SIDE / max(h, w))
    if scale < 1:
        image = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
    return image


def choose_point(root, image):
    h, w = image.shape[:2]
    scale = min(1., (root.winfo_screenwidth() - 100) / w, (root.winfo_screenheight() - 200) / h)
    scale = max(scale, 0.1)
    display = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
    success, encoded = cv2.imencode('.png', display)
    if not success:
        raise ValueError('Cannot display preview')
    win = tk.Toplevel(root)
    win.title('Натисніть на обличчя ОДНІЄЇ людини')
    tk.Label(win, text='Натисніть на обличчя людини, яку потрібно виділити.').pack()
    pic = tk.PhotoImage(data=base64.b64encode(encoded.tobytes()))
    canvas = tk.Canvas(win, width=display.shape[1], height=display.shape[0], highlightthickness=0)
    canvas.pack()
    canvas.create_image(0, 0, anchor='nw', image=pic)
    chosen = []
    def click(event):
        chosen.append((min(w - 1, int(event.x / scale)), min(h - 1, int(event.y / scale))))
        win.destroy()
    canvas.bind('<Button-1>', click)
    win.protocol('WM_DELETE_WINDOW', win.destroy)
    # Do not make this window transient to a hidden parent: on Windows that
    # can hide the image and leave the user waiting behind the console.
    win.deiconify()
    win.lift()
    win.attributes('-topmost', True)
    win.update_idletasks()
    win.focus_force()
    win.grab_set()
    root.wait_window(win)
    return chosen[0] if chosen else None


def overlay(image, mask):
    if mask.shape != image.shape[:2]:
        raise ValueError('mask dimensions do not match photo')
    out = image.copy()
    color = np.array([0, 255, 0], np.float32)
    out[mask] = (0.55 * image[mask].astype(np.float32) + 0.45 * color).astype(np.uint8)
    return out


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def select_person(result, names, point, shape):
    """Pick only an unambiguous predicted person mask containing the click."""
    if names is None:
        raise ValueError('Model has no class names; cannot verify person label')
    def person_label(label):
        name = names.get(int(label)) if isinstance(names, dict) else names[int(label)]
        return str(name).strip().lower() == 'person'
    def array(value):
        return value.detach().cpu().numpy() if hasattr(value, 'detach') else np.asarray(value)
    labels = array(result['labels'])
    scores = array(result['scores'])
    if 'masks' not in result:
        raise ValueError('Model returned no instance masks')
    masks = array(result['masks'])
    if masks.ndim != 3 or masks.shape[1:] != shape or len(labels) != len(scores) or len(labels) != len(masks):
        raise ValueError(f'Unexpected output: labels={labels.shape}, scores={scores.shape}, masks={masks.shape}, image={shape}')
    x, y = point
    if not (0 <= y < shape[0] and 0 <= x < shape[1]):
        raise ValueError('Selected point outside image')
    candidates = []
    for label, score, mask in zip(labels, scores, masks):
        if person_label(label) and np.isfinite(score) and score >= .3 and bool(mask[y, x]):
            candidates.append((float(score), mask > 0))
    if not candidates:
        raise ValueError('No person mask contains the selected face point')
    candidates.sort(key=lambda v: -v[0])
    top = candidates[0][1]
    for _, other in candidates[1:]:
        union = np.logical_or(top, other).sum()
        iou = np.logical_and(top, other).sum() / max(1, union)
        if iou < .85:
            raise ValueError('Multiple different person masks contain the selected face point')
    return top, candidates[0][0], len(candidates)


def write_png(path, image):
    ok, encoded = cv2.imencode('.png', image)
    if not ok: raise ValueError('Cannot encode PNG')
    with open(path, 'xb') as f:
        f.write(encoded.tobytes())


def main():
    root = tk.Tk()
    root.title('Retouch Studio - тест D-FINE 1.8.3')
    root.geometry('520x150')
    root.resizable(False, False)
    status = tk.StringVar(value='Крок 1: виберіть копію фото.')
    tk.Label(root, textvariable=status, wraplength=480, justify='center', font=('Arial', 12)).pack(expand=True, padx=15, pady=15)
    root.update()
    root.lift()
    root.attributes('-topmost', True)
    root.update()
    root.attributes('-topmost', False)
    dest = None
    try:
        print('STEP 1: Select photo.', flush=True)
        photo = filedialog.askopenfilename(parent=root, title='КРОК 1: виберіть копію фото', filetypes=[('Фото', '*.jpg *.jpeg *.png *.tif *.tiff'), ('Усі файли', '*.*')])
        if not photo:
            print('Cancelled: no photo selected.', flush=True); return 0
        status.set('Крок 2: виберіть папку для результатів.'); root.update()
        print('STEP 2: Select output folder.', flush=True)
        out = filedialog.askdirectory(parent=root, title='КРОК 2: виберіть папку для результатів')
        if not out:
            print('Cancelled: no output folder selected.', flush=True); return 0
        model_path = MODEL_PATH
        if not model_path.is_file():
            status.set('Вкажіть завантажений файл dfine_seg_m_coco.pt.'); root.update()
            print('Model not found at default location; select dfine_seg_m_coco.pt.', flush=True)
            model_path = filedialog.askopenfilename(parent=root, title='Виберіть dfine_seg_m_coco.pt', filetypes=[('Model', '*.pt')])
            if not model_path:
                print('Cancelled: no model selected.', flush=True); return 0
            model_path = Path(model_path)
        print('Checking SHA-256 of model...', flush=True)
        status.set('Перевіряємо модель. Зачекайте…'); root.update()
        digest = sha256_file(model_path)
        if digest != EXPECTED_SHA256:
            raise ValueError('SHA-256 does not match the official dfine_seg_m_coco.pt; file is not used or modified. Hash: ' + digest)
        image = load_image(photo)
        status.set('Крок 3: натисніть на обличчя у вікні з фото.'); root.update()
        print('STEP 3: Click a face in the photo window.', flush=True)
        point = choose_point(root, image)
        if point is None:
            print('Cancelled: no face clicked.', flush=True); return 0
        stamp = datetime.datetime.now().strftime('Retouch_DFINE_%Y%m%d_%H%M%S')
        for i in range(100):
            dest = Path(out) / (stamp + (f'_{i}' if i else ''))
            try: dest.mkdir(); break
            except FileExistsError: continue
        else:
            dest = None
            raise FileExistsError('Cannot create unique output directory')
        print('Results:', dest, flush=True)
        status.set('D-FINE працює на CPU. Дивіться чорне вікно та зачекайте.'); root.update()
        started = time.perf_counter()
        model = load_model(str(model_path), task='segment', device='cpu', conf_thresh=0.3,
                           input_height=640, input_width=640, keep_ratio=False, names=dict(COCO_NAMES))
        if model.task != 'segment': raise ValueError('Expected instance segmentation model')
        result = model(image)[0]
        mask, score, count = select_person(result, model.names, point, image.shape[:2])
        write_png(dest / 'D_FINE_M.png', overlay(image, mask))
        elapsed = time.perf_counter() - started
        log = ('Retouch Studio D-FINE test 1.8.3\nCPU only; timing includes model load, warmup, inference and PNG save.\n'
               f'D_FINE_M: OK, {elapsed:.1f} sec; matching person masks={count}; score={score:.3f}\n'
               'Green shows the predicted mask, not a guarantee of correct separation.\n')
        (dest / 'result.txt').write_text(log, encoding='utf-8')
        print(log, flush=True)
        messagebox.showinfo('Тест завершено', f'Результати: {dest}\nНадішліть D_FINE_M.png і result.txt.', parent=root)
        return 0
    except Exception as e:
        trace = traceback.format_exc()
        print(trace, flush=True)
        if dest:
            try:
                (dest / 'result.txt').write_text('Retouch Studio D-FINE test 1.8.3\nFAILED\n' + trace, encoding='utf-8')
            except OSError:
                print('Could not write result.txt', flush=True)
        messagebox.showerror('Помилка тесту', str(e) + '\nНадішліть result.txt або скриншот чорного вікна.', parent=root)
        return 1
    finally:
        root.destroy()


if __name__ == '__main__':
    sys.exit(main())
