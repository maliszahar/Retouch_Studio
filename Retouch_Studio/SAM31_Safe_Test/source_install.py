"""SAM31 Safe Test 1.0.1: extract only the pinned official Python package, fail closed."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import zipfile

COMMIT = "31cb7e624e4fe95301b1be1d4e809111593d2e45"
ARCHIVE_SHA256 = "b5d93fa6f000ab42b1768e8c0f00074004165fabd55dfd9947347fa36ffd0a2f"


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(8*1024*1024), b''): h.update(block)
    return h.hexdigest()


def verify_source(target):
    target = Path(target)
    if (target/'.pinned_commit').read_text().strip() != COMMIT:
        raise ValueError('Unexpected source commit')
    files = json.loads((target/'.source_hashes.json').read_text())
    for name, expected in files.items():
        parts = PurePosixPath(name).parts
        if not parts or any(p in ('..', '.') for p in parts) or PurePosixPath(name).is_absolute():
            raise ValueError('Invalid source manifest path')
        if digest(target.joinpath(*parts)) != expected:
            raise ValueError('Official source was modified: '+name)
    if 'sam3/model_builder.py' not in files:
        raise ValueError('Incomplete official source manifest')


def extract(archive, target):
    if digest(archive) != ARCHIVE_SHA256:
        raise ValueError('Official archive hash mismatch; no files extracted. Do not disable this check.')
    target = Path(target)
    if target.exists():
        verify_source(target)
        return
    names = {}
    prefix = f'sam3-{COMMIT}/'
    with zipfile.ZipFile(archive) as source:
        for item in source.infolist():
            if not item.filename.startswith(prefix) or item.is_dir(): continue
            name = item.filename[len(prefix):]
            if not (name.startswith('sam3/') or name in ('README.md','pyproject.toml','LICENSE','MANIFEST.in')): continue
            parts = PurePosixPath(name).parts
            if not parts or '..' in parts or PurePosixPath(name).is_absolute() or '\\' in name:
                raise ValueError('Unsafe archive path')
            if item.file_size > 16*1024*1024 or len(names) >= 5000:
                raise ValueError('Unexpected official archive size')
            data = source.read(item)
            destination = target.joinpath(*parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open('xb') as output: output.write(data)
            names[name] = hashlib.sha256(data).hexdigest()
    (target/'.pinned_commit').write_text(COMMIT)
    (target/'.source_hashes.json').write_text(json.dumps(names,indent=2))
    verify_source(target)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('archive',type=Path);parser.add_argument('target',type=Path)
    args=parser.parse_args();extract(args.archive,args.target)
