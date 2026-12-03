"""Retouch Studio diagnostic 1.7.8: read ONNX input/output metadata, not weights."""
import importlib.util
import os
import platform
import sys
from pathlib import Path

MODELS = Path(r'D:\model AI fotoshop')
LIBS = MODELS / 'CleanVinyl_python_libs'
OUTPUT = Path(__file__).resolve().with_name('model_diagnostic_1.7.8.txt')
NAMES = ('birefnet_portrait.onnx', 'bria-rmbg-2.0.onnx')
MAX_META = 1024 * 1024


def varint(f, end):
    value = 0
    for shift in range(0, 70, 7):
        if f.tell() >= end:
            raise ValueError('truncated protobuf integer')
        byte = f.read(1)[0]
        value |= (byte & 127) << shift
        if byte < 128:
            return value
    raise ValueError('oversized protobuf integer')


def fields(f, end):
    while f.tell() < end:
        tag = varint(f, end)
        number, wire = tag >> 3, tag & 7
        if not number:
            raise ValueError('invalid protobuf field')
        if wire == 0:
            yield number, wire, varint(f, end), None
        elif wire == 2:
            size = varint(f, end)
            start = f.tell()
            stop = start + size
            if stop > end:
                raise ValueError('protobuf field extends past message')
            yield number, wire, start, stop
            f.seek(stop)
        elif wire in (1, 5):
            stop = f.tell() + (8 if wire == 1 else 4)
            if stop > end:
                raise ValueError('truncated protobuf fixed field')
            f.seek(stop)
        else:
            raise ValueError('unsupported protobuf wire type')


def text(f, start, end):
    if end - start > MAX_META:
        raise ValueError('metadata string too large')
    f.seek(start)
    return f.read(end - start).decode('utf-8', errors='replace')


def dimensions(f, start, end):
    result = []
    f.seek(start)
    for number, wire, a, b in fields(f, end):
        if number != 1 or wire != 2:
            continue
        dim = '?'
        f.seek(a)
        for n, w, x, y in fields(f, b):
            if n == 1 and w == 0:
                dim = str(x)
            elif n == 2 and w == 2:
                dim = text(f, x, y)
        result.append(dim)
    return result


def tensor_type(f, start, end):
    dtype, shape = '?', None
    f.seek(start)
    for n, w, a, b in fields(f, end):
        if n == 1 and w == 0:
            dtype = str(a)
        elif n == 2 and w == 2:
            shape = dimensions(f, a, b)
    return dtype, shape


def value_info(f, start, end):
    name, result = '?', None
    f.seek(start)
    for n, w, a, b in fields(f, end):
        if n == 1 and w == 2:
            name = text(f, a, b)
        elif n == 2 and w == 2:
            f.seek(a)
            for tn, tw, x, y in fields(f, b):
                if tn == 1 and tw == 2:
                    result = tensor_type(f, x, y)
    if result is None:
        return f'{name}: non-tensor or unknown type'
    dtype, shape = result
    types = {'1': 'float32', '2': 'uint8', '3': 'int8', '6': 'int32',
             '7': 'int64', '9': 'bool', '10': 'float16', '11': 'float64'}
    return f'{name}: {types.get(dtype, "ONNX type " + dtype)} {shape if shape is not None else "unknown shape"}'


def inspect_onnx(path):
    result = []
    with path.open('rb') as f:
        end = os.fstat(f.fileno()).st_size
        found_graph = False
        for n, w, a, b in fields(f, end):
            if n == 7 and w == 2:  # ModelProto.graph
                found_graph = True
                f.seek(a)
                for gn, gw, x, y in fields(f, b):
                    if gn in (11, 12) and gw == 2:  # GraphProto.input/output
                        if y - x > MAX_META:
                            raise ValueError('input/output metadata too large')
                        result.append(('input' if gn == 11 else 'output') + ': ' + value_info(f, x, y))
        if not found_graph:
            raise ValueError('ONNX graph not found')
    return result or ['No input/output metadata found']


def report():
    lines = ['Retouch Studio model diagnostic 1.7.8',
             'No photos are read, saved or transmitted.',
             f'Python: {platform.python_version()} ({sys.executable})',
             f'OS: {platform.platform()}', f'Model folder: {MODELS}',
             f'Folder exists: {MODELS.is_dir()}', '']
    for name in NAMES:
        path = MODELS / name
        try:
            if not path.is_file():
                lines.append(f'{name}: NOT FOUND')
                continue
            lines.append(f'{name}: {path.stat().st_size} bytes')
            lines.extend('  ' + line for line in inspect_onnx(path))
        except (OSError, ValueError, IndexError) as e:
            lines.append(f'  Metadata could not be read: {type(e).__name__}: {e}')
        lines.append('')
    for module in ('onnx', 'onnxruntime', 'cv2', 'numpy'):
        try:
            available = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            available = False
        lines.append(f'{module}: {"available" if available else "not installed for this Python"}')
    try:
        matches = sorted(p.name for p in LIBS.iterdir() if p.name.lower().startswith(('onnxruntime', 'onnx-')))
        lines.append(f'ONNX-related entries in CleanVinyl_python_libs: {matches}')
    except OSError as e:
        lines.append(f'Cannot list CleanVinyl_python_libs: {type(e).__name__}: {e}')
    lines.extend(['', 'The models were not run. Segmentation quality and runtime compatibility were not tested.',
                  'This report is local only. Share it with the developer if you agree.'])
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    try:
        result = report()
        OUTPUT.write_text(result, encoding='utf-8')
        print(result)
        print('Report saved:', OUTPUT)
    except Exception as e:
        print(f'Diagnostic error: {type(e).__name__}: {e}')
        sys.exit(1)
