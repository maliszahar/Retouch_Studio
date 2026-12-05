"""Skin Compare 1.0.0 contracts; synthetic data, no GPU, models or photo uploads."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import core
import download_models as download
from runner import run_one


class Contracts(unittest.TestCase):
    def test_exact_three_candidates_and_no_skin_class_guess(self):
        self.assertEqual(list(core.MODELS), ['pyrafuse_base', 'sapiens2_04b', 'sapiens2_1b'])
        self.assertIn('base/ema.pt', core.MODELS['pyrafuse_base']['required'])
        self.assertIn(22, core.SAPIENS_SKIN)
        self.assertFalse(set(core.SAPIENS_SKIN) & {0, 1, 2, 4, 9, 10, 13, 18, 19, 23, 24, 25, 26, 27, 28})

    def test_paths_cannot_escape_or_follow_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ['../x', '/x', 'D:/x', 'x\\y', '']:
                with self.subTest(name=name), self.assertRaises(ValueError): core.safe_path(root, name)
            self.assertEqual(core.safe_path(root, 'base/config.json'), root / 'base/config.json')
            try: (root / 'link').symlink_to(root, target_is_directory=True)
            except OSError: return
            with self.assertRaises(ValueError): core.safe_path(root, 'link/file')

    def test_ownership_never_adopts_existing_unknown_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            with self.assertRaises(ValueError): core.owned_directory(p)
            known = core.owned_directory(p / 'new')
            self.assertEqual(core.owned_directory(known), known)

    def test_json_creation_is_exclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'report.json'
            core.write_new_json(p, {'ok': True})
            before = p.read_bytes()
            with self.assertRaises(FileExistsError): core.write_new_json(p, {})
            self.assertEqual(p.read_bytes(), before)

    def test_verified_manifest_checks_all_files_and_revision(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); folder = root / 'pyrafuse_base'; folder.mkdir()
            files = {}
            for name in core.MODELS['pyrafuse_base']['required']:
                file = folder / name; file.parent.mkdir(parents=True, exist_ok=True); file.write_bytes(b'data')
                files[name] = {'size': 4, 'sha256': core.sha256(file)}
            manifest = {'version': core.VERSION, 'repo': core.MODELS['pyrafuse_base']['repo'], 'revision': 'a'*40, 'files': files}
            core.write_new_json(folder / 'verified.json', manifest)
            self.assertEqual(core.verify_bundle(root, 'pyrafuse_base')[0], folder)
            (folder / 'base/decoder.pt').write_bytes(b'bad!')
            with self.assertRaises(ValueError): core.verify_bundle(root, 'pyrafuse_base')

    def test_metadata_selects_only_base_and_one_sapiens_weight_file(self):
        for key, spec in core.MODELS.items():
            names = spec['required'] + ['small/config.json', 'sapiens2_1b_seg.safetensors', 'README.md']
            files = [NS(rfilename=name, lfs=None, size=3, blob_id='a'*40) for name in names]
            calls = []
            class API:
                def __init__(self, **kw): calls.append(kw)
                def model_info(self, *a, **kw): calls.append(kw); return NS(sha='b'*40, siblings=files)
            with patch.dict(sys.modules, {'huggingface_hub': NS(HfApi=API)}): plan = download.remote_plan(key)
            self.assertNotIn('small/config.json', plan['files'])
            self.assertNotIn('sapiens2_1b_seg.safetensors', plan['files'])
            self.assertTrue(all(c['token'] is False for c in calls))
            self.assertEqual(plan['revision'], 'b'*40)

    def test_missing_published_checkpoint_fails_before_weights(self):
        class API:
            def __init__(self, **kw): pass
            def model_info(self, *a, **kw): return NS(sha='b'*40, siblings=[])
        with patch.dict(sys.modules, {'huggingface_hub': NS(HfApi=API)}), self.assertRaises(ValueError):
            download.remote_plan('pyrafuse_base')

    def expected(self, data, git=False):
        digest = hashlib.sha1(('blob '+str(len(data))+'\0').encode()+data).hexdigest() if git else hashlib.sha256(data).hexdigest()
        return {'size': len(data), 'upstream_algorithm': 'git_sha1' if git else 'sha256', 'upstream_digest': digest}

    def test_download_verifies_then_skips_without_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            folder = Path(tmp); data = b'actual model bytes'; expected = self.expected(data)
            plan = {'repo': 'test/public', 'revision': 'a'*40}
            opener = lambda *a, **kw: io.BytesIO(data)
            receipt = download.download_file(folder, plan, 'base/file', expected, opener)
            self.assertEqual(receipt['sha256'], hashlib.sha256(data).hexdigest())
            download.download_file(folder, plan, 'base/file', expected, lambda *a, **kw: self.fail('valid file downloaded again'))
            self.assertEqual((folder / 'base/file').read_bytes(), data)
            (folder / 'base/file').write_bytes(b'conflict')
            with self.assertRaises(ValueError): download.download_file(folder, plan, 'base/file', expected, opener)
            self.assertEqual((folder / 'base/file').read_bytes(), b'conflict')

    def test_bad_download_never_becomes_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            with self.assertRaises(ValueError):
                download.download_file(folder, {'repo': 'test/public', 'revision': 'a'*40}, 'model.bin', self.expected(b'abc'), lambda *a, **kw: io.BytesIO(b'bad'))
            self.assertFalse((folder / 'model.bin').exists())
            self.assertEqual(len(list(folder.glob('*.part'))), 1)

    def test_git_blob_hash_not_plain_file_sha1(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'config'; path.write_bytes(b'abc')
            self.assertEqual(download.verify_remote(path, self.expected(b'abc', git=True))['size'], 3)
            expected = self.expected(b'abc', git=True); expected['upstream_digest'] = hashlib.sha1(b'abc').hexdigest()
            with self.assertRaises(ValueError): download.verify_remote(path, expected)

    def test_race_never_overwrites_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def opener(*a, **kw):
                (root / 'model').write_bytes(b'other file'); return io.BytesIO(b'abc')
            with self.assertRaises(FileExistsError):
                download.download_file(root, {'repo':'test/public','revision':'a'*40}, 'model', self.expected(b'abc'), opener)
            self.assertEqual((root / 'model').read_bytes(), b'other file')

    def test_label_mapping_validated_not_merely_29_channels(self):
        labels = {i: 'LABEL_'+str(i) for i in range(29)}
        self.assertEqual(core.check_sapiens_labels(NS(num_labels=29, id2label=labels)), sorted(core.SAPIENS_SKIN))
        labels[3] = 'Upper_Clothing'
        with self.assertRaises(ValueError): core.check_sapiens_labels(NS(num_labels=29, id2label=labels))
        with self.assertRaises(ValueError): core.check_sapiens_labels(NS(num_labels=28, id2label=labels))

    def test_network_is_denied_in_a_separate_process(self):
        import subprocess
        code = "from core import offline; offline(); import socket; socket.create_connection(('example.invalid',443))"
        result = subprocess.run([sys.executable, '-c', code], cwd=core.HERE, capture_output=True, timeout=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'Network is disabled', result.stderr)

    def test_worker_protocol_and_nonzero_exit_cannot_fake_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            command = [sys.executable, '-c', "import sys,json; json.load(sys.stdin); print('RS_SKIN_RESULT:'+json.dumps({'ok':True,'mask':'pyrafuse_base.png'}))"]
            result = run_one('pyrafuse_base', 'synthetic', '', tmp, threading.Event(), timeout=5, command=command)
            self.assertTrue(result['ok'])
            result = run_one('pyrafuse_base', 'synthetic', '', tmp, threading.Event(), timeout=5, command=command[:-1]+[command[-1]+'; sys.exit(1)'])
            self.assertFalse(result['ok'])

    def test_silent_worker_deadline_and_cancel(self):
        command = [sys.executable, '-c', 'import time; time.sleep(20)']
        with tempfile.TemporaryDirectory() as tmp:
            began = time.monotonic()
            with self.assertRaises(TimeoutError): run_one('pyrafuse_base', '', '', tmp, threading.Event(), timeout=.1, command=command)
            self.assertLess(time.monotonic()-began, 4)
            event = threading.Event(); event.set()
            with self.assertRaises(InterruptedError): run_one('pyrafuse_base', '', '', tmp, event, timeout=5, command=command)

    def test_alpha_crop_and_native_projection_no_source_mutation(self):
        import numpy as np
        from PIL import Image
        from worker import project_mask
        alpha = Image.new('L', (20, 30), 0); alpha.paste(80, (5, 8, 15, 22)); before = alpha.tobytes()
        box = core.crop_bounds(alpha)
        mask = project_mask(np.ones((10, 10), np.float32), alpha, box)
        self.assertEqual(mask.tobytes(), alpha.tobytes())
        self.assertEqual(alpha.tobytes(), before)
        self.assertFalse(np.asarray(project_mask(np.full((10, 10), .5, np.float32), alpha, box)).any())
        with self.assertRaises(ValueError): project_mask(np.full((10, 10), np.nan, np.float32), alpha, box)
        with self.assertRaises(ValueError): core.crop_bounds(Image.new('L', (10, 10)))

    def test_color_overlay_cannot_be_mistaken_for_person_alpha(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'mask.png'
            Image.new('RGB', (10, 10), (0, 128, 255)).save(path)
            with self.assertRaises(ValueError): core.read_person_alpha(path, (10, 10))
            Image.new('L', (10, 10), 128).save(path)
            self.assertEqual(core.read_person_alpha(path, (10, 10)).getextrema(), (128, 128))
            with self.assertRaises(ValueError): core.read_person_alpha(path, (11, 10))

    def test_rgb_imagenet448_not_double_normalized(self):
        import numpy as np
        from PIL import Image
        from worker import prepare_pyrafuse
        image = Image.new('RGB', (20, 30), (255, 128, 0)); before = image.tobytes()
        data = prepare_pyrafuse(image)
        self.assertEqual(data.shape, (1, 3, 448, 448)); self.assertEqual(data.dtype, np.float32)
        np.testing.assert_allclose(data[0, :, 0, 0], (np.array([255,128,0])/255-[.485,.456,.406])/[.229,.224,.225], atol=1e-6)
        self.assertEqual(image.tobytes(), before)

    def test_source_safety_and_pinned_api_contracts(self):
        worker = (core.HERE / 'worker.py').read_text(encoding='utf-8')
        self.assertLess(worker.index('    offline()'), worker.index('    import torch'))
        self.assertIn('local_files_only=True', worker); self.assertIn('trust_remote_code=False', worker)
        self.assertIn('use_ema=True', worker); self.assertIn('output_loading_info=True', worker)
        self.assertIn(".open('xb')", worker); self.assertNotIn('rgb.save', worker)
        install = (core.HERE / 'install.ps1').read_text(encoding='utf-8')
        self.assertNotIn('Remove-Item', install); self.assertNotIn('--system-site-packages', install)
        self.assertIn("torch==2.10.0+cu128", install); self.assertIn("torchvision==0.25.0+cu128", install)
        self.assertIn('include-system-site-packages = false', install)
        self.assertNotIn('Start-Process -Verb RunAs', install)

    def test_bat_crlf_exit_status_and_explicit_isolation(self):
        for path in core.HERE.glob('*.bat'):
            data = path.read_bytes()
            self.assertNotIn(b'\n', data.replace(b'\r\n', b''))
            self.assertIn(b'DisableDelayedExpansion', data)
            self.assertIn(b'PYTHONPATH=', data)
            self.assertIn(b'exit /b %RC%', data)


if __name__ == '__main__': unittest.main(verbosity=2)
