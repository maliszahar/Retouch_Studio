"""Synthetic connected-click tests: no models or personal photographs."""
import io
import base64
import json
from pathlib import Path
import sys
import zipfile
import numpy as np
from PIL import Image
import pytest

ENGINE = Path(__file__).resolve().parents[1] / 'Retouch_Studio/local_engine'
sys.path.insert(0, str(ENGINE))
from click_region import edit_click


def scene():
    rgb = np.full((100, 100, 3), (120, 90, 70), np.uint8)
    general = np.full((100, 100), 97, np.uint8)
    masks = [np.zeros((100, 100), np.uint8), general.copy()]
    return rgb, general, masks


def test_add_transfer_alpha_rgb_and_inputs_preserved():
    rgb, general, masks = scene()
    originals = [a.copy() for a in [rgb, general, *masks]]
    result, stats = edit_click(rgb, general, masks, 0, [.5, .5], 0, 'add')
    region = result[0] > 0
    assert region[50, 50] and not region[0, 0]
    assert stats['radius'] == 8 and stats['affected'] == [True, True]
    assert stats['changed_pixels'] == np.count_nonzero(region)
    assert np.all(result[0][region] == 97)
    assert np.all(result[1][region] == 0)
    assert np.array_equal(result[1][~region], masks[1][~region])
    for before, after in zip(originals, [rgb, general, *masks]):
        assert np.array_equal(before, after)


def test_erase_only_selected_and_connected():
    rgb, general, masks = scene()
    masks[0][:] = general
    masks[0][:, 51] = 0
    result, stats = edit_click(rgb, general, masks, 0, [.5, .5], 60, 'erase')
    assert result[0][50, 50] == 0 and result[0][50, 52] == 97
    assert np.array_equal(result[1], masks[1])
    assert stats['affected'] == [True, False]


def test_general_barrier_and_fixed_range_colour():
    rgb, general, masks = scene()
    general[:, 51] = 0
    result, _ = edit_click(rgb, general, masks, 0, [.5, .5], 60, 'add')
    assert result[0][50, 52] == 0
    general[:] = 97
    rgb[:, 51:] = (130, 100, 80)
    small, _ = edit_click(rgb, general, masks, 0, [.5, .5], 0, 'add')
    large, _ = edit_click(rgb, general, masks, 0, [.5, .5], 60, 'add')
    again, _ = edit_click(rgb, general, masks, 0, [.5, .5], 0, 'add')
    assert small[0][50, 52] == 0 and large[0][50, 52] == 97
    assert np.array_equal(small[0], again[0])


@pytest.mark.parametrize('change', [
    {'selected': -1}, {'selected': True}, {'point': [float('nan'), .5]},
    {'point': [-.1, .5]}, {'point': [0]}, {'tolerance': 61},
    {'tolerance': float('inf')}, {'tolerance': True}, {'mode': 'unknown'},
    {'masks': []}, {'masks': [np.zeros((2, 2), np.uint8)]},
])
def test_invalid_request(change):
    rgb, general, masks = scene()
    args = dict(rgb=rgb, general=general, masks=masks, selected=0, point=[.5, .5], tolerance=12, mode='add')
    args.update(change)
    with pytest.raises(ValueError): edit_click(**args)


def test_outside_and_empty_erase_have_actionable_errors():
    rgb, general, masks = scene()
    general[50, 50] = 0
    with pytest.raises(ValueError, match='ласо'): edit_click(rgb, general, masks, 0, [.5, .5], 12, 'add')
    general[50, 50] = 97
    with pytest.raises(ValueError, match='немає маски'): edit_click(rgb, general, masks, 0, [.5, .5], 12, 'erase')


def test_worker_roundtrip_and_package():
    import people_worker as worker
    def encode(a):
        stream = io.BytesIO(); Image.fromarray(a).save(stream, format='PNG')
        return base64.b64encode(stream.getvalue()).decode()
    rgb, general, masks = scene()
    result = worker.run(dict(op='click_edit', jpeg=encode(rgb), limit=encode(general),
        masks=list(map(encode, masks)), selected=0, point=[.5, .5], tolerance=12, mode='add'))
    assert result['click']['affected'] == [True, True]
    assert len(result['masks']) == 2 and result['masks'][0]['width'] == 100
    alpha = worker.decode(result['masks'][0]['mask'], 'L')
    assert alpha[50, 50] == 97
    version = json.loads((ENGINE/'manifest.json').read_text())['version']
    with zipfile.ZipFile(ENGINE.parents[1]/f'Retouch_Studio_{version}_full.zip') as archive:
        assert archive.read('local_engine/click_region.py') == (ENGINE/'click_region.py').read_bytes()
