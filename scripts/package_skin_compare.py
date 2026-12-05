"""Deterministic standalone Skin Compare ZIP; explicit allowlist excludes user data."""
from pathlib import Path
import hashlib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = '1.0.0'
SOURCE = ROOT / 'tools' / 'skin_compare'
NAMES = (
    '1_INSTALL.bat', '2_DOWNLOAD_MODELS.bat', '3_START_TEST.bat', '4_SELF_TEST.bat',
    'install.ps1', 'requirements-win.txt', 'constraints.txt', 'core.py',
    'download_models.py', 'gui.py', 'runner.py', 'worker.py', 'self_test.py',
    'README_uk.md', 'TESTING_1.0.0_uk.md',
)


def build():
    output = ROOT / f'Retouch_Skin_Compare_{VERSION}.zip'
    prefix = f'Retouch_Skin_Compare_{VERSION}/'
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(NAMES):
            source = SOURCE / name
            if source.is_symlink(): raise ValueError('Refusing symlink ' + name)
            data = source.read_bytes()
            if name.endswith('.bat'):
                data = data.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')
            info = zipfile.ZipInfo(prefix + name, date_time=(2026, 12, 3, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data, compresslevel=9)
    with zipfile.ZipFile(output) as archive:
        assert archive.testzip() is None
        assert sorted(archive.namelist()) == sorted(prefix + name for name in NAMES)
        for name in NAMES:
            if name.endswith('.bat'):
                assert b'\n' not in archive.read(prefix+name).replace(b'\r\n', b'')
    print(output.name, output.stat().st_size, hashlib.sha256(output.read_bytes()).hexdigest())
    return output


if __name__ == '__main__': build()
