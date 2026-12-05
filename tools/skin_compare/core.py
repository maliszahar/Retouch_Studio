"""Retouch Skin Compare 1.0.0: local-only test contracts, not plugin code."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import socket
import uuid

VERSION = '1.0.0'
HERE = Path(__file__).resolve().parent
MODEL_ROOT = Path(r'D:\model AI fotoshop\skin_compare_1.0.0')
OWNER = 'retouch-skin-compare-1.0.0'
MODELS = {
    'pyrafuse_base': {'name': 'PyraFuse Base', 'repo': 'jamal-one/PyraFuse', 'prefix': 'base/',
        'required': ['base/config.json', 'base/decoder.pt', 'base/ema.pt',
                     'base/backbone/config.json', 'base/backbone/model.safetensors']},
    'sapiens2_04b': {'name': 'Sapiens2 SEG 0.4B', 'repo': 'facebook/sapiens2-seg-0.4b', 'prefix': '',
        'required': ['config.json', 'preprocessor_config.json', 'model.safetensors']},
    'sapiens2_1b': {'name': 'Sapiens2 SEG 1B', 'repo': 'facebook/sapiens2-seg-1b', 'prefix': '',
        'required': ['config.json', 'preprocessor_config.json', 'model.safetensors']},
}
SAPIENS_SKIN = {3: 'Face_Neck', 5: 'Left_Foot', 6: 'Left_Hand', 7: 'Left_Lower_Arm',
    8: 'Left_Lower_Leg', 11: 'Left_Upper_Arm', 12: 'Left_Upper_Leg', 14: 'Right_Foot',
    15: 'Right_Hand', 16: 'Right_Lower_Arm', 17: 'Right_Lower_Leg', 20: 'Right_Upper_Arm',
    21: 'Right_Upper_Leg', 22: 'Torso'}


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for part in iter(lambda: f.read(1024 * 1024), b''): h.update(part)
    return h.hexdigest()


def safe_path(root, relative):
    p = PurePosixPath(relative)
    if not relative or p.is_absolute() or any(x in ('..', '.') for x in p.parts) or '\\' in relative or ':' in relative:
        raise ValueError('Unsafe model filename')
    root = Path(root).resolve()
    result = root.joinpath(*p.parts)
    if not result.resolve().is_relative_to(root): raise ValueError('Path escapes model folder')
    for parent in [result, *result.parents]:
        if parent == root: break
        if parent.is_symlink() or (hasattr(parent, 'is_junction') and parent.is_junction()):
            raise ValueError('Symlink/junction not allowed')
    return result


def owned_directory(path):
    path = Path(path)
    marker = path / '.skin_compare_owner'
    if path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction()):
        raise ValueError('Owned directory cannot be a symlink/junction')
    if path.exists():
        if not marker.is_file() or marker.read_text().strip() != OWNER:
            raise ValueError('Folder exists but is not owned by this test. Use a new empty folder.')
    else:
        path.mkdir(parents=True)
        marker.write_text(OWNER, encoding='ascii')
    return path


def write_new_json(path, value):
    # Exclusive creation: never overwrite a previous report or manifest.
    with Path(path).open('x', encoding='utf-8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)


def verify_bundle(root, key):
    spec = MODELS[key]
    folder = safe_path(root, key)
    manifest = json.loads((folder / 'verified.json').read_text(encoding='utf-8'))
    if manifest.get('version') != VERSION or manifest.get('repo') != spec['repo']:
        raise ValueError('Wrong model manifest')
    revision = manifest.get('revision', '')
    if len(revision) != 40 or any(c not in '0123456789abcdef' for c in revision):
        raise ValueError('Model revision must be a resolved immutable commit')
    files = manifest.get('files', {})
    if not all(name in files for name in spec['required']): raise ValueError('Incomplete checkpoint')
    for name, item in files.items():
        file = safe_path(folder, name)
        if file.stat().st_size != item['size'] or sha256(file) != item['sha256']:
            raise ValueError('Model verification failed: ' + name)
    return folder, manifest


def offline():
    for key in ('HF_TOKEN', 'HUGGING_FACE_HUB_TOKEN', 'HUGGINGFACE_TOKEN'):
        os.environ.pop(key, None)
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1',
        HF_HUB_DISABLE_IMPLICIT_TOKEN='1', DO_NOT_TRACK='1', TORCH_FORCE_WEIGHTS_ONLY_LOAD='1',
        PYTHONDONTWRITEBYTECODE='1', TOKENIZERS_PARALLELISM='false')
    def denied(*args, **kwargs): raise PermissionError('Network is disabled during inference')
    socket.create_connection = denied
    socket.socket.connect = denied
    socket.socket.connect_ex = denied


def check_sapiens_labels(config):
    if config.num_labels != 29: raise ValueError('Expected 29 Sapiens2 classes')
    labels = {int(k): str(v) for k, v in config.id2label.items()}
    for index, expected in SAPIENS_SKIN.items():
        actual = labels.get(index, '')
        if actual.lower() != expected.lower() and actual != 'LABEL_' + str(index):
            raise ValueError('Sapiens2 label mapping changed: ' + str(index))
    return sorted(SAPIENS_SKIN)


def crop_bounds(alpha):
    box = alpha.getbbox()
    if box is None: raise ValueError('Person alpha is empty')
    left, top, right, bottom = box
    pad = max(4, round(max(right-left, bottom-top) * .04))
    return max(0, left-pad), max(0, top-pad), min(alpha.width, right+pad), min(alpha.height, bottom+pad)


def new_run():
    root = owned_directory(HERE / 'results')
    run = root / uuid.uuid4().hex
    run.mkdir()
    return run


def read_person_alpha(path, size):
    from PIL import Image, ImageChops
    with Image.open(path) as source:
        if source.size != size: raise ValueError('Person alpha must match EXIF-oriented photo dimensions')
        if source.mode not in ('1', 'L', 'I;16', 'RGB', 'RGBA'):
            raise ValueError('Use a grayscale PNG alpha, not a colored overlay')
        if source.mode in ('RGB', 'RGBA'):
            red, green, blue = source.convert('RGB').split()
            if ImageChops.difference(red, green).getbbox() or ImageChops.difference(red, blue).getbbox():
                raise ValueError('Colored image is not a grayscale person alpha')
        alpha = source.convert('L')
        if not alpha.getbbox(): raise ValueError('Person alpha is empty')
        return alpha
