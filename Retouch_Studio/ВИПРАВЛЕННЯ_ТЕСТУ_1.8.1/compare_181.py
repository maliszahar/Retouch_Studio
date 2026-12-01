"""Experimental local person-mask comparison, no retouch, CPU only."""
import base64
import datetime
import os
import sys
import time
import traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox
import cv2
import numpy as np
import onnxruntime as ort

MODEL_DIR = Path(r'D:\model AI fotoshop')
RTM_NAMES = [('RTMDet_S', 'rtmdet-ins_s_640x640.onnx'), ('RTMDet_M', 'rtmdet-ins_m_640x640.onnx'), ('RTMDet_X', 'rtmdet-ins_x_640x640.onnx')]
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


def rtm_mask(image, path, point):
    h, w = image.shape[:2]
    scale = min(640 / w, 640 / h)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    canvas = np.full((640, 640, 3), 114, np.uint8)
    canvas[:nh, :nw] = cv2.resize(image, (nw, nh), interpolation=cv2.INTER_LINEAR)
    data = (canvas.astype(np.float32) - np.array([103.53, 116.28, 123.675], np.float32)) / np.array([57.375, 57.12, 58.395], np.float32)
    inp = np.ascontiguousarray(data.transpose(2, 0, 1)[None])
    session = ort.InferenceSession(str(path), providers=['CPUExecutionProvider'])
    dets, labels, masks = session.run(None, {session.get_inputs()[0].name: inp})
    dets, labels = dets[0], labels[0]
    if masks.ndim == 4:
        masks = masks[0]
    x, y = point
    candidates = []
    for det, label, mask in zip(dets, labels, masks):
        if int(label) != 0 or float(det[4]) < 0.30:
            continue
        if mask.shape != (640, 640):
            raise ValueError(f'Unexpected RTM mask shape {mask.shape}')
        up = cv2.resize(mask[:nh, :nw], (w, h), interpolation=cv2.INTER_LINEAR) > 0.5
        if up[y, x]:
            candidates.append((float(det[4]), up))
    if not candidates:
        raise ValueError('No person mask contains the selected face point')
    # Duplicates may exist. Never guess if two materially different masks cover the face.
    candidates.sort(key=lambda c: -c[0])
    top = candidates[0][1]
    for _, other in candidates[1:]:
        intersection = np.logical_and(top, other).sum()
        union = np.logical_or(top, other).sum()
        if intersection / max(1, union) < 0.85:
            raise ValueError('Ambiguous: multiple different person masks cover the selected point')
    return top, f'face-matching masks={len(candidates)}, score={candidates[0][0]:.3f}'


def mobile_mask(image, point):
    h, w = image.shape[:2]
    scale = 1024 / max(h, w)
    nh, nw = max(1, int(h * scale + 0.5)), max(1, int(w * scale + 0.5))
    rgb = cv2.cvtColor(cv2.resize(image, (nw, nh)), cv2.COLOR_BGR2RGB).astype(np.float32)
    rgb = (rgb - np.array([123.675, 116.28, 103.53], np.float32)) / np.array([58.395, 57.12, 57.375], np.float32)
    inp = np.zeros((1, 3, 1024, 1024), np.float32)
    inp[0, :, :nh, :nw] = rgb.transpose(2, 0, 1)
    encoder = ort.InferenceSession(str(MODEL_DIR / 'vit_t_encoder.onnx'), providers=['CPUExecutionProvider'])
    decoder = ort.InferenceSession(str(MODEL_DIR / 'vit_t_decoder.onnx'), providers=['CPUExecutionProvider'])
    embedding = encoder.run(None, {'image': inp})[0]
    coords = np.array([[[point[0] * nw / w, point[1] * nh / h]]], np.float32)
    outputs = decoder.run(None, {'image_embedding': embedding, 'point_coords': coords,
        'point_labels': np.ones((1, 1), np.float32), 'mask_input': np.zeros((1, 1, 256, 256), np.float32),
        'has_mask_input': np.zeros(1, np.float32), 'orig_im_size': np.array([h, w], np.float32)})
    masks = outputs[0]
    if masks.shape != (1, 1, h, w) or not np.isfinite(masks).all():
        raise ValueError(f'Unexpected MobileSAM output {masks.shape}')
    return masks[0, 0] > 0, 'one manually selected positive face point'


def biref_mask(image):
    h, w = image.shape[:2]
    im = cv2.cvtColor(cv2.resize(image, (1024, 1024)), cv2.COLOR_BGR2RGB).astype(np.float32) / 255
    im = (im - np.array([.485, .456, .406], np.float32)) / np.array([.229, .224, .225], np.float32)
    inp = np.ascontiguousarray(im.transpose(2, 0, 1)[None])
    session = ort.InferenceSession(str(MODEL_DIR / 'birefnet_portrait.onnx'), providers=['CPUExecutionProvider'])
    arr = np.asarray(session.run(None, {session.get_inputs()[0].name: inp})[0])
    if arr.shape != (1, 1, 1024, 1024) or not np.isfinite(arr).all():
        raise ValueError(f'Unexpected BiRefNet output {arr.shape}')
    arr = arr[0, 0]
    lo, hi = float(arr.min()), float(arr.max())
    if lo < 0 or hi > 1:
        arr = 1 / (1 + np.exp(-np.clip(arr, -80, 80)))
    mask = cv2.resize(arr, (w, h), interpolation=cv2.INTER_LINEAR) >= .5
    return mask, f'FOREGROUND BASELINE ONLY; not per-person; raw={lo:.3f}..{hi:.3f}'


def save_png(path, image):
    ok, data = cv2.imencode('.png', image)
    if not ok:
        raise ValueError('PNG encoding failed')
    with open(path, 'xb') as f:
        f.write(data.tobytes())


def compare(image, point, outdir):
    jobs = [(name, lambda p=MODEL_DIR / filename: rtm_mask(image, p, point)) for name, filename in RTM_NAMES]
    jobs += [('MobileSAM', lambda: mobile_mask(image, point)), ('BiRefNet_FOREGROUND_not_one_person', lambda: biref_mask(image))]
    lines = ['Retouch Studio comparison 1.8.1', 'CPU only. Timings include model load and inference.',
             'Green = predicted mask. BiRefNet is foreground, not one person.',
             'Models do not guarantee that another person is excluded.', '']
    for name, job in jobs:
        print(f'\nStarting {name} ...', flush=True)
        start = time.perf_counter()
        try:
            mask, note = job()
            save_png(outdir / (name + '.png'), overlay(image, mask))
            elapsed = time.perf_counter() - start
            line = f'{name}: OK, {elapsed:.1f} sec; {note}'
        except Exception as e:
            elapsed = time.perf_counter() - start
            line = f'{name}: FAILED after {elapsed:.1f} sec: {type(e).__name__}: {e}'
            traceback.print_exc()
        lines.append(line)
        print(line, flush=True)
        # Save after each model, even if a later model crashes or is interrupted.
        (outdir / 'result.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return lines


def main():
    root = tk.Tk()
    root.title('Retouch Studio - тест масок 1.8.1')
    root.geometry('500x150')
    root.resizable(False, False)
    status = tk.StringVar(value='Відкриваємо вибір фото…')
    tk.Label(root, textvariable=status, wraplength=460, justify='center',
             font=('Arial', 12)).pack(expand=True, padx=15, pady=15)
    root.update()
    root.lift()
    root.attributes('-topmost', True)
    root.update()
    root.attributes('-topmost', False)
    try:
        print('STEP 1: Choose a photo in the file selection window.', flush=True)
        photo = filedialog.askopenfilename(parent=root, title='КРОК 1: виберіть копію фото', filetypes=[('Фото', '*.jpg *.jpeg *.png *.tif *.tiff'), ('Усі файли', '*.*')])
        if not photo:
            print('Cancelled: no photo selected.', flush=True)
            return 0
        print('Photo selected.', flush=True)
        status.set('Крок 2: виберіть папку, де зберегти результати.')
        root.update()
        print('STEP 2: Choose an output folder.', flush=True)
        out = filedialog.askdirectory(parent=root, title='КРОК 2: виберіть папку для результатів')
        if not out:
            print('Cancelled: no output folder selected.', flush=True)
            return 0
        print('Output folder selected; loading photo.', flush=True)
        status.set('Завантаження фото… Зачекайте.')
        root.update()
        image = load_image(photo)
        status.set('Крок 3: натисніть на обличчя у вікні з фото.')
        root.update()
        print('STEP 3: Click one face in the PHOTO window.', flush=True)
        point = choose_point(root, image)
        if point is None:
            print('Cancelled: no face clicked.', flush=True)
            return 0
        print('Face point selected. Starting comparison.', flush=True)
        # A fresh directory prevents overwriting the original or earlier results.
        stamp = datetime.datetime.now().strftime('Retouch_test_%Y%m%d_%H%M%S')
        for i in range(100):
            dest = Path(out) / (stamp + (f'_{i}' if i else ''))
            try:
                dest.mkdir()
                break
            except FileExistsError:
                continue
        else:
            raise FileExistsError('Could not create unique result folder')
        print('Results folder:', dest, flush=True)
        status.set('Моделі працюють по черзі. Дивіться перебіг у чорному вікні.')
        root.update()
        lines = compare(image, point, dest)
        failures = sum(': FAILED' in x for x in lines)
        status.set('Тест завершено. Закрийте це повідомлення.')
        root.update_idletasks()
        messagebox.showinfo('Тест завершено', f'Результати: {dest}\nПомилок: {failures}\nНадішліть PNG та result.txt.', parent=root)
        return 1 if failures else 0
    except Exception as e:
        traceback.print_exc()
        messagebox.showerror('Помилка тесту', str(e) + '\nНадішліть скриншот чорного вікна.', parent=root)
        return 1
    finally:
        root.destroy()


if __name__ == '__main__':
    sys.exit(main())
