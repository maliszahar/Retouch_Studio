"""Regression: Windows drive paths must be loaded locally, never as URLs."""
import importlib.util, sys, types
from pathlib import Path, PureWindowsPath
from unittest.mock import patch
try:
    import tkinter
except ImportError:
    tk = types.ModuleType('tkinter'); tk.filedialog=types.SimpleNamespace(); tk.messagebox=types.SimpleNamespace(); sys.modules['tkinter']=tk
root = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'Retouch_Studio/ТЕСТ_SAM_POSE_1.8.6'))
file=root/'Retouch_Studio/ВИПРАВЛЕННЯ_SAM_1.8.7/test_sam_187.py'
spec=importlib.util.spec_from_file_location('samfix',file);a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a)
source=Path('/tmp/sam_pose_sandbox')
if source.exists():
    import setup_model
    a.SOURCE_DIR=source
    a.MODEL_PATH=Path('/tmp/sam2-random.pt')
    if a.MODEL_PATH.exists():
        a.WEIGHT_SIZE=a.MODEL_PATH.stat().st_size;a.WEIGHT_SHA=a.sha256(a.MODEL_PATH)
        # Actual SAM architecture and strict checkpoint loading, with RANDOM weights.
        assert a.preflight()==0
        import bboxmaskpose.sam2.build_sam as builder
        fake_model=types.SimpleNamespace(load_state_dict=lambda state,strict: check_state(state,strict))
        received=[]
        def check_state(state,strict):received.append((state,strict))
        winpath=PureWindowsPath(r'D:\model AI fotoshop\SAM-pose2seg_hiera_b+.pt')
        with patch.object(a,'MODEL_PATH',winpath), \
             patch.object(builder,'build_sam2',return_value=fake_model) as build, \
             patch.object(a.torch,'load',return_value={'model':{'demo':123}}) as load, \
             patch.object(a.torch.hub,'load_state_dict_from_url',side_effect=AssertionError('no URL downloads')):
            assert a.load_local_model() is fake_model
            assert build.call_args.kwargs['ckpt_path'] is None
            assert load.call_args.args[0] == str(winpath)
            assert load.call_args.kwargs == {'map_location':'cpu','weights_only':True}
            assert received==[({'demo':123},True)]
        with patch.object(builder,'build_sam2',return_value=fake_model), \
             patch.object(a.torch,'load',return_value={}):
            try:a.load_local_model()
            except ValueError as e: assert 'checkpoint' in str(e).lower()
            else: raise AssertionError('malformed checkpoint accepted')
        print('OK: random checkpoint strict load, simulated Windows path is local, no URL')
    else:print('SKIP real architecture: random checkpoint unavailable')
else:print('SKIP integration: upstream source unavailable')
