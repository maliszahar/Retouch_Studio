"""Bounded automatic detail views; no new weights, no manual contours, no GUI."""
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


class Session:
    def __init__(self, values=None):
        self.values = list(values or [.9] * 20)
        self.calls = 0
        self.feeds = []
    def get_inputs(self): return [NS(name='image', shape=[1, 3, 512, 512], type='tensor(float)')]
    def get_outputs(self): return [NS(name='skin', shape=[1, 3, 512, 512])]
    def run(self, names, feed):
        self.feeds.append(feed['image'].copy())
        value = self.values[min(self.calls, len(self.values)-1)]
        self.calls += 1
        return [np.full((1, 3, 512, 512), value, np.float32)]


def infer(monkeypatch, rgb, person, session):
    monkeypatch.setattr(skin, 'verify_model', lambda path: None)
    loads = []
    def factory(path, **kwargs):
        loads.append(path)
        assert kwargs['providers'] == ['CPUExecutionProvider']
        return session
    progress = []
    result, info = skin.infer_skin(rgb, person, session_factory=factory, progress=progress.append)
    assert len(loads) == 1
    assert info['passes'] == session.calls
    assert progress == sorted(progress) and progress[0] == 20 and progress[-1] == 95
    return result, info


@pytest.mark.parametrize('height,width', [(1, 1), (2, 800), (800, 2), (33, 33), (512, 512), (1493, 565), (1536, 1536)])
def test_at_most_nine_tiles_full_coverage_no_zero_weights(height, width):
    boxes = skin.detail_boxes(height, width)
    assert 1 <= len(boxes) <= 9
    weights = np.zeros((height, width), np.float32)
    for x0, y0, x1, y1 in boxes:
        assert 0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height
        weights[y0:y1, x0:x1] += skin.blend_window(y1-y0, x1-x0)
    assert (weights > 0).all() and np.isfinite(weights).all()


def test_detail_recovers_confident_skin_without_lowering_threshold(monkeypatch):
    rgb = np.full((100, 60, 3), 90, np.uint8); alpha = np.full(rgb.shape[:2], 170, np.uint8)
    # Both global views miss skin, detail sees it. .25*.2+.25*.2+.5*.9 = .55.
    result, info = infer(monkeypatch, rgb, alpha, Session([.2, .2] + [.9] * 9))
    assert np.array_equal(result, alpha)
    assert info['threshold'] == .5 and info['method'] == 'multiscale_v1'


def test_not_a_union_and_not_dilation_false_positive_can_be_removed(monkeypatch):
    rgb = np.full((100, 60, 3), 90, np.uint8); alpha = np.full(rgb.shape[:2], 255, np.uint8)
    result, _ = infer(monkeypatch, rgb, alpha, Session([.9, .1] + [.1] * 9))
    assert not result.any()


def test_square_global_reused_and_one_cpu_session(monkeypatch):
    rgb = np.full((100, 100, 3), [220, 70, 30], np.uint8)
    result, info = infer(monkeypatch, rgb, np.full((100, 100), 255, np.uint8), Session())
    assert info['passes'] == 1 + len(skin.detail_boxes(100, 100)) <= 10
    assert result.all()


def test_one_pixel_and_tiny_photo_are_not_padded_into_false_geometry(monkeypatch):
    rgb = np.array([[[10, 70, 220]]], np.uint8); alpha = np.array([[73]], np.uint8)
    result, info = infer(monkeypatch, rgb, alpha, Session())
    assert result.tolist() == [[73]] and info['passes'] == 1 and info['crop'] == [0, 0, 1, 1]


def test_working_memory_bounded_native_alpha_and_rgb_unchanged(monkeypatch):
    monkeypatch.setattr(skin, 'MAX_ANALYSIS_SIDE', 128)
    rgb = np.full((500, 900, 3), [220, 70, 30], np.uint8)
    alpha = np.zeros((500, 900), np.uint8); alpha[20:430, 70:810] = 255; alpha[20:30, 70:810] = 40
    before_rgb, before_alpha = rgb.copy(), alpha.copy()
    result, info = infer(monkeypatch, rgb, alpha, Session())
    assert max(info['analysis_size']) == 128 and result.shape == alpha.shape
    assert np.array_equal(result, alpha) and np.array_equal(rgb, before_rgb) and np.array_equal(alpha, before_alpha)
    assert info['passes'] <= 11


def test_letterbox_preserves_geometry_and_uses_rgb_not_bgr():
    session = Session()
    rgb = np.full((80, 40, 3), [255, 128, 0], np.uint8)
    score = skin.predict_skin(session, rgb, letterbox=True)
    assert score.shape == (80, 40)
    data = session.feeds[0]
    np.testing.assert_allclose(data[0, :, 256, 256], (np.array([255, 128, 0])/255-[.485, .456, .406])/[.229, .224, .225], rtol=1e-6)
    np.testing.assert_allclose(data[0, :, 256, 0], (np.array([124, 116, 104])/255-[.485, .456, .406])/[.229, .224, .225], rtol=1e-6)
    assert (score > .89).all()


@pytest.mark.parametrize('value', [np.nextafter(np.float32(1), np.float32(2)), -1e-7])
def test_sigmoid_roundoff_accepted_but_clipped(value):
    session = Session([value])
    result = skin.predict_skin(session, np.zeros((10, 10, 3), np.uint8))
    assert np.isfinite(result).all() and result.min() >= 0 and result.max() <= 1


@pytest.mark.parametrize('value', [1.001, -.001, np.nan, np.inf])
def test_real_invalid_scores_still_rejected(value):
    with pytest.raises(ValueError):
        skin.predict_skin(Session([value]), np.zeros((10, 10, 3), np.uint8))


def test_pinned_real_model_detail_smoke_if_cache_present():
    path = ROOT / '.cache/skin_review/kazuhito_large.onnx'
    if not path.is_file(): pytest.skip('optional model cache absent')
    rgb = np.full((140, 80, 3), [190, 100, 70], np.uint8)
    alpha = np.zeros((140, 80), np.uint8); alpha[10:130, 10:70] = 128
    result, info = skin.infer_skin(rgb, alpha, model_path=path)
    assert result.shape == alpha.shape and (result <= alpha).all()
    assert 2 < info['passes'] <= 11 and info['method'] == 'multiscale_v1'


def test_current_archives_contain_exact_automatic_module():
    version = json.loads((ENGINE / 'manifest.json').read_text())['version']
    assert version == '2.0.35'  # legacy CPU module remains packaged unchanged, not selected automatically
    source = (ENGINE / 'skin_mask.py').read_bytes()
    with zipfile.ZipFile(ROOT / f'Retouch_Studio_{version}_full.zip') as archive:
        assert archive.read('local_engine/skin_mask.py') == source
    with zipfile.ZipFile(ROOT / 'Retouch_Studio' / f'Retouch_Studio_{version}.ccx') as archive:
        assert archive.read('skin_mask.py') == source


def test_detail_views_really_receive_original_subregions_not_repeated_global(monkeypatch):
    rgb = np.zeros((100, 100, 3), np.uint8)
    rgb[:, :, 0] = np.arange(100, dtype=np.uint8)[None]
    alpha = np.full((100, 100), 255, np.uint8)
    session = Session()
    infer(monkeypatch, rgb, alpha, session)
    # Square global then first square detail: rightmost RGB red is 99 vs 59.
    def red_at_right(feed): return (feed[0, 0, 256, -1] * .229 + .485) * 255
    assert red_at_right(session.feeds[0]) == pytest.approx(99, abs=.01)
    assert red_at_right(session.feeds[1]) == pytest.approx(59, abs=.01)


def test_late_bad_detail_pass_aborts_without_mutating_source(monkeypatch):
    monkeypatch.setattr(skin, 'verify_model', lambda path: None)
    rgb = np.full((100, 60, 3), 90, np.uint8); alpha = np.full((100, 60), 128, np.uint8)
    before_rgb, before_alpha = rgb.copy(), alpha.copy()
    session = Session([.9, .9, np.nan])
    with pytest.raises(ValueError):
        skin.infer_skin(rgb, alpha, session_factory=lambda *a, **kw: session)
    assert session.calls == 3
    assert np.array_equal(rgb, before_rgb) and np.array_equal(alpha, before_alpha)
