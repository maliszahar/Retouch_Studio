"""Retouch Studio 2.0.33 — experimental, mask-only skin segmentation.

Pinned author ONNX, CPU only, original RGB crop with context. No downloads,
retouching, ownership changes, anatomy inference or photo writes. Output is
bounded by the selected person's original alpha at native resolution.
"""
import hashlib
from pathlib import Path
import time
import cv2
import numpy as np
from perf_trace import span

MODEL_PATH = Path(r'D:\model AI fotoshop\skin_deeplabv3plus_large_1366.onnx')
MODEL_SIZE = 18842623
MODEL_SHA256 = 'a029ad09c8ee74e3cab17bd58c79c2e28d0bb45b03a0de8dd3614bebe6ef84b3'
MODEL_NAME = 'DeepLabV3+ MobileNetV3 Large'


def verify_model(path):
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError('Немає моделі шкіри: ' + str(path) + '. Запустіть DOWNLOAD_SKIN_MODELS_1.0.0.bat.')
    if path.stat().st_size != MODEL_SIZE:
        raise ValueError('Невірний розмір моделі шкіри. Повторно перевірте BAT-завантажувачем; наявні моделі не видаляйте.')
    sha = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            sha.update(chunk)
    if sha.hexdigest() != MODEL_SHA256:
        raise ValueError('SHA-256 моделі шкіри не збігається. Модель не завантажено; наявні файли не змінено.')


def infer_skin(rgb, person, model_path=None, session_factory=None, progress=None):
    started = time.perf_counter()
    if (rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype != np.uint8 or
            person.shape != rgb.shape[:2] or person.dtype != np.uint8 or not person.any()):
        raise ValueError('Потрібні оригінальне RGB-фото й непорожня маска вибраної людини того самого розміру.')
    path = MODEL_PATH if model_path is None else Path(model_path)
    with span('skin.model_verify'):
        verify_model(path)
    if progress: progress(20)
    import onnxruntime as ort
    ort.disable_telemetry_events()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    with span('skin.model_load', cpu=True):
        factory = session_factory or ort.InferenceSession
        session = factory(str(path), sess_options=options, providers=['CPUExecutionProvider'])
    inputs, outputs = session.get_inputs(), session.get_outputs()
    if (len(inputs) != 1 or len(outputs) != 1 or inputs[0].shape != [1,3,512,512] or
            outputs[0].shape != [1,3,512,512] or inputs[0].type != 'tensor(float)'):
        raise ValueError('Непідтримувані входи/виходи моделі шкіри.')
    x,y,w,h = cv2.boundingRect(person)
    pad = max(4, round(max(w,h) * .04))
    x0,y0 = max(0,x-pad), max(0,y-pad)
    x1,y1 = min(person.shape[1],x+w+pad), min(person.shape[0],y+h+pad)
    with span('skin.prepare_rgb', width=x1-x0, height=y1-y0):
        crop = cv2.resize(rgb[y0:y1,x0:x1], (512,512), interpolation=cv2.INTER_LINEAR)
        data = ((crop / 255.0 - np.array([.485,.456,.406])) / np.array([.229,.224,.225]))
        data = np.ascontiguousarray(data.transpose(2,0,1)[None], dtype=np.float32)
    if progress: progress(40)
    with span('skin.inference', cpu=True):
        scores = session.run([outputs[0].name], {inputs[0].name:data})[0]
    if (scores.shape != (1,3,512,512) or not np.isfinite(scores).all() or
            scores.min() < 0 or scores.max() > 1):
        raise ValueError('Модель шкіри повернула некоректні ймовірності.')
    if progress: progress(80)
    with span('skin.native_clip'):
        # Independent sigmoid outputs: skin is CHANNEL ZERO, not dataset label 1.
        confidence = cv2.resize(scores[0,0], (x1-x0,y1-y0), interpolation=cv2.INTER_LINEAR)
        result = np.zeros(person.shape, np.uint8)
        result[y0:y1,x0:x1] = np.where(confidence > .5, person[y0:y1,x0:x1], 0)
    return result, {'model':MODEL_NAME, 'threshold':.5, 'input_size':512,
                    'crop':[x0,y0,x1,y1], 'skin_pixels':int(np.count_nonzero(result)),
                    'ms':round((time.perf_counter()-started)*1000,1), 'edited':False}
