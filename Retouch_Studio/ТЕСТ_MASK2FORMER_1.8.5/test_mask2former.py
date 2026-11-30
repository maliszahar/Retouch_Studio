"""Experimental local person-mask comparison, no retouch, CPU only."""
import base64
import datetime
import hashlib
import os
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
import sys
import time
import traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox
import cv2
import numpy as np
import torch
from PIL import Image
from transformers import AutoImageProcessor, Mask2FormerForUniversalSegmentation
from download_model import MODEL_DIR, FILES, valid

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


def select_person(result, names, point, shape):
    infos = result.get('segments_info', [])
    maps = result.get('segmentation')
    if not infos:
        raise ValueError('Model found no segments above threshold')
    if hasattr(maps, 'detach'): maps = maps.detach().cpu().numpy()
    else: maps = np.asarray(maps)
    if maps.ndim != 3 or maps.shape[0] != len(infos) or maps.shape[1:] != shape:
        raise ValueError(f'Unexpected instance masks shape {maps.shape}; segments={len(infos)}')
    x, y = point
    if not (0 <= y < shape[0] and 0 <= x < shape[1]): raise ValueError('Point outside image')
    matches = []
    for info, m in zip(infos, maps):
        label = info['label_id']
        name = names.get(label, names.get(str(label), ''))
        if str(name).strip().lower() == 'person' and m[y,x] > 0:
            matches.append((float(info['score']), m > 0))
    if not matches: raise ValueError('No person mask covers the selected face point')
    matches.sort(key=lambda a: -a[0]); top = matches[0][1]
    for _, other in matches[1:]:
        iou = np.logical_and(top,other).sum() / max(1,np.logical_or(top,other).sum())
        if iou < .85: raise ValueError('Multiple different person masks contain the selected face point')
    return top, matches[0][0], len(matches)


def write_png(path, image):
    ok, encoded = cv2.imencode('.png', image)
    if not ok: raise ValueError('Cannot encode PNG')
    with open(path, 'xb') as f: f.write(encoded.tobytes())


def main():
    root = tk.Tk(); root.title('Retouch Studio - тест Mask2Former 1.8.5')
    root.geometry('540x150'); root.resizable(False, False)
    status = tk.StringVar(value='Крок 1: виберіть копію фото.')
    tk.Label(root, textvariable=status, wraplength=500, justify='center', font=('Arial', 12)).pack(expand=True, padx=15, pady=15)
    root.update(); root.lift(); root.attributes('-topmost', True); root.update(); root.attributes('-topmost', False)
    dest = None
    try:
        print('STEP 1: Select photo.', flush=True)
        photo = filedialog.askopenfilename(parent=root, title='КРОК 1: виберіть копію фото', filetypes=[('Фото','*.jpg *.jpeg *.png *.tif *.tiff'),('Усі файли','*.*')])
        if not photo: print('Cancelled: no photo selected.', flush=True); return 0
        status.set('Крок 2: виберіть папку для результатів.'); root.update()
        print('STEP 2: Select output folder.', flush=True)
        out = filedialog.askdirectory(parent=root, title='КРОК 2: виберіть папку для результатів')
        if not out: print('Cancelled: no output folder selected.', flush=True); return 0
        status.set('Перевіряємо модель. Зачекайте…'); root.update()
        for name, args in FILES.items():
            print('Checking:', name, flush=True)
            if not valid(MODEL_DIR / name, *args):
                raise ValueError(f'Missing or wrong model file: {MODEL_DIR / name}. Run setup; no file was overwritten.')
        image = load_image(photo)
        status.set('Крок 3: натисніть на обличчя у вікні з фото.'); root.update()
        print('STEP 3: Click a face in the photo window.', flush=True)
        point = choose_point(root, image)
        if point is None: print('Cancelled: no face clicked.', flush=True); return 0
        stamp = datetime.datetime.now().strftime('Retouch_MASK2_%Y%m%d_%H%M%S')
        for i in range(100):
            dest = Path(out) / (stamp + (f'_{i}' if i else ''))
            try: dest.mkdir(); break
            except FileExistsError: continue
        else:
            dest = None
            raise FileExistsError('Cannot create unique output directory')
        print('Results:', dest, flush=True)
        status.set('Mask2Former працює на CPU. Дивіться чорне вікно та зачекайте.'); root.update()
        started = time.perf_counter()
        processor = AutoImageProcessor.from_pretrained(str(MODEL_DIR), local_files_only=True, use_fast=False)
        model = Mask2FormerForUniversalSegmentation.from_pretrained(str(MODEL_DIR), local_files_only=True, use_safetensors=True)
        model.to('cpu').eval()
        rgb = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
        batch = processor(images=rgb, return_tensors='pt')
        with torch.inference_mode(): outputs = model(**batch)
        result = processor.post_process_instance_segmentation(outputs, threshold=0.3, target_sizes=[image.shape[:2]], return_binary_maps=True)[0]
        mask, score, count = select_person(result, model.config.id2label, point, image.shape[:2])
        write_png(dest / 'Mask2Former_Large.png', overlay(image, mask))
        elapsed = time.perf_counter() - started
        log = ('Retouch Studio Mask2Former test 1.8.5\nCPU only; timing includes model load, inference, postprocessing and PNG save.\n'
               f'Mask2Former_Large: OK, {elapsed:.1f} sec; matching person masks={count}; score={score:.3f}\n'
               'Green shows the predicted mask, not a guarantee of correct separation.\n')
        (dest / 'result.txt').write_text(log, encoding='utf-8')
        print(log, flush=True)
        messagebox.showinfo('Тест завершено', f'Результати: {dest}\nНадішліть PNG та result.txt.', parent=root)
        return 0
    except Exception as e:
        trace = traceback.format_exc(); print(trace, flush=True)
        if dest:
            try: (dest / 'result.txt').write_text('Retouch Studio Mask2Former test 1.8.5\nFAILED\n' + trace, encoding='utf-8')
            except OSError: print('Could not write result.txt', flush=True)
        messagebox.showerror('Помилка тесту', str(e) + '\nНадішліть result.txt або скриншот чорного вікна.', parent=root)
        return 1
    finally: root.destroy()


if __name__ == '__main__': sys.exit(main())
