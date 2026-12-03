"""Headless safety tests; RTM outputs are synthetic, MobileSAM model is optional."""
import importlib.util
import io
import hashlib
import sys
import types
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

try:
    import tkinter
except ImportError:
    tk = types.ModuleType('tkinter')
    tk.filedialog = types.SimpleNamespace()
    tk.messagebox = types.SimpleNamespace()
    sys.modules['tkinter'] = tk

import numpy as np
import cv2
from onnx import helper, TensorProto, numpy_helper, save_model

root = Path(__file__).resolve().parents[1] / 'Retouch_Studio/ПОРІВНЯННЯ_МОДЕЛЕЙ_1.8.0'

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

m = load('compare_180', root / 'compare.py')
d = load('setup_180', root / 'model_setup.py')


def synthetic_rtm(path, two_different=False):
    dets = np.array([[[0, 0, 640, 640, .9], [0, 0, 640, 640, .8]]], dtype=np.float32)
    labels = np.array([[0, 0]], dtype=np.int64)
    masks = np.zeros((1, 2, 640, 640), dtype=np.float32)
    masks[0, 0, 100:500, 100:300] = 1
    if two_different:
        masks[0, 1, 100:500, 200:500] = 1
    else:
        masks[0, 1] = masks[0, 0]
    tensors = [numpy_helper.from_array(v, name='c'+str(i)) for i, v in enumerate([dets, labels, masks])]
    outs = [helper.make_tensor_value_info('output'+str(i), TensorProto.INT64 if i == 1 else TensorProto.FLOAT, list(v.shape)) for i,v in enumerate([dets, labels, masks])]
    nodes = [helper.make_node('Identity', ['c'+str(i)], ['output'+str(i)]) for i in range(3)]
    inp = helper.make_tensor_value_info('image', TensorProto.FLOAT, [1, 3, 640, 640])
    graph = helper.make_graph(nodes, 'rtm-synthetic', [inp], outs, initializer=tensors)
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid('', 11)]); model.ir_version = 8
    save_model(model, str(path))

with TemporaryDirectory() as temp:
    tmp = Path(temp)
    img = np.full((640, 640, 3), 127, np.uint8)
    synthetic_rtm(tmp / 'test.onnx')
    mask, note = m.rtm_mask(img, tmp / 'test.onnx', (250, 200))
    assert mask[200, 250] and not mask[20, 20] and 'masks=2' in note
    try: m.rtm_mask(img, tmp / 'test.onnx', (10, 10))
    except ValueError as e: assert 'No person' in str(e)
    else: raise AssertionError('missing face accepted')
    synthetic_rtm(tmp / 'ambiguous.onnx', True)
    try: m.rtm_mask(img, tmp / 'ambiguous.onnx', (250, 200))
    except ValueError as e: assert 'Ambiguous' in str(e)
    else: raise AssertionError('ambiguous face accepted')
    out = m.overlay(img, mask)
    assert (out[0,0] == img[0,0]).all() and out[200,250,1] > out[200,250,0]
    path=tmp/'test.png'; m.save_png(path, out); old=path.read_bytes()
    try: m.save_png(path, img)
    except FileExistsError: pass
    else: raise AssertionError('overwrote an existing file')
    assert path.read_bytes()==old
    original = tmp/'existing.onnx'; original.write_bytes(b'user model')
    assert not d.download_one(tmp, original.name, 'https://invalid.example', '0'*64)
    assert original.read_bytes()==b'user model'
    assert d.download_one(tmp, original.name, 'https://invalid.example', d.filehash(original))
    payload = b'new model data'
    with patch.object(d.urllib.request, 'urlopen', return_value=io.BytesIO(payload)):
        assert d.download_one(tmp, 'new.onnx', 'https://example.invalid/file', hashlib.sha256(payload).hexdigest())
    assert (tmp/'new.onnx').read_bytes() == payload
    with patch.object(d.urllib.request, 'urlopen', return_value=io.BytesIO(payload)):
        assert not d.download_one(tmp, 'corrupt.onnx', 'https://example.invalid/file', '0'*64)
    assert not (tmp/'corrupt.onnx').exists() and not list(tmp.glob('.rs-download-*.part'))
    # All model failures are recorded and do not stop later models.
    m.MODEL_DIR = tmp
    dest=tmp/'results'; dest.mkdir()
    lines=m.compare(np.zeros((16,16,3), dtype=np.uint8), (3,3), dest)
    assert sum(': FAILED' in x for x in lines)==5
    assert 'MobileSAM: FAILED' in (dest/'result.txt').read_text(encoding='utf-8')

mobile = Path('/tmp/retouch-mobile')
if (mobile/'vit_t_encoder.onnx').exists() and (mobile/'vit_t_decoder.onnx').exists():
    m.MODEL_DIR = mobile
    pic=Path('/tmp/arena-coding-uploads/0Q5A0942.jpg')
    if pic.exists():
        image=m.load_image(str(pic)); h,w=image.shape[:2]
        mask, details=m.mobile_mask(image,(int(w*.46),int(h*.26)))
        assert mask.shape==(h,w) and mask.dtype==bool and mask.any()
        print('OK: real MobileSAM ONNX CPU execution on user-supplied test photo; quality not asserted')
print('OK: synthetic RTM, ambiguity, non-overwrite, download safety, failure isolation')
