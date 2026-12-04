"""Isolated CPU comparison, not plugin code. No downloads or image writes.

Optional research dependency: tflite-runtime==2.14.0 (Linux CPython 3.11).
MediaPipe normalization and output activation are taken from the hash-pinned
TFLite's embedded metadata, NOT a third-party ONNX conversion README.
"""
import argparse
from contextlib import redirect_stdout
import hashlib
import json
from pathlib import Path
import struct
import sys
import time
import zipfile

import cv2
import flatbuffers.number_types as N
from flatbuffers.table import Table
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'Retouch_Studio/local_engine'))

SIZE = 16371837
SHA256 = 'c6748b1253a99067ef71f7e26ca71096cd449baefa8f101900ea23016507e0e0'
LABELS = b'background\nhair\nbody-skin\nface-skin\nclothes\nothers\n'


def verify_model(path):
    data = Path(path).read_bytes()
    if len(data) != SIZE or hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError('Expected the exact official MediaPipe float32/1 model, not a Git LFS pointer.')
    return data


def vector(table, field):
    offset = table.Offset(4 + 2 * field)
    if not offset:
        return []
    return [Table(table.Bytes, table.Indirect(table.Vector(offset) + 4 * i))
            for i in range(table.VectorLen(offset))]


def text(table, field):
    offset = table.Offset(4 + 2 * field)
    return table.String(table.Pos + offset) if offset else None


def root(data):
    return Table(data, struct.unpack_from('<I', data)[0])


def assert_metadata(path, data):
    """Read only FlatBuffers data; no downloaded Python/schema execution."""
    model = root(data)
    metadata = next(m for m in vector(model, 6) if text(m, 0) == b'TFLITE_METADATA')
    index = metadata.Get(N.Uint32Flags, metadata.Pos + metadata.Offset(6))
    buffer = vector(model, 4)[index]
    meta = root(bytes(buffer.GetVectorAsNumpy(N.Uint8Flags, buffer.Offset(4))))
    graph = vector(meta, 3)[0]
    input_meta = vector(graph, 2)[0]
    process = vector(input_meta, 4)[0]
    assert process.Get(N.Uint8Flags, process.Pos + process.Offset(4)) == 1  # NormalizationOptions
    offset = process.Offset(6)
    options = Table(process.Bytes, process.Indirect(process.Pos + offset))
    mean = options.GetVectorAsNumpy(N.Float32Flags, options.Offset(4)).tolist()
    std = options.GetVectorAsNumpy(N.Float32Flags, options.Offset(6)).tolist()
    assert mean == [127.5] and std == [127.5], 'RGB must be normalized to [-1,1]'
    custom = next(m for m in vector(graph, 9) if text(m, 0) == b'SEGMENTER_METADATA')
    segmenter = root(bytes(custom.GetVectorAsNumpy(N.Uint8Flags, custom.Offset(6))))
    assert segmenter.Get(N.Uint8Flags, segmenter.Pos + segmenter.Offset(4)) == 2  # SOFTMAX
    with zipfile.ZipFile(path) as archive:
        assert archive.read('labels.txt') == LABELS
    return {'mean': mean, 'std': std, 'activation': 'softmax', 'skin_channels': [2, 3]}


def prepare(rgb):
    return cv2.resize(rgb, (256, 256), interpolation=cv2.INTER_LINEAR)[None].astype(np.float32) / 127.5 - 1


def skin_probability(logits):
    if logits.shape != (1, 256, 256, 6) or not np.isfinite(logits).all():
        raise ValueError('Invalid MediaPipe output')
    exp = np.exp(logits[0] - logits[0].max(axis=-1, keepdims=True))
    probabilities = exp / exp.sum(axis=-1, keepdims=True)
    return probabilities[:, :, 2] + probabilities[:, :, 3]


def infer_mediapipe(rgb, path):
    data = verify_model(path)
    assert_metadata(path, data)
    from tflite_runtime.interpreter import Interpreter
    interpreter = Interpreter(model_path=str(path), num_threads=2)
    interpreter.allocate_tensors()
    inputs, outputs = interpreter.get_input_details(), interpreter.get_output_details()
    assert len(inputs) == len(outputs) == 1
    assert list(inputs[0]['shape']) == [1, 256, 256, 3] and inputs[0]['dtype'] == np.float32
    interpreter.set_tensor(inputs[0]['index'], prepare(rgb))
    interpreter.invoke()
    score = skin_probability(interpreter.get_tensor(outputs[0]['index']))
    score = cv2.resize(score, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)
    return np.where(score > .5, 255, 0).astype(np.uint8)



def research_session_factory(observed):
    """Keep app untouched; allow only sigmoid float32 roundoff in the experiment.

    ORT can return 1.000000119 on real inputs. Record it explicitly rather than
    silently letting the application's strict >1 guard abort the comparison.
    Clipping these saturated values cannot change a >0.5 binary decision.
    """
    import onnxruntime as ort
    class Session:
        def __init__(self, *args, **kwargs):
            self.inner = ort.InferenceSession(*args, **kwargs)
        def __getattr__(self, name):
            return getattr(self.inner, name)
        def run(self, *args, **kwargs):
            outputs = self.inner.run(*args, **kwargs)
            scores = outputs[0]
            observed.update(raw_min=float(scores.min()), raw_max=float(scores.max()))
            outputs[0] = roundoff_only(scores)
            return outputs
    return Session


def roundoff_only(scores):
    if (scores.shape != (1, 3, 512, 512) or not np.isfinite(scores).all() or
            scores.min() < -1e-6 or scores.max() > 1 + 1e-6):
        raise ValueError('Invalid Large probabilities, not merely float32 roundoff')
    return np.clip(scores, 0, 1)


def metrics(prediction, truth):
    pred, truth = prediction > 0, truth.astype(bool)
    if pred.shape != truth.shape:
        raise ValueError('Prediction/annotation dimensions differ')
    tp, fp, fn = int((pred & truth).sum()), int((pred & ~truth).sum()), int((~pred & truth).sum())
    return {'tp': tp, 'fp': fp, 'fn': fn,
            'iou': tp / (tp + fp + fn) if tp + fp + fn else None,
            'precision': tp / (tp + fp) if tp + fp else None,
            'recall': tp / (tp + fn) if tp + fn else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', required=True, type=Path)
    parser.add_argument('--annotation', type=Path, help='Indexed PNG: skin label=1, not grayscale conversion')
    parser.add_argument('--person-mask', type=Path, help='Optional native alpha; crop matches 2.0.33')
    parser.add_argument('--large', type=Path, required=True)
    parser.add_argument('--mediapipe', type=Path, required=True)
    args = parser.parse_args()
    from skin_mask import infer_skin
    rgb = np.array(Image.open(args.image).convert('RGB'))
    person = (np.array(Image.open(args.person_mask).convert('L')) if args.person_mask
              else np.full(rgb.shape[:2], 255, np.uint8))
    if person.shape != rgb.shape[:2] or not person.any():
        raise ValueError('Invalid person mask')
    observed = {}
    started = time.perf_counter()
    with redirect_stdout(sys.stderr):
        large, info = infer_skin(rgb, person, model_path=args.large, session_factory=research_session_factory(observed))
    elapsed_large = (time.perf_counter() - started) * 1000
    x0, y0, x1, y1 = info['crop']
    started = time.perf_counter()
    local = infer_mediapipe(rgb[y0:y1, x0:x1], args.mediapipe)
    other = np.zeros_like(person)
    other[y0:y1, x0:x1] = np.minimum(local, person[y0:y1, x0:x1])
    elapsed_other = (time.perf_counter() - started) * 1000
    result = {'status': 'research_only_not_a_quality_claim', 'large': {'ms_including_load': elapsed_large, **observed},
              'mediapipe': {'ms_including_load': elapsed_other}, 'naive_union': {}, 'annotated': bool(args.annotation)}
    for name, prediction in [('large', large), ('mediapipe', other), ('naive_union', np.maximum(large, other))]:
        result[name]['skin_pixels'] = int(np.count_nonzero(prediction))
        if args.annotation:
            # Preserve indexed labels; cv2 grayscale would transform the palette.
            truth = np.array(Image.open(args.annotation)) == 1
            result[name]['metrics'] = metrics(prediction, truth)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
