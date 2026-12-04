"""Current launcher packaging; no claim of executing Windows/WSH in Linux."""
import io
import json
from pathlib import Path
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / 'Retouch_Studio/local_engine'
VERSION = json.loads((ENGINE / 'manifest.json').read_text())['version']
FILES = ['panel_lifecycle.js', 'engine_start.ps1', 'engine_control.ps1', 'register_engine.ps1',
         'engine_connection.js', 'START_LOCAL_ENGINE.bat',
         'REGISTER_START_BUTTON.bat', 'STOP_LOCAL_ENGINE.bat']


@pytest.mark.parametrize('name', FILES)
def test_new_launcher_is_in_both_archives_and_matches_source(name):
    with zipfile.ZipFile(ROOT / f'Retouch_Studio_{VERSION}_full.zip') as package:
        expected = (ENGINE / name).read_bytes()
        assert package.read('local_engine/' + name) == expected
        with zipfile.ZipFile(io.BytesIO(package.read(f'Retouch_Studio_{VERSION}.ccx'))) as ccx:
            assert ccx.read(name) == expected


def test_package_excludes_generated_registration_logs_and_local_settings():
    with zipfile.ZipFile(ROOT / f'Retouch_Studio_{VERSION}_full.zip') as package:
        with zipfile.ZipFile(io.BytesIO(package.read(f'Retouch_Studio_{VERSION}.ccx'))) as ccx:
            for names in [package.namelist(), ccx.namelist()]:
                assert not any(name.endswith(('.log', '.vbs', 'stop.flag', 'settings.json', 'sam31_config.json')) for name in names)
        assert package.testzip() is None
    assert (ROOT / f'Retouch_Studio_{VERSION}.zip').read_bytes() == (ROOT / f'Retouch_Studio_{VERSION}_full.zip').read_bytes()


@pytest.mark.parametrize('name', ['REGISTER_START_BUTTON.bat', 'START_LOCAL_ENGINE.bat', 'STOP_LOCAL_ENGINE.bat'])
def test_package_also_replaces_obsolete_root_bats(name):
    with zipfile.ZipFile(ROOT / f'Retouch_Studio_{VERSION}_full.zip') as package:
        wrapper = package.read(name)
        assert wrapper == (ROOT / 'Retouch_Studio' / name).read_bytes()
        assert ('call "%~dp0local_engine\\' + name + '"').encode() in wrapper
        assert b'reg import' not in wrapper.lower()
        assert b'Stop-Process' not in wrapper


@pytest.mark.parametrize('old_version', ['2.0.21', '2.0.22', '2.0.23', '2.0.24'])
def test_new_experiment_requires_new_engine_but_preserves_model_configuration(old_version):
    """2.0.25 adds an experiment response, unlike the old UI-only releases."""
    import re
    main = (ENGINE / 'main.js').read_text()
    builds = json.loads(re.search(r'const COMPATIBLE_ENGINE_BUILDS = (\[[^\n]+\]);', main)[1])
    assert builds == [VERSION, '2.0.25']
    assert old_version not in builds
    with zipfile.ZipFile(ROOT / f'Retouch_Studio_{old_version}_full.zip') as old:
        assert b'box_experiment' not in old.read('local_engine/sam31_worker.py')
        for name in ['sam31_runtime.py', 'sam31_model.py', 'sam31_gpu_probe.py', 'mask_composition.py']:
            baseline = old.read('local_engine/' + name).decode().replace(old_version, 'VERSION')
            current = (ENGINE / name).read_text().replace(VERSION, 'VERSION')
            assert current == baseline, name


def test_ui_only_readout_fix_accepts_identical_2025_engine():
    with zipfile.ZipFile(ROOT / 'Retouch_Studio_2.0.25_full.zip') as old:
        for name in ['server.py', 'people_workflow.py', 'people_worker.py', 'sam31_worker.py',
                     'sam31_runtime.py', 'sam31_model.py', 'sam31_gpu_probe.py', 'mask_composition.py',
                     'sam31_contact.py', 'sam31_boxes.py', 'sam31_diagnostics.py', 'perf_trace.py']:
            baseline = old.read('local_engine/' + name).decode().replace('2.0.25', 'VERSION')
            current = (ENGINE / name).read_text().replace(VERSION, 'VERSION')
            assert current == baseline, name
