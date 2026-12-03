"""Experimental local person-mask comparison, no retouch, CPU only."""
import base64
import datetime
import hashlib
import os
os.environ["HF_HUB_OFFLINE"] = "1"
import sys
import time
import traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox
import cv2
import numpy as np
import torch
from setup_model import SOURCE_DIR, MODEL_PATH, WEIGHT_SIZE, WEIGHT_SHA, sha256, source_ok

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


def write_png(path, image):
    ok, encoded = cv2.imencode('.png', image)
    if not ok: raise ValueError('Cannot encode PNG')
    with open(path, 'xb') as f: f.write(encoded.tobytes())


def validate_resources():
    if not source_ok(SOURCE_DIR):
        raise ValueError('SAM source is missing or damaged; run the 1.8.6 setup. No files overwritten.')
    if not MODEL_PATH.is_file() or MODEL_PATH.stat().st_size != WEIGHT_SIZE or sha256(MODEL_PATH) != WEIGHT_SHA:
        raise ValueError(f'Model file missing or hash mismatch: {MODEL_PATH}. No files overwritten.')


def load_local_model():
    """Load verified local weights directly; never send Windows drive paths to URL parsing."""
    sys.path.insert(0, str(SOURCE_DIR))
    from bboxmaskpose.sam2.build_sam import build_sam2
    cfg = SOURCE_DIR / 'bboxmaskpose' / 'sam2' / 'configs' / 'sam-pose2seg' / 'sam-pose2seg_hiera_b+.yaml'
    torch.set_num_threads(max(1, min(8, os.cpu_count() or 1)))
    model = build_sam2(str(cfg), ckpt_path=None, device='cpu', apply_postprocessing=True)
    checkpoint = torch.load(str(MODEL_PATH), map_location='cpu', weights_only=True)
    if not isinstance(checkpoint, dict) or 'model' not in checkpoint:
        raise ValueError('Checkpoint does not contain the expected model state')
    model.load_state_dict(checkpoint['model'], strict=True)
    del checkpoint
    return model


def predict_mask(image, point):
    # One manually supplied positive face point; NOT the full automatic pose pipeline.
    model = load_local_model()
    from bboxmaskpose.sam2.sam2_image_predictor import SAM2ImagePredictor
    predictor = SAM2ImagePredictor(model, max_hole_area=0, max_sprinkle_area=0)
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    with torch.inference_mode():
        predictor.set_image(rgb)
        masks, scores, _ = predictor.predict(point_coords=np.asarray([point], dtype=np.float32),
                                              point_labels=np.array([1], dtype=np.int32), multimask_output=False)
    if masks.shape != (1, *image.shape[:2]) or scores.shape != (1,) or not np.isfinite(masks).all() or not np.isfinite(scores).all():
        raise ValueError(f'Unexpected SAM output: masks={masks.shape}, scores={scores.shape}')
    return masks[0] > 0, float(scores[0])


def main():
    root = tk.Tk(); root.title('Retouch Studio - тест SAM-pose2seg 1.8.7')
    root.geometry('560x150'); root.resizable(False, False)
    status = tk.StringVar(value='Крок 1: виберіть копію фото.')
    tk.Label(root, textvariable=status, wraplength=520, justify='center', font=('Arial', 12)).pack(expand=True, padx=15, pady=15)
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
        print('Checking source and model files...', flush=True)
        validate_resources()
        image = load_image(photo)
        status.set('Крок 3: натисніть на обличчя у вікні з фото.'); root.update()
        print('STEP 3: Click one face in the photo window.', flush=True)
        point = choose_point(root, image)
        if point is None: print('Cancelled: no face clicked.', flush=True); return 0
        stamp = datetime.datetime.now().strftime('Retouch_SAMPOSE_%Y%m%d_%H%M%S')
        for i in range(100):
            dest = Path(out) / (stamp + (f'_{i}' if i else ''))
            try: dest.mkdir(); break
            except FileExistsError: continue
        else:
            dest = None
            raise FileExistsError('Cannot create unique output directory')
        print('Results:', dest, flush=True)
        status.set('SAM-pose2seg працює на CPU. Це може тривати кілька хвилин.'); root.update()
        print('Loading model and running inference on CPU; this may take several minutes.', flush=True)
        started = time.perf_counter()
        mask, score = predict_mask(image, point)
        write_png(dest / 'SAM_pose2seg_1point.png', overlay(image, mask))
        elapsed = time.perf_counter() - started
        x,y = point
        log = ('Retouch Studio SAM-pose2seg test 1.8.7\n'
               'CPU only; timing includes loading, inference and PNG save.\n'
               'One manually selected positive face point; NO automatic pose estimation or BBoxMaskPose loop.\n'
               f'SAM_pose2seg_1point: OK, {elapsed:.1f} sec; predicted model score={score:.3f}; '
               f'clicked point inside mask={bool(mask[y,x])}; mask empty={not bool(mask.any())}\n'
               'Green shows predicted mask, not a guarantee of correct separation.\n')
        (dest / 'result.txt').write_text(log, encoding='utf-8')
        print(log, flush=True)
        messagebox.showinfo('Тест завершено', f'Результати: {dest}\nНадішліть PNG та result.txt.', parent=root)
        return 0
    except Exception as e:
        trace = traceback.format_exc(); print(trace, flush=True)
        if dest:
            try: (dest / 'result.txt').write_text('Retouch Studio SAM-pose2seg test 1.8.7\nFAILED\n' + trace, encoding='utf-8')
            except OSError: print('Could not write result.txt', flush=True)
        messagebox.showerror('Помилка тесту', str(e) + '\nНадішліть result.txt або скриншот чорного вікна.', parent=root)
        return 1
    finally: root.destroy()


def preflight():
    try:
        print('Checking installed source and model...', flush=True)
        validate_resources()
        print('Checking local model loading on CPU (no model download)...', flush=True)
        model = load_local_model()
        from bboxmaskpose.sam2.sam2_image_predictor import SAM2ImagePredictor
        SAM2ImagePredictor(model, max_hole_area=0, max_sprinkle_area=0)
        print('Local checkpoint load OK.', flush=True)
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == '__main__':
    sys.exit(preflight() if sys.argv[1:] == ['--check'] else main())
