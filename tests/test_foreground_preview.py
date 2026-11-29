"""Run experimental preview with a small synthetic ONNX model and synthetic image.
Requires numpy, cv2, onnx, onnxruntime; no Photoshop or portrait model needed.
"""
import importlib.util
import tempfile
import sys
import types
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import onnx
from onnx import TensorProto, helper

# Headless CI can lack tkinter; the actual dialogs are mocked below.
try:
    import tkinter
except ImportError:
    tk = types.ModuleType('tkinter')
    tk.filedialog = types.SimpleNamespace(askopenfilename=None, asksaveasfilename=None)
    tk.messagebox = types.SimpleNamespace(showinfo=None, showerror=None)
    sys.modules['tkinter'] = tk

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('preview', root / 'Retouch_Studio/ТЕСТ_МАСКИ_1.7.9/preview.py')
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)

with tempfile.TemporaryDirectory() as d:
    directory = Path(d)
    source = directory / 'початкове.png'
    output = directory / 'перегляд.png'
    model_path = directory / 'fake.onnx'
    image = np.zeros((10, 20, 3), dtype=np.uint8)
    image[:, 10:] = 255
    ok, data = cv2.imencode('.png', image)
    assert ok
    source.write_bytes(data.tobytes())
    original = source.read_bytes()
    inp = helper.make_tensor_value_info('input_image', TensorProto.FLOAT, [1, 3, 1024, 1024])
    out = helper.make_tensor_value_info('output_image', TensorProto.FLOAT, [1, 1, 1024, 1024])
    node = helper.make_node('ReduceMean', ['input_image'], ['output_image'], axes=[1], keepdims=1)
    model = helper.make_model(helper.make_graph([node], 'synthetic', [inp], [out]), opset_imports=[helper.make_opsetid('', 11)])
    model.ir_version = 8
    onnx.save(model, str(model_path))
    p.MODEL = model_path
    with patch.object(p.filedialog, 'askopenfilename', return_value=str(source)), \
         patch.object(p.filedialog, 'asksaveasfilename', return_value=str(output)), \
         patch.object(p.messagebox, 'showinfo'):
        p.run(None)
    assert source.read_bytes() == original
    got = cv2.imdecode(np.fromfile(output, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert got.shape == image.shape
    assert (got[:, 0] == image[:, 0]).all(), 'background should not be tinted'
    assert (got[:, -1, 1] > got[:, -1, 0]).all(), 'foreground should be green'
    with patch.object(p.filedialog, 'askopenfilename', return_value=str(source)), \
         patch.object(p.filedialog, 'asksaveasfilename', return_value=str(source)), \
         patch.object(p.messagebox, 'showinfo'):
        try:
            p.run(None)
        except ValueError as e:
            assert 'поверх' in str(e)
        else:
            raise AssertionError('overwrite of source was not refused')
    assert source.read_bytes() == original
    for invalid in (np.zeros((1, 1, 2, 2)), np.full((1, 1, 1024, 1024), np.nan)):
        try:
            p.foreground(invalid, cv2, np, 10, 10)
        except ValueError:
            pass
        else:
            raise AssertionError('invalid model output was accepted')
print('OK: CPU inference with synthetic model; overlay, Unicode paths and source protection')
