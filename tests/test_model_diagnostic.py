"""Dependency-free ONNX metadata reader tests."""
import importlib.util
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
source = root / 'Retouch_Studio/ДІАГНОСТИКА_МОДЕЛЕЙ_1.7.8/check_models.py'
spec = importlib.util.spec_from_file_location('model_diagnostic', source)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def varint(v):
    result = bytearray()
    while v > 127:
        result.append((v & 127) | 128)
        v >>= 7
    result.append(v)
    return bytes(result)


def field(n, value):
    return varint(n << 3 | 2) + varint(len(value)) + value


def integer(n, value):
    return varint(n << 3) + varint(value)


def info(name, dims):
    shape = b''.join(field(1, integer(1, x) if isinstance(x, int) else field(2, x.encode())) for x in dims)
    tensor = integer(1, 1) + field(2, shape)
    return field(1, name.encode()) + field(2, field(1, tensor))


with tempfile.TemporaryDirectory() as d:
    p = Path(d) / 'small.onnx'
    # Include weight-like data before metadata to exercise the seeking code.
    graph = field(5, b'\0' * 10000) + field(11, info('image', [1, 3, 'H', 'W'])) + field(12, info('mask', [1, 1, 512, 512]))
    p.write_bytes(integer(1, 8) + field(7, graph))
    assert mod.inspect_onnx(p) == ["input: image: float32 ['1', '3', 'H', 'W']", "output: mask: float32 ['1', '1', '512', '512']"]
    p.write_bytes(b'\x3a\x08\x01')
    try:
        mod.inspect_onnx(p)
        raise AssertionError('truncation was not rejected')
    except ValueError:
        pass
    mod.MODELS = Path(d)
    mod.LIBS = mod.MODELS / 'CleanVinyl_python_libs'
    assert 'birefnet_portrait.onnx: NOT FOUND' in mod.report()
print('OK: ONNX metadata, dynamic shapes, truncated files and missing models')
