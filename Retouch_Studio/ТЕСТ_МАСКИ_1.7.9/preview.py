"""Experimental foreground mask preview, separate from the Photoshop plugin.

BiRefNet input normalization follows the public BiRefNet ONNX sample:
https://github.com/Kazuhito00/BiRefNet-ONNX-Sample/blob/main/demo_onnx.py
This particular exported model's pre/postprocessing is not yet confirmed.
"""
import os
import sys
import traceback
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox

MODEL = Path(r'D:\model AI fotoshop\birefnet_portrait.onnx')
MAX_SIDE = 1600
THRESHOLD = 0.5


def prepare(image, cv2, np):
    resized = cv2.resize(image, (1024, 1024), interpolation=cv2.INTER_LINEAR)
    rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    rgb = (rgb - np.array([0.485, 0.456, 0.406], dtype=np.float32)) / np.array([0.229, 0.224, 0.225], dtype=np.float32)
    return np.ascontiguousarray(rgb.transpose(2, 0, 1)[None])


def foreground(output, cv2, np, width, height):
    arr = np.asarray(output, dtype=np.float32)
    if arr.shape != (1, 1, 1024, 1024):
        raise ValueError(f'Unexpected output shape: {arr.shape}; expected (1, 1, 1024, 1024)')
    arr = arr[0, 0]
    if not np.isfinite(arr).all():
        raise ValueError('Model output contains NaN or infinity')
    lo, hi = float(arr.min()), float(arr.max())
    # Some ONNX exports already contain sigmoid, others return logits.
    # This range-based guess is experimental, NOT proof of the export's semantics.
    if lo < 0 or hi > 1:
        arr = 1.0 / (1.0 + np.exp(-np.clip(arr, -80, 80)))
        mode = 'sigmoid on output (assumed logits)'
    else:
        mode = 'output used as probability (assumed sigmoid already present)'
    scaled = cv2.resize(arr, (width, height), interpolation=cv2.INTER_LINEAR)
    return scaled >= THRESHOLD, lo, hi, mode


def overlay_mask(image, mask, np):
    result = image.copy()
    # OpenCV stores BGR; highlight is green, unselected pixels are unchanged.
    green = np.array([0, 255, 0], dtype=np.float32)
    result[mask] = (image[mask].astype(np.float32) * 0.55 + green * 0.45).astype(np.uint8)
    return result


def same_path(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def run(root):
    import cv2
    import numpy as np
    import onnxruntime as ort
    if not MODEL.is_file():
        raise FileNotFoundError(f'Модель не знайдено: {MODEL}')
    photo = filedialog.askopenfilename(parent=root, title='Оберіть копію фото для тесту',
                                      filetypes=[('Фото JPEG / PNG / TIFF', '*.jpg *.jpeg *.png *.tif *.tiff'), ('Усі файли', '*.*')])
    if not photo:
        print('Photo selection cancelled.')
        return
    print('Reading selected photo locally...', flush=True)
    image = cv2.imdecode(np.fromfile(photo, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError('Не вдалося відкрити фото. Спробуйте копію у форматі JPEG або PNG.')
    h, w = image.shape[:2]
    scale = min(1.0, MAX_SIDE / max(h, w))
    if scale < 1:
        image = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
    h, w = image.shape[:2]
    print('Loading BiRefNet on CPU. This may take several minutes and several GB RAM.', flush=True)
    session = ort.InferenceSession(str(MODEL), providers=['CPUExecutionProvider'])
    inputs, outputs = session.get_inputs(), session.get_outputs()
    if len(inputs) != 1 or len(outputs) != 1 or inputs[0].shape != [1, 3, 1024, 1024]:
        raise ValueError(f'Unexpected model inputs/outputs: {[x.shape for x in inputs]}, {[x.shape for x in outputs]}')
    print('Computing mask; please wait...', flush=True)
    output = session.run([outputs[0].name], {inputs[0].name: prepare(image, cv2, np)})[0]
    mask, lo, hi, mode = foreground(output, cv2, np, w, h)
    print(f'Raw model output range: {lo:.6g} .. {hi:.6g}; {mode}', flush=True)
    print(f'Foreground: {100 * float(mask.mean()):.1f}% of preview; threshold: {THRESHOLD}', flush=True)
    result = overlay_mask(image, mask, np)
    messagebox.showinfo('Тест маски', 'Маску обчислено. Оберіть, куди зберегти окремий PNG-перегляд.\n\nЗеленим показано весь передній план, не обов’язково одну людину.', parent=root)
    output_path = filedialog.asksaveasfilename(parent=root, title='Зберегти окремий перегляд маски',
                    initialfile='test_mask_birefnet.png', defaultextension='.png',
                    filetypes=[('PNG', '*.png')], confirmoverwrite=True)
    if not output_path:
        print('Saving cancelled; no preview file created.')
        return
    if same_path(photo, output_path) or same_path(MODEL, output_path):
        raise ValueError('Не можна зберігати поверх початкового фото або моделі. Виберіть іншу назву.')
    ok, encoded = cv2.imencode('.png', result)
    if not ok:
        raise ValueError('Не вдалося створити PNG-перегляд.')
    with open(output_path, 'wb') as f:
        f.write(encoded.tobytes())
    print('Preview saved:', output_path, flush=True)
    messagebox.showinfo('Готово', 'Перегляд збережено окремо. Оригінальне фото не змінено.\n\nЗелений колір може охоплювати кількох людей.\nФото нікуди не надсилається автоматично.', parent=root)


def main():
    root = tk.Tk()
    root.withdraw()
    try:
        run(root)
    except Exception as e:
        traceback.print_exc()
        messagebox.showerror('Тест маски не виконано', str(e) + '\n\nНадішліть скриншот цього повідомлення та чорного вікна.', parent=root)
        return 1
    finally:
        root.destroy()
    return 0


if __name__ == '__main__':
    sys.exit(main())
