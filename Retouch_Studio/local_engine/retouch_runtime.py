"""Read-only reuse of the installed Skin Compare runtime and existing weights.

No pip, downloads, hub access or environment/model writes. Local config contains
only checkpoint paths explicitly selected in Photoshop, never executables.
"""
import json
import os
from pathlib import Path

CONFIG = Path(__file__).with_name('retouch_config.json')
MODEL_ROOT = Path(r'D:\model AI fotoshop')
MODES = ('soft_local', 'abpn', 'soft')
STAGES = ('retouch_prepare', 'retouch_parse', 'retouch_detect', 'retouch_inpaint', 'retouch_blend', 'retouch_finish')
NAMES = {'parser': 'resnet18.pt', 'generator': 'pytorch_model.pt', 'local': 'joint_20210926.pth'}


def paths(config_path=CONFIG, root=MODEL_ROOT):
    config = json.loads(Path(config_path).read_text(encoding='utf-8-sig')) if Path(config_path).is_file() else {}
    if not isinstance(config, dict) or set(config) - set(NAMES):
        raise ValueError('Некоректний retouch_config.json')
    result = {}
    for key, name in NAMES.items():
        candidates = [Path(config[key])] if key in config else [Path(root)/'retouch_photo_test_1.0.0'/name, Path(root)/name]
        result[key] = next((p for p in candidates if p.is_file()), candidates[0])
    return result


def configure(payload, config_path=CONFIG):
    if not isinstance(payload, dict) or set(payload) != {'kind', 'path'} or payload['kind'] not in NAMES:
        raise ValueError('Оберіть parser, generator або local')
    name = payload['path']
    if not isinstance(name, str) or not name or len(name) > 2048:
        raise ValueError('Некоректний шлях checkpoint')
    file = Path(name)
    if not file.is_absolute() or not file.is_file() or file.is_symlink() or file.name != NAMES[payload['kind']]:
        raise ValueError('Виберіть наявний файл ' + NAMES[payload['kind']])
    # Content hash is checked in the short-lived worker BEFORE torch.load.
    current = paths(config_path)
    current[payload['kind']] = file
    temp = Path(str(config_path) + '.tmp')
    try:
        temp.write_text(json.dumps({k: str(v) for k, v in current.items()}, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temp, config_path)
    finally:
        if temp.exists(): temp.unlink()
    return {'ok': True, 'kind': payload['kind']}


def resolve():
    from sapiens_runtime import resolve_runtime
    runtime = resolve_runtime()
    return runtime, paths()
