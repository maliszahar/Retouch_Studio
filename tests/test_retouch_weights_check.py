"""Probe contracts with fake children; not a real checkpoint/Windows GPU run."""
import hashlib
import importlib.util
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
import zipfile

import pytest

ROOT=Path(__file__).resolve().parents[1]
TOOL=ROOT/'tools/retouch_weights_check'

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

probe=load('weights_probe',TOOL/'probe.py')
package=load('weights_package',ROOT/'scripts/package_retouch_weights_check.py')


def fake_runtime(tmp_path):
    runtime=tmp_path/'runtime';(runtime/'venv').mkdir(parents=True)
    (runtime/'.skin_compare_owner').write_text('retouch-skin-compare-1.0.0')
    (runtime/'venv/pyvenv.cfg').write_text('include-system-site-packages = false')
    return runtime


def test_hash_identity_reports_match_and_mismatch_without_loading_pickle(tmp_path):
    file=tmp_path/'weights.pt';file.write_bytes(b'test-data')
    sha=hashlib.sha256(file.read_bytes()).hexdigest()
    info=probe.checkpoint_info(file,9,sha)
    assert info['checkpoint_matches_candidate']
    assert info['checkpoint_sha256']==sha
    assert not probe.checkpoint_info(file)['checkpoint_matches_candidate']
    assert str(file) not in json.dumps(info)
    link=tmp_path/'link';link.symlink_to(file)
    with pytest.raises(probe.ProbeError,match='ярлик'):probe.checkpoint_info(link)
    with pytest.raises(probe.ProbeError):probe.checkpoint_info(tmp_path/'absent')


def test_runtime_is_explicit_existing_owned_isolated_venv(tmp_path,monkeypatch):
    runtime=fake_runtime(tmp_path)
    monkeypatch.setattr(sys,'prefix',str(runtime/'venv'))
    monkeypatch.setattr(sys,'version_info',(3,12,8))
    probe.verify_runtime(runtime)
    (runtime/'.skin_compare_owner').write_text('sam31-safe-test-1.0.1')
    with pytest.raises(probe.ProbeError,match='SAM'):probe.verify_runtime(runtime)


def test_no_system_or_wrong_interpreter_adoption(tmp_path,monkeypatch):
    runtime=fake_runtime(tmp_path)
    monkeypatch.setattr(sys,'version_info',(3,12,8))
    monkeypatch.setattr(sys,'prefix',str(tmp_path/'sam-env'))
    with pytest.raises(probe.ProbeError,match='Python 3.12'):probe.verify_runtime(runtime)
    monkeypatch.setattr(sys,'prefix',str(runtime/'venv'))
    (runtime/'venv/pyvenv.cfg').write_text('include-system-site-packages = true')
    with pytest.raises(probe.ProbeError):probe.verify_runtime(runtime)


def test_hash_mismatch_stops_before_import_inference_network_disabled(tmp_path,monkeypatch):
    file=tmp_path/'weights.pt';file.write_bytes(b'not-real-weights')
    monkeypatch.setattr(probe,'verify_runtime',lambda r:None)
    monkeypatch.setattr(probe,'engine_is_running',lambda:False)
    monkeypatch.setattr(probe,'offline',lambda:pytest.fail('too early'))
    monkeypatch.setattr(probe,'inference',lambda *a:pytest.fail('must not import Torch'))
    out=probe.worker(file,tmp_path)
    assert out['status']=='error' and out['error_code']=='checkpoint_differs'
    assert 'checkpoint_sha256' in out
    assert str(file) not in json.dumps(out)


def test_engine_listener_blocks_model_load(tmp_path,monkeypatch):
    monkeypatch.setattr(probe,'verify_runtime',lambda r:None)
    monkeypatch.setattr(probe,'engine_is_running',lambda:True)
    monkeypatch.setattr(probe,'checkpoint_info',lambda *a:pytest.fail('must refuse before model IO'))
    out=probe.worker(tmp_path/'checkpoint',tmp_path)
    assert out['error_code']=='engine_running'


def test_offline_denies_connections_without_destroying_buffers(monkeypatch):
    # Patch everything offline() modifies, so the test cannot affect later HTTP QA.
    for key in ('HF_TOKEN','HUGGING_FACE_HUB_TOKEN','HUGGINGFACE_TOKEN','HF_HUB_OFFLINE',
                'TRANSFORMERS_OFFLINE','HF_HUB_DISABLE_TELEMETRY','HF_HUB_DISABLE_IMPLICIT_TOKEN',
                'DO_NOT_TRACK','TORCH_FORCE_WEIGHTS_ONLY_LOAD','TOKENIZERS_PARALLELISM','PYTHONDONTWRITEBYTECODE'):
        monkeypatch.setenv(key,'original-value')
    for obj,key in ((socket,'create_connection'),(socket.socket,'connect'),(socket.socket,'connect_ex')):
        monkeypatch.setattr(obj,key,getattr(obj,key))
    import os
    probe.offline()
    assert 'HF_TOKEN' not in os.environ
    assert os.environ['TORCH_FORCE_WEIGHTS_ONLY_LOAD']=='1'
    with pytest.raises(PermissionError):socket.create_connection(('example.org',443))
    with socket.socket() as sock:
        with pytest.raises(PermissionError):sock.connect(('127.0.0.1',8765))


def command(source):return [sys.executable,'-c',source]


def test_result_accepted_only_after_owned_process_exit():
    out=probe.run_child(command('import json;print(json.dumps({"status":"success"}))'),timeout=5)
    assert out['child_exit_confirmed'] is True


@pytest.mark.parametrize('source,code',[
    ('raise SystemExit(3)','child_crash'),
    ('print("not json")','invalid_reply'),
    ('print("[]")','invalid_reply'),
    ('print(\'{"status":"unknown"}\')','invalid_reply'),
    ('print("x"*(1024*1024+1))','oversize_reply')])
def test_bad_worker_results_are_not_success(source,code):
    with pytest.raises(probe.ProbeError) as error:probe.run_child(command(source),timeout=5)
    assert error.value.code==code


def test_deadline_kills_waits_and_never_starts_next_model(tmp_path):
    pidfile=tmp_path/'child.pid'
    source=f'import os,time;open({str(pidfile)!r},"w").write(str(os.getpid()));time.sleep(60)'
    start=time.monotonic()
    with pytest.raises(probe.ProbeError) as error:probe.run_child(command(source),timeout=.5)
    assert error.value.code=='timeout' and time.monotonic()-start<10
    import os
    pid=int(pidfile.read_text())
    with pytest.raises(ProcessLookupError):os.kill(pid,0)


def test_truthful_report_flags_never_claim_quality_or_photoshop():
    out=probe.base_report()
    for key in ('photos_used','quality_validated','photoshop_tested','packages_installed','weights_uploaded'):
        assert out[key] is False


def test_bounded_wait_quarantine_on_unconfirmed_death(monkeypatch):
    class Stuck:
        def communicate(self,timeout):raise subprocess.TimeoutExpired('fake',timeout)
        def kill(self):pass
    monkeypatch.setattr(probe.subprocess,'Popen',lambda *a,**k:Stuck())
    with pytest.raises(probe.ProbeError) as error:probe.run_child(['synthetic'],timeout=.1)
    assert error.value.code=='child_exit_unconfirmed'


def test_package_has_exact_code_no_weights_no_installer_or_environment(tmp_path,monkeypatch):
    monkeypatch.setattr(package,'OUT',tmp_path/'check.zip')
    package.main();first=package.OUT.read_bytes();package.main();assert first==package.OUT.read_bytes()
    with zipfile.ZipFile(package.OUT) as archive:
        names={n.removeprefix(package.PREFIX) for n in archive.namelist()}
        assert names==set(package.payload())
        receipt=json.loads(archive.read(package.PREFIX+'package_files.json'))
        assert receipt['models_included'] is False
        for name,meta in receipt['files'].items():
            data=archive.read(package.PREFIX+name)
            assert len(data)==meta['size']
            assert hashlib.sha256(data).hexdigest()==meta['sha256']
        assert not any(n.endswith(('.pt','.pth','.onnx','.safetensors','.exe')) or '/runtime/' in n for n in names)
        bat=archive.read(package.PREFIX+'START_CHECK.bat')
        assert b'\r\n' in bat and b'\n' not in bat.replace(b'\r\n',b'')
        assert archive.read(package.PREFIX+'start_check.ps1').startswith(b'\xef\xbb\xbf')


def test_source_contract_no_install_upload_or_unsafe_fallback():
    src=(TOOL/'probe.py').read_text()
    ps=(TOOL/'start_check.ps1').read_text(encoding='utf-8-sig')
    assert 'weights_only=True' in src and 'strict=True' in src
    assert 'map_location="cpu"' in src # Safe loading then explicit CUDA model.
    assert 'model.to("cuda")' in src and 'torch.inference_mode()' in src
    assert 'sys.executable,"-s"' in src and 'communicate(timeout=timeout)' in src
    assert 'pip install' not in ps and 'Invoke-WebRequest' not in ps
    assert 'PYTHONDONTWRITEBYTECODE' in ps
    assert '--report $report' in ps and 'RESULT.txt' in ps
    assert 'STOP_LOCAL_ENGINE.bat' in ps
