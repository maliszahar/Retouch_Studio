"""Build SAM31 Safe Test 1.0.0 from an explicit allowlist; never package user data."""
from pathlib import Path
import hashlib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = '1.0.0'
SOURCE = ROOT / 'Retouch_Studio' / 'SAM31_Safe_Test'
NAMES = (
    '1_INSTALL.bat', '2_START.bat', '3_DIAGNOSTICS.bat', 'install.ps1',
    'launch_gui.py', 'gui.py', 'backend.py', 'gpu_probe.py', 'safe_core.py',
    'run_cli.py', 'source_install.py', 'self_test.py', 'requirements-win.txt',
    'constraints.txt', 'README_uk.md', 'TESTING_1.0.0_uk.md',
)


def build():
    output = ROOT / f'SAM31_Safe_Test_{VERSION}.zip'
    prefix = f'SAM31_Safe_Test_{VERSION}/'
    entries = {}
    for name in NAMES:
        path = SOURCE / name
        if path.is_symlink():
            raise ValueError('No symlinks allowed in the package')
        data = path.read_bytes()
        if path.suffix in ('.bat', '.ps1'):
            data = data.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')
        entries[name] = data
    entries['SHA256SUMS.txt'] = ''.join(
        hashlib.sha256(entries[name]).hexdigest() + '  ' + name + '\n'
        for name in sorted(entries)
    ).encode('utf-8')
    with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(entries):
            info = zipfile.ZipInfo(prefix + name, date_time=(2026, 12, 3, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, entries[name])
    with zipfile.ZipFile(output) as archive:
        assert archive.testzip() is None
        assert set(archive.namelist()) == {prefix + name for name in entries}
        for name, data in entries.items():
            assert archive.read(prefix + name) == data
    print(output.name, output.stat().st_size, hashlib.sha256(output.read_bytes()).hexdigest())
    return output


if __name__ == '__main__':
    build()
