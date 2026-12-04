"""Retouch Studio 2.0.34 — automatic multi-scale, mask-only skin analysis.

One pinned CPU session, original RGB, global context plus overlapping detail
views. No new weights, downloads, threshold lowering, mask dilation, retouching,
ownership changes or photo writes. Native output is bounded by person alpha.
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
MAX_ANALYSIS_SIDE = 1536
ROUNDING_EPSILON = 1e-6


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


def detail_boxes(height, width):
    """At most 3×3 overlapping views. Every analysis pixel is covered."""
    side = min(max(height, width), max(32, round(max(height, width) * .60)))
    stride = max(1, side // 2)
    def starts(length):
        return sorted(set(list(range(0, max(1, length - side + 1), stride)) + [max(0, length - side)]))
    return [(x, y, min(width, x + side), min(height, y + side))
            for y in starts(height) for x in starts(width)]


def blend_window(height, width):
    # Nonzero floor protects the outside edges; central weighting avoids tile seams.
    return np.maximum(.1, np.outer(np.hanning(height), np.hanning(width))).astype(np.float32)


def predict_skin(session, rgb, letterbox=False):
    """Author RGB/ImageNet input; optional aspect-preserving padding is input only."""
    height, width = rgb.shape[:2]
    if letterbox:
        scale = 512 / max(height, width)
        w, h = max(1, round(width * scale)), max(1, round(height * scale))
        x, y = (512 - w) // 2, (512 - h) // 2
        crop = np.empty((512, 512, 3), np.uint8)
        crop[:] = (124, 116, 104)
        crop[y:y+h, x:x+w] = cv2.resize(rgb, (w, h), interpolation=cv2.INTER_LINEAR)
    else:
        crop = cv2.resize(rgb, (512, 512), interpolation=cv2.INTER_LINEAR)
    data = ((crop / 255.0 - np.array([.485, .456, .406])) / np.array([.229, .224, .225]))
    data = np.ascontiguousarray(data.transpose(2, 0, 1)[None], dtype=np.float32)
    scores = session.run([session.get_outputs()[0].name], {session.get_inputs()[0].name: data})[0]
    if (scores.shape != (1, 3, 512, 512) or not np.isfinite(scores).all() or
            scores.min() < -ROUNDING_EPSILON or scores.max() > 1 + ROUNDING_EPSILON):
        raise ValueError('Модель шкіри повернула некоректні ймовірності.')
    # ORT's sigmoid can be one float32 ULP above 1. Reject real errors, not roundoff.
    # Independent sigmoid outputs: skin is CHANNEL ZERO, not dataset label 1.
    confidence = np.clip(scores[0, 0], 0, 1)
    if letterbox:
        confidence = confidence[y:y+h, x:x+w]
    return cv2.resize(confidence, (width, height), interpolation=cv2.INTER_LINEAR)


def infer_skin(rgb, person, model_path=None, session_factory=None, progress=None):
    started = time.perf_counter()
    if (rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype != np.uint8 or
            person.shape != rgb.shape[:2] or person.dtype != np.uint8 or not person.any()):
        raise ValueError('Потрібні оригінальне RGB-фото й непорожня маска вибраної людини того самого розміру.')
    path = MODEL_PATH if model_path is None else Path(model_path)
    with span('skin.model_verify'):
        verify_model(path)
    if progress:
        progress(20)
    import onnxruntime as ort
    ort.disable_telemetry_events()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    with span('skin.model_load', cpu=True):
        factory = session_factory or ort.InferenceSession
        session = factory(str(path), sess_options=options, providers=['CPUExecutionProvider'])
    inputs, outputs = session.get_inputs(), session.get_outputs()
    if (len(inputs) != 1 or len(outputs) != 1 or inputs[0].shape != [1, 3, 512, 512] or
            outputs[0].shape != [1, 3, 512, 512] or inputs[0].type != 'tensor(float)'):
        raise ValueError('Непідтримувані входи/виходи моделі шкіри.')
    x, y, w, h = cv2.boundingRect(person)
    pad = max(4, round(max(w, h) * .04))
    x0, y0 = max(0, x-pad), max(0, y-pad)
    x1, y1 = min(person.shape[1], x+w+pad), min(person.shape[0], y+h+pad)
    with span('skin.prepare_rgb', width=x1-x0, height=y1-y0):
        work = rgb[y0:y1, x0:x1]
        scale = min(1, MAX_ANALYSIS_SIDE / max(work.shape[:2]))
        if scale < 1:
            work = cv2.resize(work, (max(1, round(work.shape[1]*scale)), max(1, round(work.shape[0]*scale))),
                              interpolation=cv2.INTER_AREA)
    height, width = work.shape[:2]
    boxes = detail_boxes(height, width)
    square = height == width
    reuse_detail = boxes == [(0, 0, width, height)]
    passes = 1 + (0 if square else 1) + (0 if reuse_detail else len(boxes))
    completed = 0
    def advance():
        nonlocal completed
        completed += 1
        if progress:
            progress(30 + round(60 * completed / passes))
    with span('skin.global_context', cpu=True):
        global_skin = predict_skin(session, work)
        advance()
        aspect_skin = global_skin if square else predict_skin(session, work, letterbox=True)
        if not square:
            advance()
    with span('skin.detail_views', count=0 if reuse_detail else len(boxes), cpu=True):
        if reuse_detail:
            detail = aspect_skin
        else:
            detail = np.zeros((height, width), np.float32)
            weights = np.zeros((height, width), np.float32)
            for left, top, right, bottom in boxes:
                score = predict_skin(session, work[top:bottom, left:right], letterbox=True)
                window = blend_window(bottom-top, right-left)
                detail[top:bottom, left:right] += score * window
                weights[top:bottom, left:right] += window
                advance()
            detail /= weights
    with span('skin.native_clip'):
        # Average confidences, not a union of binary masks: detail can remove false
        # positives as well as recover missed skin. The threshold remains 0.5.
        confidence = .25 * global_skin + .25 * aspect_skin + .5 * detail
        native = cv2.resize(confidence, (x1-x0, y1-y0), interpolation=cv2.INTER_LINEAR)
        result = np.zeros(person.shape, np.uint8)
        result[y0:y1, x0:x1] = np.where(native > .5, person[y0:y1, x0:x1], 0)
    if progress:
        progress(95)
    return result, {'model': MODEL_NAME, 'method': 'multiscale_v1', 'passes': passes,
                    'analysis_size': [width, height], 'threshold': .5, 'input_size': 512,
                    'crop': [x0, y0, x1, y1], 'skin_pixels': int(np.count_nonzero(result)),
                    'ms': round((time.perf_counter()-started)*1000, 1), 'edited': False}
