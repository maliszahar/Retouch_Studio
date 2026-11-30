"""Install pinned GPL-3.0 SAM-pose2seg sources and weights without overwriting."""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
SOURCE_DIR = HERE / '.sam_source'
MODEL_PATH = Path(r'D:\model AI fotoshop\SAM-pose2seg_hiera_b+.pt')
SRC_REV = '49a070a6f8396147323b1c4959474077dbe2ce8e'
SRC_URL = f'https://codeload.github.com/MiraPurkrabek/BBoxMaskPose/zip/{SRC_REV}'
SRC_SHA = 'e8e435d8f33323cc25058d1de080819e31af2a88ffa6574c2f9e3288b81560b2'
MANIFEST_SHA = '851eac6fdca1e611ef170bf0f5247e9dc7fa54e15e59150bb7fef55a3c6ca276'
WEIGHT_URL = 'https://huggingface.co/vrg-prague/BBoxMaskPose/resolve/cfc89052cf16655a52889f1f4e1b866e74a6c19c/SAM-pose2seg_hiera_b%2B.pt'
WEIGHT_SHA = 'c89ee52fdc323f61ec5c52075d49bebb7b4e76f39b4e1e0c87b331bf0dcd3b98'
WEIGHT_SIZE = 357549748
WRAPPER = b'# Test-only package wrapper; upstream source is GPL-3.0.\n'


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''): h.update(block)
    return h.hexdigest()


def manifest():
    path = HERE / 'sam_source_manifest.json'
    if sha256(path) != MANIFEST_SHA: raise ValueError('Source manifest is damaged')
    result = json.loads(path.read_text(encoding='utf-8'))
    for name in result:
        part = PurePosixPath(name)
        if part.is_absolute() or '..' in part.parts or '\\' in name:
            raise ValueError('Invalid source manifest path')
    return result


def source_ok(folder):
    expected = manifest()
    wrapper = folder / 'bboxmaskpose' / '__init__.py'
    if not wrapper.is_file() or wrapper.read_bytes() != WRAPPER: return False
    for name, checksum in expected.items():
        file = folder / 'bboxmaskpose' / 'sam2' / Path(*PurePosixPath(name).parts)
        if not file.is_file() or sha256(file) != checksum: return False
    return True


def fetch(url, path, expected_sha, expected_size=None):
    req = urllib.request.Request(url, headers={'User-Agent': 'RetouchStudioTest/1.8.6'})
    print('Downloading:', url, flush=True)
    with urllib.request.urlopen(req, timeout=90) as r, Path(path).open('wb') as out:
        n = 0; last = 0
        for data in iter(lambda: r.read(1024 * 1024), b''):
            out.write(data); n += len(data)
            if n - last >= 30 * 1024 * 1024:
                print(f'  {n // 1024 // 1024} MiB', flush=True); last = n
    if (expected_size is not None and Path(path).stat().st_size != expected_size) or sha256(path) != expected_sha:
        raise ValueError('Downloaded file failed hash/size verification')


def install_source():
    if SOURCE_DIR.exists():
        if source_ok(SOURCE_DIR): print('SAM source already verified.', flush=True); return
        raise ValueError(f'Existing source folder invalid; not overwritten: {SOURCE_DIR}')
    files = manifest()
    with tempfile.TemporaryDirectory(prefix='.sam-setup-', dir=HERE) as tmp:
        tmp = Path(tmp); archive = tmp / 'source.zip'
        fetch(SRC_URL, archive, SRC_SHA)
        stage = tmp / 'stage'; base = stage / 'bboxmaskpose' / 'sam2'
        base.mkdir(parents=True)
        (stage / 'bboxmaskpose' / '__init__.py').write_bytes(WRAPPER)
        prefix = f'BBoxMaskPose-{SRC_REV}/bboxmaskpose/sam2/'
        with zipfile.ZipFile(archive) as z:
            for name, digest in files.items():
                dest = base / Path(*PurePosixPath(name).parts)
                dest.parent.mkdir(parents=True, exist_ok=True)
                content = z.read(prefix + name)
                if hashlib.sha256(content).hexdigest() != digest: raise ValueError(f'Source mismatch: {name}')
                dest.write_bytes(content)
            (stage / 'LICENSE-BBoxMaskPose.txt').write_bytes(z.read(f'BBoxMaskPose-{SRC_REV}/LICENSE'))
        if not source_ok(stage): raise ValueError('Installed source failed verification')
        # On Windows rename fails if the destination already exists. Do not replace it.
        if SOURCE_DIR.exists(): raise FileExistsError('Source folder appeared during setup; not overwritten')
        os.rename(stage, SOURCE_DIR)
    print('SAM source installed and verified.', flush=True)


def install_weight():
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    if MODEL_PATH.exists():
        if MODEL_PATH.stat().st_size == WEIGHT_SIZE and sha256(MODEL_PATH) == WEIGHT_SHA:
            print('SAM weights already verified.', flush=True); return
        raise ValueError(f'Existing model differs; not overwritten: {MODEL_PATH}')
    fd, name = tempfile.mkstemp(prefix='.sam-pose-', suffix='.part', dir=MODEL_PATH.parent)
    os.close(fd); tmp = Path(name)
    try:
        fetch(WEIGHT_URL, tmp, WEIGHT_SHA, WEIGHT_SIZE)
        try: os.link(tmp, MODEL_PATH)
        except FileExistsError: raise FileExistsError('Model appeared during setup; not overwritten')
        except OSError:
            created = False
            try:
                with MODEL_PATH.open('xb') as out, tmp.open('rb') as inp:
                    created = True
                    shutil.copyfileobj(inp, out, 1024 * 1024)
            except BaseException:
                if created: MODEL_PATH.unlink(missing_ok=True)
                raise
        print('SAM weights installed and verified.', flush=True)
    finally: tmp.unlink(missing_ok=True)


def main():
    try:
        install_source(); install_weight(); return 0
    except Exception as e:
        print('SETUP FAILED:', e, flush=True); return 1


if __name__ == '__main__': sys.exit(main())
