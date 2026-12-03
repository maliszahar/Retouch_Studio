"""Download immutable, hash-checked experimental model files to the user's model folder."""
import hashlib
import os
import shutil
import tempfile
import urllib.request
from pathlib import Path

DEST = Path(r'D:\model AI fotoshop')
REV = 'e5218e8d47d7c50077f27f9893a28e0ef2ad5656'
GH_REV = '9ab69f40447402f4c677b44fae76c6e54ea288bd'
HUB = 'https://huggingface.co/tori29umai/rtmdet-ins-onnx-person-masks/resolve/' + REV + '/models/'
GIT = 'https://raw.githubusercontent.com/Kazuhito00/MobileSAM-ONNX-Sample/' + GH_REV + '/onnx_model/'
FILES = [
 ('rtmdet-ins_s_640x640.onnx', HUB + 's/rtmdet-ins_s_640x640.onnx', '9cd1787fbf3eb2bd64cc2d8154f41c036f5484b85599e1cbe0227a2dc5a4a08b'),
 ('rtmdet-ins_m_640x640.onnx', HUB + 'm/rtmdet-ins_m_640x640.onnx', 'a003bce80316e03467c2c2b483df2d5c0398220c2357a44f9bf985929f7eb052'),
 ('rtmdet-ins_x_640x640.onnx', HUB + 'x/rtmdet-ins_x_640x640.onnx', 'ec775b61f5574a71c4475ba95f51738525e25e913ade835d71998d1dc1947b88'),
 ('vit_t_encoder.onnx', GIT + 'vit_t_encoder.onnx', 'c51e08124f9ec76a6033251b627dfc930d66016ec5d80a30e2e8015ac3dc517c'),
 ('vit_t_decoder.onnx', GIT + 'vit_t_decoder.onnx', '2542b80880d35c8ed7ea104873b5df0ba15499c325f135eb52d616182039baf8'),
]


def filehash(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def download_one(dest, name, url, expected):
    target = dest / name
    if target.exists():
        if filehash(target) == expected:
            print(f'OK: {name} already exists and matches SHA256', flush=True)
            return True
        print(f'ERROR: {name} exists but has a different SHA256. It was NOT changed.', flush=True)
        return False
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(prefix='.rs-download-', suffix='.part', dir=str(dest))
        print(f'Downloading {name} ...', flush=True)
        req = urllib.request.Request(url, headers={'User-Agent': 'Retouch-Studio-model-test/1.8.0'})
        sha = hashlib.sha256()
        downloaded = 0
        last_reported = 0
        with os.fdopen(fd, 'wb') as out, urllib.request.urlopen(req, timeout=90) as response:
            while True:
                data = response.read(1024 * 1024)
                if not data:
                    break
                out.write(data)
                sha.update(data)
                downloaded += len(data)
                if downloaded - last_reported >= 20 * 1024 * 1024:
                    print(f'  {downloaded // (1024 * 1024)} MiB downloaded', flush=True)
                    last_reported = downloaded
        if sha.hexdigest() != expected:
            raise ValueError('SHA256 mismatch; download discarded')
        # Hard links are efficient on NTFS; fall back to exclusive copy on filesystems
        # that do not support them. Never overwrite a pre-existing model.
        try:
            os.link(tmp, target)
        except FileExistsError:
            raise
        except OSError:
            created = False
            try:
                with open(target, 'xb') as final:
                    created = True
                    with open(tmp, 'rb') as source:
                        shutil.copyfileobj(source, final, 1024 * 1024)
            except Exception:
                if created:
                    try: target.unlink()
                    except OSError: pass
                raise
        print(f'OK: {name}', flush=True)
        return True
    except Exception as e:
        print(f'ERROR: {name}: {type(e).__name__}: {e}', flush=True)
        return False
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass


def main():
    if not DEST.is_dir():
        print('ERROR: Model folder was not found:', DEST, flush=True)
        return 1
    results = [download_one(DEST, *entry) for entry in FILES]
    print('\nResults:', sum(results), '/', len(results), 'model files verified.', flush=True)
    print('Existing BiRefNet portrait is used only if already present; it is not downloaded.', flush=True)
    return 0 if all(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
