"""Retouch Studio model diagnostic 1.7.7. No installation or photo access."""
import importlib.util
import os
import platform
import sys
import traceback
from pathlib import Path

MODELS = Path(r'D:\model AI fotoshop\CleanVinyl_python_libs')
NAMES = ('birefnet_portrait.onnx', 'bria-rmbg-2.0.onnx',
         'depth_anything_v2_small.onnx', 'face_detection_yunet_2023mar.onnx',
         'face_landmarker.task', 'lama.onnx', 'lama_fp32.onnx')
OUTPUT = Path(__file__).resolve().with_name('model_diagnostic_1.7.7.txt')


def report():
    lines = ['Retouch Studio model diagnostic 1.7.7',
             'No photos are read, saved or transmitted.',
             f'Python: {platform.python_version()} ({sys.executable})',
             f'OS: {platform.platform()}', f'Model folder: {MODELS}',
             f'Folder exists: {MODELS.is_dir()}', '']
    for name in NAMES:
        p = MODELS / name
        try:
            lines.append(f'{name}: {p.stat().st_size} bytes' if p.is_file() else f'{name}: NOT FOUND')
        except OSError as e:
            lines.append(f'{name}: file access error: {e}')
    lines.append('')
    for module in ('onnx', 'onnxruntime', 'cv2', 'numpy'):
        try:
            available = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            available = False
        lines.append(f'{module}: {"available" if available else "not installed for this Python"}')
    lines += ['', 'Model contents, inputs/outputs and segmentation quality were not tested.',
              'This report is local only. Share it with the developer if you agree.']
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    try:
        text = report()
        OUTPUT.write_text(text, encoding='utf-8')
        print(text)
        print('Report saved:', OUTPUT)
    except Exception:
        traceback.print_exc()
        sys.exit(1)
