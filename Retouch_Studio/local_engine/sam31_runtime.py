"""Retouch Studio 2.0.28: locate an ALREADY installed SAM31 test venv; no installs."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = Path(__file__).with_name('sam31_config.json')
DEFAULT_CHECKPOINT = r'D:\model AI fotoshop\sam3.1_multiplex.pt'


def resolve_runtime(root=ROOT, config_path=CONFIG):
    config = {}
    if Path(config_path).is_file():
        config = json.loads(Path(config_path).read_text(encoding='utf-8-sig'))
        if not isinstance(config, dict):
            raise ValueError('sam31_config.json має містити об’єкт JSON.')
    explicit = os.environ.get('RS_SAM31_TEST_DIR') or config.get('test_dir')
    checkpoint = os.environ.get('RS_SAM31_CHECKPOINT') or config.get('checkpoint') or DEFAULT_CHECKPOINT
    if not isinstance(checkpoint, str) or not checkpoint:
        raise ValueError('Невірний шлях checkpoint SAM 3.1.')
    candidates = [Path(explicit)] if explicit else []
    if not explicit:
        for base in (Path(root), Path(root).parent):
            candidates.extend(sorted(base.glob('SAM31_Safe_Test*')))
    for candidate in candidates:
        runtime = candidate.resolve() / 'runtime'
        python = runtime / 'venv' / 'Scripts' / 'python.exe'
        source = runtime / 'sam3_source'
        owner = runtime / '.sam31_safe_test_owner'
        if not python.is_file() or not owner.is_file():
            continue
        if owner.read_text(encoding='ascii').strip() not in ('sam31-safe-test-1.0.0', 'sam31-safe-test-1.0.1'):
            continue
        if not (runtime/'venv'/'pyvenv.cfg').is_file() or not (source/'.pinned_commit').is_file():
            continue
        model = Path(checkpoint).resolve()
        if not model.is_file() or model.suffix.lower() != '.pt':
            raise FileNotFoundError('Не знайдено локальний checkpoint SAM 3.1. Вкажіть його через CONFIGURE_SAM31.bat; файл не змінювався.')
        return {'python': python, 'runtime': runtime, 'checkpoint': model}
    raise FileNotFoundError('Не знайдено вже встановлене середовище SAM31 Safe Test. Запустіть CONFIGURE_SAM31.bat у local_engine і виберіть папку тесту, який у вас працював. Нове середовище автоматично не встановлюється.')
