"""Pinned model downloads to the user's model drive; existing files never overwritten."""
import hashlib, os, shutil, tempfile, urllib.request
from pathlib import Path

MODEL_DIR = Path(r'D:\model AI fotoshop')
ITEMS = {
    'rfdetr-seg-medium.onnx': ('https://huggingface.co/besit/rfdetr-onnx/resolve/d5e9262d1081d2a6763a7b55402f833182b699e9/rfdetr-seg-medium.onnx', 138376531, '33f97a068ea7de3892e4cbc3825e15c5418be818506d7f39f44e1fb1f7ab6abb'),
    'sam2.1_hiera_tiny_encoder.onnx': ('https://huggingface.co/voxide/voxide-models/resolve/31e121145b38096cce0640dcb85fd7d3b9a63e59/sam2.1_hiera_tiny_encoder.onnx', 109471930, 'ac335045c272ef63a74488da140fe4cf2e8ddd5db2e65c4ad29949964ac81720'),
    'sam2.1_hiera_tiny_decoder.onnx': ('https://huggingface.co/voxide/voxide-models/resolve/31e121145b38096cce0640dcb85fd7d3b9a63e59/sam2.1_hiera_tiny_decoder.onnx', 16520098, '1e1e45efa3f9e6072e3d99a4f387c57d227703d5e54a4aee1c66f91872a892f0'),
}

def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''): h.update(b)
    return h.hexdigest()


def verify(name):
    _, size, expected = ITEMS[name]
    p = MODEL_DIR / name
    if not p.is_file() or p.stat().st_size != size or digest(p) != expected:
        raise ValueError(f'Missing or incorrect model (not modified): {p}')
    return p


def install(name):
    url, size, expected = ITEMS[name]
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    dest = MODEL_DIR / name
    if dest.exists():
        verify(name)
        print('Already verified:', dest, flush=True)
        return
    fd, tmp_name = tempfile.mkstemp(prefix='.retouch188-', suffix='.part', dir=MODEL_DIR)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        print('Downloading:', name, flush=True)
        request = urllib.request.Request(url, headers={'User-Agent':'RetouchStudio/1.8.8'})
        with urllib.request.urlopen(request, timeout=120) as response, tmp.open('wb') as out:
            total = 0; last = 0
            for block in iter(lambda: response.read(1024 * 1024), b''):
                total += len(block)
                if total > size: raise ValueError('Download larger than expected')
                out.write(block)
                if total-last >= 25*1024*1024:
                    print(' ', total//1024//1024, 'MiB', flush=True); last=total
        if tmp.stat().st_size != size or digest(tmp) != expected:
            raise ValueError('Downloaded file failed SHA-256/size verification: ' + name)
        try: os.link(tmp, dest)
        except FileExistsError: raise FileExistsError('Destination appeared; not overwritten: ' + str(dest))
        except OSError:
            created = False
            try:
                with dest.open('xb') as out, tmp.open('rb') as inp:
                    created = True; shutil.copyfileobj(inp, out, 1024*1024)
            except BaseException:
                if created: dest.unlink(missing_ok=True)
                raise
        print('Installed and verified:', dest, flush=True)
    finally:
        tmp.unlink(missing_ok=True)


if __name__ == '__main__':
    import sys, traceback
    try:
        for n in ITEMS: install(n)
        print('All model files ready.', flush=True)
    except Exception:
        traceback.print_exc(); sys.exit(1)
