"""2.0.35: reuse the existing Skin Compare environment/bundles, read-only.

Only the TWO checkpoint revisions actually run by the user are accepted.
No installs, hub lookups, torch imports, fallback or weight-file modifications.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import socket

ROOT = Path(__file__).resolve().parent.parent
CONFIG = Path(__file__).with_name('sapiens_config.json')
DEFAULT_MODELS = r'D:\model AI fotoshop\skin_compare_1.0.0'
DEFAULT_MODEL = 'sapiens2_1b'
BUNDLES = {
    'sapiens2_1b': {'name': 'Sapiens2 SEG 1B', 'repo': 'facebook/sapiens2-seg-1b',
        'revision': '60cf0b3584d68dccca9adb3b59677b72a5611378'},
    'sapiens2_04b': {'name': 'Sapiens2 SEG 0.4B', 'repo': 'facebook/sapiens2-seg-0.4b',
        'revision': '449b3c5335e6722bb94990abdd1aa6e612432f22'},
}
SKIN_CLASSES = {3:'Face_Neck', 5:'Left_Foot', 6:'Left_Hand', 7:'Left_Lower_Arm',
    8:'Left_Lower_Leg', 11:'Left_Upper_Arm', 12:'Left_Upper_Leg', 14:'Right_Foot',
    15:'Right_Hand', 16:'Right_Lower_Arm', 17:'Right_Lower_Leg', 20:'Right_Upper_Arm',
    21:'Right_Upper_Leg', 22:'Torso'}


def select_model(value=DEFAULT_MODEL):
    if value not in BUNDLES: raise ValueError('Оберіть Sapiens2 1B або 0.4B. Інші моделі автоматично не підставляються.')
    return value


def resolve_runtime(root=ROOT, config_path=CONFIG):
    config = {}
    if Path(config_path).is_file():
        config = json.loads(Path(config_path).read_text(encoding='utf-8-sig'))
        if not isinstance(config, dict): raise ValueError('sapiens_config.json має бути JSON-об’єктом.')
    explicit = os.environ.get('RS_SKIN_COMPARE_DIR') or config.get('test_dir')
    model_root = os.environ.get('RS_SAPIENS_MODELS') or config.get('model_root') or DEFAULT_MODELS
    if not isinstance(model_root, str) or not model_root: raise ValueError('Невірна папка Sapiens2 bundles.')
    candidates = [Path(explicit)] if explicit else [Path(root).parent/'Retouch_Skin_Compare_1.0.0',
        Path(root)/'Retouch_Skin_Compare_1.0.0', Path(root).parent/'tools/skin_compare']
    for candidate in candidates:
        runtime = candidate.resolve() / 'runtime'
        python = runtime / 'venv/Scripts/python.exe'
        owner = runtime / '.skin_compare_owner'
        venv = runtime / 'venv'
        if runtime.is_symlink() or venv.is_symlink() or any(getattr(p, 'is_junction', lambda:False)() for p in (runtime, venv)):
            continue
        if (python.is_file() and owner.is_file() and owner.read_text(encoding='ascii').strip() == 'retouch-skin-compare-1.0.0'
                and (venv/'pyvenv.cfg').is_file()):
            cfg = (venv/'pyvenv.cfg').read_text(encoding='utf-8').lower()
            if 'include-system-site-packages = false' not in cfg: continue
            return {'python': python, 'runtime': runtime, 'model_root': Path(model_root).resolve()}
    raise FileNotFoundError('Не знайдено вже встановлений Retouch Skin Compare 1.0.0. Запустіть CONFIGURE_SKIN_MODELS.bat і виберіть папку тесту, який уже працював. Нічого перевстановлювати не потрібно.')


def safe_file(root, name):
    if not isinstance(name, str) or not name or ':' in name or '\\' in name: raise ValueError('Unsafe bundle filename')
    p = PurePosixPath(name)
    if p.is_absolute() or '..' in p.parts: raise ValueError('Unsafe bundle filename')
    root = Path(root).resolve(); file = root.joinpath(*p.parts)
    for parent in [file, *file.parents]:
        if parent == root: break
        if parent.is_symlink() or getattr(parent, 'is_junction', lambda:False)(): raise ValueError('Linked bundle files are not supported')
    if not file.resolve().is_relative_to(root): raise ValueError('Bundle path escapes root')
    return file


def verify_bundle(root, key):
    spec = BUNDLES[select_model(key)]
    folder = safe_file(root, key)
    receipt = safe_file(folder, 'verified.json')
    if not receipt.is_file(): raise FileNotFoundError('Немає перевіреного bundle '+spec['name']+'. Виберіть папку наявних ваг через CONFIGURE_SKIN_MODELS.bat.')
    manifest = json.loads(receipt.read_text(encoding='utf-8'))
    if manifest.get('version') != '1.0.0' or any(manifest.get(k) != spec[k] for k in ('repo','revision')):
        raise ValueError('Sapiens2 bundle має іншу ревізію, ніж перевірена у вашому тесті. Автоматичної заміни немає.')
    files = manifest.get('files', {})
    if not all(name in files for name in ('config.json','preprocessor_config.json','model.safetensors')):
        raise ValueError('Неповний Sapiens2 bundle')
    for name, expected in files.items():
        file = safe_file(folder, name)
        digest = hashlib.sha256()
        if file.stat().st_size != expected['size']: raise ValueError('Розмір Sapiens2 bundle не збігається')
        with file.open('rb') as stream:
            for chunk in iter(lambda:stream.read(1024*1024), b''): digest.update(chunk)
        if digest.hexdigest() != expected['sha256']: raise ValueError('SHA-256 Sapiens2 bundle не збігається')
    return folder, manifest


def check_labels(config):
    if config.num_labels != 29: raise ValueError('Expected 29 Sapiens2 classes')
    labels = {int(k):str(v) for k,v in config.id2label.items()}
    for i, expected in SKIN_CLASSES.items():
        if labels.get(i, '').lower() != expected.lower() and labels.get(i) != 'LABEL_'+str(i):
            raise ValueError('Sapiens2 label mapping changed')
    return sorted(SKIN_CLASSES)


def offline():
    for key in ('HF_TOKEN','HUGGING_FACE_HUB_TOKEN','HUGGINGFACE_TOKEN'): os.environ.pop(key, None)
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1',
        HF_HUB_DISABLE_IMPLICIT_TOKEN='1', DO_NOT_TRACK='1', TORCH_FORCE_WEIGHTS_ONLY_LOAD='1',
        TOKENIZERS_PARALLELISM='false')
    def denied(*a, **kw): raise PermissionError('Network disabled in Sapiens2 worker')
    socket.create_connection = denied
    socket.socket.connect = denied
    socket.socket.connect_ex = denied
