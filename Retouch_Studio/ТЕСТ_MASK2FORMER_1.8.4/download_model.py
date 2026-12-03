"""Fetch a pinned Mask2Former model into a dedicated D: folder without overwriting."""
import hashlib
import os
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

MODEL_DIR = Path(r'D:\model AI fotoshop\Mask2Former_Large')
REVISION = 'd8f2bced294e26108e73d48bb7a7094c9bc7c71d'
BASE = f'https://huggingface.co/facebook/mask2former-swin-large-coco-instance/resolve/{REVISION}/'
# Git blob SHA-1 for small files; SHA-256 for the large safetensors file.
FILES = {
    'config.json': ('git', 79768, 'b55980ba129b289c2f8fd4d8527a3323c947b2ca'),
    'preprocessor_config.json': ('git', 537, '3cbaa0c8455d138fccc8a92673ffef9d3b7862da'),
    'model.safetensors': ('sha256', 866184616, 'b49f0f6fae52be4499cfcb1ac60d97a88a742244a8f1ff219518aee9fc9b46db'),
}


def valid(path, kind, size, expected):
    if not path.is_file() or path.stat().st_size != size: return False
    h = hashlib.sha1() if kind == 'git' else hashlib.sha256()
    if kind == 'git': h.update(f'blob {size}\0'.encode())
    with path.open('rb') as inp:
        for data in iter(lambda: inp.read(1024 * 1024), b''): h.update(data)
    return h.hexdigest() == expected


def download_one(directory, name, entry):
    kind, size, expected = entry
    dest = directory / name
    if dest.exists():
        if valid(dest, kind, size, expected):
            print(f'OK, already exists: {name}', flush=True); return
        raise RuntimeError(f'Existing {dest} has a different hash. NOT overwritten.')
    fd, temp = tempfile.mkstemp(prefix='.mask2former-', suffix='.part', dir=directory)
    temp = Path(temp)
    try:
        print(f'Downloading {name} ({size // 1024 // 1024} MiB)...', flush=True)
        req = urllib.request.Request(BASE + name, headers={'User-Agent':'RetouchStudioTest/1.8.4'})
        with os.fdopen(fd, 'wb') as out, urllib.request.urlopen(req, timeout=90) as resp:
            total = 0; last = 0
            while True:
                block = resp.read(1024 * 1024)
                if not block: break
                out.write(block); total += len(block)
                if total - last >= 50 * 1024 * 1024:
                    print(f'  {total // 1024 // 1024} MiB', flush=True); last = total
        if not valid(temp, kind, size, expected): raise ValueError(f'Hash/size check failed for {name}')
        # Hard-link atomically without replacing an existing file; support filesystems
        # without hard links using exclusive creation and a guarded copy.
        try:
            os.link(temp, dest)
        except FileExistsError:
            raise RuntimeError(f'{dest} appeared during download; not overwritten')
        except OSError:
            created = False
            try:
                with dest.open('xb') as out, temp.open('rb') as inp:
                    created = True
                    shutil.copyfileobj(inp, out, 1024 * 1024)
            except BaseException:
                if created: dest.unlink(missing_ok=True)
                raise
        print(f'Verified: {name}', flush=True)
    finally:
        temp.unlink(missing_ok=True)


def main():
    try:
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        for name, entry in FILES.items(): download_one(MODEL_DIR, name, entry)
        print('All three model files are verified:', MODEL_DIR, flush=True)
        return 0
    except Exception as e:
        print('DOWNLOAD FAILED:', e, flush=True)
        return 1


if __name__ == '__main__': sys.exit(main())
