"""Read-only, local CPU probe for the pinned skin candidates; NOT plugin code.

No downloads, image exports, retouching, camera or network calls. Model hashes
are checked before loading. A sample from the author's training repository is
not an independent accuracy test. See README_uk.md for sources and limitations.
"""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import time

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps


def rgb_input(rgb):
    if rgb.dtype != np.uint8 or rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError('Expected uint8 RGB, not a green mask overlay.')
    resized = cv2.resize(rgb, (512, 512), interpolation=cv2.INTER_LINEAR)
    x = (resized / 255.0 - np.array([.485, .456, .406])) / np.array([.229, .224, .225])
    return np.ascontiguousarray(x.transpose(2, 0, 1)[None], dtype=np.float32)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--variant', choices=['small', 'large'], required=True)
    parser.add_argument('--image', type=Path)
    parser.add_argument('--annotation', type=Path, help='Optional unrotated label map: skin=1. Not a visual overlay.')
    args = parser.parse_args()
    manifest = json.loads(Path(__file__).with_name('candidate_probe.json').read_text())
    entry = next(m for m in manifest['models'] if f' {args.variant} ' in m['name'])
    data = args.model.read_bytes()
    if len(data) != entry['bytes'] or hashlib.sha256(data).hexdigest() != entry['sha256']:
        raise ValueError('Wrong model bytes/hash: refusing to load. A Git-LFS pointer is not a model.')
    rgb = np.zeros((512, 512, 3), np.uint8)
    if args.image:
        with Image.open(args.image) as image:
            if image.width * image.height > 40_000_000:
                raise ValueError('Image exceeds 40 million pixels.')
            rgb = np.asarray(ImageOps.exif_transpose(image).convert('RGB'))
    x = rgb_input(rgb)
    ort.disable_telemetry_events()
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    started = time.perf_counter()
    session = ort.InferenceSession(str(args.model), sess_options=options, providers=['CPUExecutionProvider'])
    load_ms = (time.perf_counter() - started) * 1000
    input_info, output_info = session.get_inputs()[0], session.get_outputs()[0]
    if input_info.shape != [1, 3, 512, 512] or output_info.shape != [1, 3, 512, 512]:
        raise ValueError('Unexpected model shape.')
    timings = []
    for _ in range(4):
        started = time.perf_counter()
        scores = session.run([output_info.name], {input_info.name: x})[0]
        timings.append((time.perf_counter() - started) * 1000)
    if scores.shape != (1, 3, 512, 512) or not np.isfinite(scores).all() or scores.min() < 0 or scores.max() > 1:
        raise ValueError('Invalid sigmoid probability maps.')
    # Output channel 0 is skin. Dataset label 1 is NOT output channel 1.
    skin = cv2.resize(scores[0, 0], (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR) > .5
    result = {'variant': args.variant, 'providers': session.get_providers(),
              'onnxruntime': ort.__version__, 'load_ms': round(load_ms, 2),
              'warm_median_ms': round(statistics.median(timings[1:]), 2),
              'input_dimensions': [int(rgb.shape[1]), int(rgb.shape[0])],
              'skin_channel': 0, 'threshold': .5, 'skin_pixels': int(skin.sum()),
              'scope': 'Local CPU probe, not Windows/RTX performance; not integrated; no images written.'}
    if args.annotation:
        if not args.image:
            raise ValueError('An annotation requires its source image.')
        with Image.open(args.annotation) as annotation:
            labels = np.array(annotation)
        if labels.ndim != 2 or labels.shape != skin.shape:
            raise ValueError('Annotation must be an aligned single-channel label map.')
        truth = labels == 1
        tp, fp, fn = int((skin & truth).sum()), int((skin & ~truth).sum()), int((~skin & truth).sum())
        result.update(tp=tp, fp=fp, fn=fn, iou=round(tp / max(1, tp + fp + fn), 4),
                      precision=round(tp / max(1, tp + fp), 4), recall=round(tp / max(1, tp + fn), 4),
                      warning='Author sample may overlap training data. Not independent validation.')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
