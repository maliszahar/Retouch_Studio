"""Read-only paired evaluation of 2.0.33 single-view and 2.0.34 multi-scale.

Public author samples MAY overlap training. This is a comparative regression
check, not an independent benchmark or a percentage of user-photo accuracy.
No downloads, image exports, retouching or network access. stdout is numeric JSON.
"""
import argparse
from contextlib import redirect_stdout
import hashlib
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'Retouch_Studio/local_engine'))
from skin_mask import infer_skin, predict_skin, verify_model

REVISION = '043fc08bf0ed845b36485a115085104c6459cbc4'
SAMPLES = ['0', '000335', '000340', '000342', '000343', '000344', '000345']


def counts(prediction, truth):
    predicted = prediction > 0
    tp = int((predicted & truth).sum())
    fp = int((predicted & ~truth).sum())
    fn = int((~predicted & truth).sum())
    return {'tp': tp, 'fp': fp, 'fn': fn, 'iou': tp / max(1, tp + fp + fn)}


def legacy(rgb, alpha, session):
    """Exact former crop, RGB/ImageNet512 and skin channel/threshold/native clip.

    predict_skin allows only 1e-6 saturation roundoff, identically in both arms.
    It does NOT enable the new letterbox or detail inference in the baseline.
    """
    x, y, w, h = cv2.boundingRect(alpha)
    pad = max(4, round(max(w, h) * .04))
    x0, y0 = max(0, x-pad), max(0, y-pad)
    x1, y1 = min(alpha.shape[1], x+w+pad), min(alpha.shape[0], y+h+pad)
    confidence = predict_skin(session, rgb[y0:y1, x0:x1])
    result = np.zeros_like(alpha)
    result[y0:y1, x0:x1] = np.where(confidence > .5, alpha[y0:y1, x0:x1], 0)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset', type=Path, required=True)
    parser.add_argument('--model', type=Path, required=True)
    args = parser.parse_args()
    verify_model(args.model)
    ort.disable_telemetry_events()
    options = ort.SessionOptions(); options.intra_op_num_threads = 2; options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(args.model), sess_options=options, providers=['CPUExecutionProvider'])
    report = {'scope': 'public author samples, possible training overlap, not independent validation',
              'source_revision': REVISION, 'onnxruntime': ort.__version__, 'threshold': .5,
              'weights': [.25, .25, .5], 'tile_side_fraction': .6, 'samples': [], 'aggregate': {}}
    for name in SAMPLES:
        image_path = args.dataset / f'{name}_image.png'
        annotation_path = args.dataset / f'{name}_annotation.png'
        rgb = np.array(Image.open(image_path).convert('RGB'))
        labels = np.array(Image.open(annotation_path))  # Indexed PNG, not grayscale palette luminance.
        if labels.ndim != 2 or labels.shape != rgb.shape[:2]:
            raise ValueError('Invalid annotation dimensions')
        entry = {'name': name,
                 'image_sha256': hashlib.sha256(image_path.read_bytes()).hexdigest(),
                 'annotation_sha256': hashlib.sha256(annotation_path.read_bytes()).hexdigest()}
        for mode in ['full_frame', 'person_alpha']:
            # Same alpha for both arms. labels>0 gives only the person silhouette,
            # not an oracle skin mask: skin/clothes/hair all remain valid input.
            alpha = np.where(labels > 0, 255, 0).astype(np.uint8) if mode == 'person_alpha' else np.full(labels.shape, 255, np.uint8)
            old = legacy(rgb, alpha, session)
            started = time.perf_counter()
            with redirect_stdout(sys.stderr):
                new, info = infer_skin(rgb, alpha, model_path=args.model)
            entry[mode] = {'baseline': counts(old, labels == 1), 'multiscale': counts(new, labels == 1),
                           'passes': info['passes'], 'ms_including_load': round((time.perf_counter()-started)*1000, 2)}
        report['samples'].append(entry)
    for mode in ['full_frame', 'person_alpha']:
        report['aggregate'][mode] = {}
        for variant in ['baseline', 'multiscale']:
            tp, fp, fn = [sum(row[mode][variant][key] for row in report['samples']) for key in ['tp', 'fp', 'fn']]
            report['aggregate'][mode][variant] = {'tp': tp, 'fp': fp, 'fn': fn,
                'micro_iou': tp / max(1, tp+fp+fn),
                'macro_iou': sum(row[mode][variant]['iou'] for row in report['samples']) / len(SAMPLES)}
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
