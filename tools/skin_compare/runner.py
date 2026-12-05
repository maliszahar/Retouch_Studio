"""1.0.0 sequential model subprocess supervisor; no GUI/GPU dependencies."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from core import HERE


def run_one(key, photo, alpha, folder, cancelled, timeout=1800, command=None):
    env = os.environ.copy()
    for name in ('PYTHONPATH', 'PYTHONHOME', 'HF_TOKEN', 'HUGGING_FACE_HUB_TOKEN', 'HUGGINGFACE_TOKEN'):
        env.pop(name, None)
    env.update(PYTHONUTF8='1', PYTHONIOENCODING='utf-8', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
               HF_HUB_DISABLE_TELEMETRY='1', HF_HUB_DISABLE_IMPLICIT_TOKEN='1', PYTHONDONTWRITEBYTECODE='1')
    payload = json.dumps({'model': key, 'photo': str(photo), 'alpha': str(alpha) if alpha else '', 'result_dir': str(folder)}).encode('utf-8')
    if len(payload) > 32768: raise ValueError('Input paths exceed protocol limit')
    began = time.monotonic()
    process = subprocess.Popen(command or [sys.executable, '-s', str(HERE / 'worker.py')], cwd=HERE,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    try:
        first = True
        while True:
            if cancelled.is_set(): raise InterruptedError('Cancelled')
            if time.monotonic()-began > timeout: raise TimeoutError('Model exceeded 30-minute deadline')
            try:
                stdout, stderr = process.communicate(input=payload if first else None, timeout=.2)
                break
            except subprocess.TimeoutExpired:
                first = False
        lines = stdout[-262144:].decode('utf-8', 'replace').splitlines()
        answers = [line[len('RS_SKIN_RESULT:'):] for line in lines if line.startswith('RS_SKIN_RESULT:')]
        if not answers: return {'ok': False, 'model': key, 'error': 'Worker stopped without a result', 'exit_code': process.returncode}
        result = json.loads(answers[-1])
        if result.get('ok') and process.returncode != 0:
            return {'ok': False, 'model': key, 'error': 'Nonzero worker exit; result refused'}
        if result.get('ok') and result.get('mask') != key + '.png':
            return {'ok': False, 'model': key, 'error': 'Unexpected output filename'}
        return {**result, 'model': key, 'wall_ms': round((time.monotonic()-began)*1000, 1)}
    finally:
        if process.poll() is None:
            process.terminate()
            try: process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill(); process.communicate(timeout=5)
