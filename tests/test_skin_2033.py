"""Skin-only contracts; synthetic RGB, no user photo writes, no Windows GUI claim."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import zipfile

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / 'Retouch_Studio/local_engine'
sys.path.insert(0, str(ENGINE))
import skin_mask as skin
import people_worker as worker
import people_workflow as bridge


def scene():
    rgb = np.zeros((100, 180, 3), np.uint8)
    rgb[:] = [220, 70, 30]  # RGB, not BGR/green display overlay
    person = np.zeros(rgb.shape[:2], np.uint8)
    person[20:80, 40:100] = 255
    person[20, 40:100] = 80
    return rgb, person


class Session:
    def __init__(self, scores=None, shape=None):
        self.scores = np.full((1, 3, 512, 512), .9, np.float32) if scores is None else scores
        self.shape = shape or [1, 3, 512, 512]
        self.data = None
    def get_inputs(self):
        return [NS(name='rgb', shape=self.shape, type='tensor(float)')]
    def get_outputs(self):
        return [NS(name='scores', shape=[1, 3, 512, 512])]
    def run(self, names, feed):
        assert names == ['scores']
        self.data = feed['rgb']
        return [self.scores]


def fake_infer(monkeypatch, session=None, rgb=None, person=None):
    monkeypatch.setattr(skin, 'verify_model', lambda path: None)
    session = session or Session()
    def factory(path, **kwargs):
        assert kwargs['providers'] == ['CPUExecutionProvider']
        assert kwargs['sess_options'].intra_op_num_threads == 2
        return session
    if rgb is None: rgb, person = scene()
    progress = []
    result, info = skin.infer_skin(rgb, person, session_factory=factory, progress=progress.append)
    return result, info, session, progress


def test_pin_matches_previously_reviewed_model():
    manifest = json.loads((ROOT / 'research/skin/candidate_probe.json').read_text())
    large = manifest['models'][1]
    assert (skin.MODEL_SIZE, skin.MODEL_SHA256) == (large['bytes'], large['sha256'])
    assert str(skin.MODEL_PATH) == r'D:\model AI fotoshop\skin_deeplabv3plus_large_1366.onnx'


def test_missing_wrong_size_and_wrong_hash_never_modify_model(tmp_path, monkeypatch):
    file = tmp_path / 'model.onnx'
    with pytest.raises(FileNotFoundError): skin.verify_model(file)
    file.write_bytes(b'not onnx')
    with pytest.raises(ValueError, match='розмір'): skin.verify_model(file)
    monkeypatch.setattr(skin, 'MODEL_SIZE', file.stat().st_size)
    with pytest.raises(ValueError, match='SHA-256'): skin.verify_model(file)
    assert file.read_bytes() == b'not onnx'
    assert list(tmp_path.iterdir()) == [file]


def test_rgb_imagenet_crop_native_soft_alpha_independent_channel_zero(monkeypatch):
    rgb, person = scene(); before_rgb = rgb.copy(); before_person = person.copy()
    result, info, session, progress = fake_infer(monkeypatch, rgb=rgb, person=person)
    # All three sigmoids high is legal; argmax would wrongly suppress skin.
    assert np.array_equal(result, person)
    assert result.dtype == np.uint8 and result.shape == person.shape
    assert info['crop'] == [36, 16, 104, 84]
    assert info['skin_pixels'] == np.count_nonzero(person)
    assert info['edited'] is False and progress[0] == 20 and progress[-1] == 95
    assert progress == sorted(progress) and info['method'] == 'multiscale_v1'
    data = session.data
    assert data.shape == (1, 3, 512, 512) and data.dtype == np.float32 and data.flags.c_contiguous
    expected = (np.array([220, 70, 30]) / 255 - [.485, .456, .406]) / [.229, .224, .225]
    np.testing.assert_allclose(data[0, :, 10, 10], expected, rtol=1e-6)
    assert np.array_equal(rgb, before_rgb) and np.array_equal(person, before_person)


@pytest.mark.parametrize('score', [0, .5])
def test_clothes_or_hair_never_become_skin_threshold_is_strict(monkeypatch, score):
    session = Session(); session.scores[0, 0] = score
    result, info, _, _ = fake_infer(monkeypatch, session)
    assert not result.any() and info['skin_pixels'] == 0


def test_crop_at_image_border_never_wraps(monkeypatch):
    rgb, person = scene(); person[:] = 0; person[:12, :7] = 128
    result, info, _, _ = fake_infer(monkeypatch, rgb=rgb, person=person)
    assert info['crop'] == [0, 0, 11, 16]
    assert np.array_equal(result, person)


@pytest.mark.parametrize('case', ['empty', 'dimensions', 'rgb_float', 'mask_float'])
def test_invalid_source_rejected_before_model_access(monkeypatch, case):
    rgb, person = scene()
    if case == 'empty': person[:] = 0
    if case == 'dimensions': person = person[:-1]
    if case == 'rgb_float': rgb = rgb.astype(np.float32)
    if case == 'mask_float': person = person.astype(np.float32)
    monkeypatch.setattr(skin, 'verify_model', lambda path: pytest.fail('invalid source reached model'))
    with pytest.raises(ValueError): skin.infer_skin(rgb, person)


@pytest.mark.parametrize('case', ['input_shape', 'output_shape', 'nan', 'negative', 'above_one'])
def test_model_output_contract_failures(monkeypatch, case):
    session = Session()
    if case == 'input_shape': session.shape = [1, 3, 256, 256]
    if case == 'output_shape': session.scores = session.scores[:, :1]
    if case == 'nan': session.scores[0, 0, 0, 0] = np.nan
    if case == 'negative': session.scores[0, 0, 0, 0] = -.1
    if case == 'above_one': session.scores[0, 0, 0, 0] = 1.1
    with pytest.raises(ValueError): fake_infer(monkeypatch, session)


def test_worker_skin_passes_original_rgb_and_only_returns_derived_mask(monkeypatch):
    rgb, person = scene()
    def infer(actual_rgb, actual_person, progress):
        assert np.array_equal(actual_rgb, rgb) and np.array_equal(actual_person, person)
        return person, {'edited': False}
    monkeypatch.setattr(skin, 'infer_skin', infer)
    result = worker.run({'op': 'skin', 'jpeg': worker.png(rgb), 'mask': worker.png(person)})
    assert result['kind'] == 'skin' and 'peer_masks' not in result
    assert np.array_equal(worker.decode(result['mask'], 'L'), person)
    overlay = worker.decode(result['overlay'], 'RGBA')
    assert (overlay[:, :, :3] == [0, 200, 255]).all()
    assert (overlay[:, :, 3][person == 0] == 0).all()


@pytest.mark.parametrize('empty', [False, True])
def test_skin_lasso_uses_existing_editor_then_clips_no_ownership(monkeypatch, empty):
    rgb, person = scene(); current = np.zeros_like(person) if empty else person.copy()
    seen = []
    def edit(actual_rgb, actual_mask, **kwargs):
        assert np.array_equal(actual_rgb, rgb) and np.array_equal(actual_mask, current)
        seen.append(kwargs)
        return {'cancelled': False, 'mask': worker.png(np.full_like(person, 255))}
    monkeypatch.setattr(worker, 'edit', edit)
    request = {'op': 'skin_edit', 'jpeg': worker.png(rgb), 'mask': worker.png(current), 'limit': worker.png(person)}
    before = dict(request); result = worker.run(request)
    assert request == before
    assert seen == [{'blank': empty, 'skin_only': True}]
    assert result['kind'] == 'skin' and result['skin_info']['edited'] is True
    assert np.array_equal(worker.decode(result['mask'], 'L'), person)
    assert 'peer_masks' not in result and 'review' not in result


def test_skin_lasso_cancel_and_reject_peer_or_wrong_limit(monkeypatch):
    rgb, person = scene()
    monkeypatch.setattr(worker, 'edit', lambda *a, **k: {'cancelled': True})
    request = {'op': 'skin_edit', 'jpeg': worker.png(rgb), 'mask': worker.png(person), 'limit': worker.png(person)}
    assert worker.run(request) == {'cancelled': True}
    with pytest.raises(ValueError): worker.run({**request, 'people_masks': []})
    with pytest.raises(ValueError): worker.run({**request, 'limit': worker.png(person[:-1])})
    with pytest.raises(ValueError): worker.run({**request, 'limit': worker.png(np.zeros_like(person))})


@pytest.mark.parametrize('op', ['skin', 'skin_edit'])
def test_jobs_bridge_accepts_both_ops_in_memory(monkeypatch, op):
    from test_people_workflow import await_job
    jobs = bridge.Jobs(lambda payload, **kwargs: {'kind': 'skin', 'seen_op': payload['op']})
    result = jobs.start({'op': op, 'jpeg': 'in-memory-only'})
    done = await_job(jobs, result['job_id'])
    assert done['state'] == 'done' and done['result']['seen_op'] == op


def test_real_pinned_large_cpu_smoke_no_photo_files():
    path = ROOT / '.cache/skin_review/kazuhito_large.onnx'
    if not path.is_file(): pytest.skip('optional external model cache absent')
    rgb, person = scene(); before = person.copy()
    result, info = skin.infer_skin(rgb, person, model_path=path)
    assert result.shape == person.shape and result.dtype == np.uint8
    assert (result <= person).all() and np.array_equal(person, before)
    assert info['ms'] > 0


def test_packaged_skin_is_identical_and_no_weights_or_photos():
    version = json.loads((ENGINE / 'manifest.json').read_text())['version']
    with zipfile.ZipFile(ROOT / f'Retouch_Studio_{version}_full.zip') as archive:
        assert archive.read('local_engine/skin_mask.py') == (ENGINE / 'skin_mask.py').read_bytes()
        assert not any(name.endswith(('.onnx', '.jpg', '.jpeg', '.pt')) for name in archive.namelist())


@pytest.mark.parametrize('op,kind', [('skin', 'sapiens'), ('skin_edit', 'edit')])
def test_execute_routes_to_existing_environment_without_install(tmp_path, monkeypatch, op, kind):
    child = tmp_path / 'synthetic_worker.py'
    child.write_text("import sys,json\np=json.load(sys.stdin)\nprint('RS_WORKFLOW_RESULT:'+json.dumps({'op':p['op']}))\n")
    seen = []
    def discover(actual_kind, **kwargs):
        seen.append(actual_kind)
        return Path(sys.executable)
    monkeypatch.setattr(bridge, 'discover_python', discover)
    monkeypatch.setattr(bridge, 'WORKER', child)
    if op == 'skin':
        import sapiens_runtime
        def resolve():
            seen.append('sapiens')
            return {'python':Path(sys.executable),'runtime':tmp_path,'model_root':tmp_path/'models'}
        monkeypatch.setattr(sapiens_runtime,'resolve_runtime',resolve)
        monkeypatch.setattr(bridge,'SAPIENS_WORKER',child)
    assert bridge.execute({'op': op}, timeout_seconds=5) == {'op': op}
    assert seen == [kind]


def test_real_http_start_poll_for_skin_and_lasso(monkeypatch):
    import importlib.util
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    import threading
    from test_people_workflow import await_job
    spec = importlib.util.spec_from_file_location('rs_skin_server', ENGINE / 'server.py')
    server = importlib.util.module_from_spec(spec); spec.loader.exec_module(server)
    seen = []
    def runner(payload, progress=None):
        seen.append(payload)
        return {'kind': 'skin', 'mask': 'DERIVED'}
    jobs = bridge.Jobs(runner)
    monkeypatch.setattr(bridge, 'JOBS', jobs)
    httpd = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True); thread.start()
    def post(path, payload):
        conn = HTTPConnection('127.0.0.1', httpd.server_port, timeout=5)
        try:
            conn.request('POST', path, json.dumps(payload), {'Host': '127.0.0.1:8765'})
            reply = conn.getresponse(); assert reply.status == 200
            return json.loads(reply.read())
        finally: conn.close()
    try:
        post('/workflow/photo_chunk', {'photo_id': 'memory', 'index': 0, 'total': 1, 'chunk': 'ORIGINAL_RGB'})
        for op in ['skin', 'skin_edit']:
            key = post('/workflow/start', {'op': op, 'photo_id': 'memory', 'mask': 'PERSON', 'limit': 'PERSON'})['job_id']
            await_job(jobs, key)
            reply = post('/workflow/poll', {'job_id': key})
            assert reply['state'] == 'done' and reply['result']['kind'] == 'skin'
        assert [p['op'] for p in seen] == ['skin', 'skin_edit']
        assert all(p['jpeg'] == 'ORIGINAL_RGB' for p in seen)
    finally:
        httpd.shutdown(); httpd.server_close(); thread.join(2)
