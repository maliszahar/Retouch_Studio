"""2.0.17 synthetic SAM bridge/API/export safety, not Windows/CUDA/Photoshop inference."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import types
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
import pytest

ENGINE = Path(__file__).resolve().parents[1]/'Retouch_Studio/local_engine'
sys.path.insert(0,str(ENGINE))
import sam31_runtime as runtime
import sam31_worker as sam
import sam31_model as sam_model
import people_worker as worker
import people_workflow as bridge


def fixture_runtime(tmp_path):
    root=tmp_path/'with spaces'/'SAM31_Safe_Test_1.0.0'
    run=root/'runtime';exe=run/'venv/Scripts/python.exe';exe.parent.mkdir(parents=True)
    exe.write_bytes(b'not executable')
    (run/'venv/pyvenv.cfg').write_text('fixture')
    (run/'.sam31_safe_test_owner').write_text('sam31-safe-test-1.0.1')
    source=run/'sam3_source';source.mkdir();(source/'.pinned_commit').write_text(sam_model.COMMIT)
    checkpoint=tmp_path/'model with spaces.pt';checkpoint.write_bytes(b'fixture')
    config=tmp_path/'config.json';config.write_text(json.dumps({'test_dir':str(root),'checkpoint':str(checkpoint)}))
    return root,run,checkpoint,config


def test_resolver_only_uses_existing_owned_environment(tmp_path,monkeypatch):
    monkeypatch.delenv('RS_SAM31_TEST_DIR',raising=False);monkeypatch.delenv('RS_SAM31_CHECKPOINT',raising=False)
    root,run,checkpoint,config=fixture_runtime(tmp_path)
    before={str(p):p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    result=runtime.resolve_runtime(tmp_path,config)
    assert result=={'python':run/'venv/Scripts/python.exe','runtime':run,'checkpoint':checkpoint}
    assert before=={str(p):p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    (run/'.sam31_safe_test_owner').write_text('unknown')
    with pytest.raises(FileNotFoundError,match='CONFIGURE_SAM31'):runtime.resolve_runtime(tmp_path,config)


def test_auto_discovery_and_override_no_reinstall(tmp_path,monkeypatch):
    root,run,checkpoint,config=fixture_runtime(tmp_path)
    monkeypatch.delenv('RS_SAM31_TEST_DIR',raising=False)
    monkeypatch.setenv('RS_SAM31_CHECKPOINT',str(checkpoint))
    result=runtime.resolve_runtime(root.parent,tmp_path/'absent.json')
    assert result['runtime']==run
    monkeypatch.setenv('RS_SAM31_TEST_DIR',str(tmp_path/'missing'))
    with pytest.raises(FileNotFoundError):runtime.resolve_runtime(root.parent,config)
    assert not (tmp_path/'missing').exists()


def test_source_hash_rejects_changed_source_and_paths(tmp_path):
    source=tmp_path/'source';source.mkdir();(source/'.pinned_commit').write_text(sam_model.COMMIT)
    (source/'sam3').mkdir();file=source/'sam3/model_builder.py';file.write_bytes(b'fixture')
    manifest=source/'.source_hashes.json'
    manifest.write_text(json.dumps({'sam3/model_builder.py':sam_model.digest(file)}))
    sam_model.verify_source(source)
    file.write_bytes(b'changed')
    with pytest.raises(ValueError,match='змінено'):sam_model.verify_source(source)
    for name in ('../outside','C:/outside','/outside','..\\outside'):
        manifest.write_text(json.dumps({'sam3/model_builder.py':sam_model.digest(file),name:'x'}))
        with pytest.raises(ValueError,match='шлях'):sam_model.verify_source(source)


def test_wrong_checkpoint_refused_before_torch_import(tmp_path,monkeypatch):
    root,run,checkpoint,_=fixture_runtime(tmp_path)
    monkeypatch.setattr(sam_model,'RUNTIME',run)
    with patch.object(sys,'version_info',(3,12)),patch.object(sys,'prefix',str(run/'venv')),patch.object(sys,'base_prefix','different'):
        with pytest.raises(ValueError,match='SHA-256'):sam_model.preflight(checkpoint)
    assert checkpoint.read_bytes()==b'fixture'


def test_ram_only_pil_api_copies_output_before_close():
    image=Image.new('RGB',(12,8));raw=np.ones((1,8,12),bool);calls=[]
    class Predictor:
        def handle_request(self,request):
            calls.append(request)
            if request['type']=='start_session':
                assert request['resource_path']==[image]
                return {'session_id':'s'}
            if request['type']=='close_session':raw[:]=False;return {}
            return {'outputs':{'out_obj_ids':np.array([1]),'out_probs':np.array([.9]),'out_binary_masks':raw}}
    ids,masks,scores=sam.infer(Predictor(),image)
    assert masks.all() and not raw.any() and ids==[1]
    assert calls[1]['text']=='person' and calls[1]['frame_index']==0 and calls[1]['output_prob_thresh']==.5
    assert calls[-1]['type']=='close_session'


def test_session_closed_when_output_invalid():
    calls=[]
    class Predictor:
        def handle_request(self,r):
            calls.append(r['type'])
            return {'session_id':'s'} if r['type']=='start_session' else {'outputs':None}
    with pytest.raises(ValueError):sam.infer(Predictor(),Image.new('RGB',(12,8)))
    assert calls[-1]=='close_session'


@pytest.mark.parametrize('bad',[
    {'out_obj_ids':[0,0],'out_probs':[.5,.5],'out_binary_masks':np.zeros((2,8,12),bool)},
    {'out_obj_ids':[0],'out_probs':[float('nan')],'out_binary_masks':np.zeros((1,8,12),bool)},
    {'out_obj_ids':[0],'out_probs':[.5],'out_binary_masks':np.zeros((1,12,8),bool)},
    {'out_obj_ids':[0],'out_probs':[.5],'out_binary_masks':np.full((1,8,12),.5)},
    {'out_obj_ids':list(range(5)),'out_probs':[.5]*5,'out_binary_masks':np.zeros((5,8,12),bool)},
])
def test_invalid_output_never_exported(bad):
    with pytest.raises(ValueError):sam.unpack_outputs(bad,(12,8))


def test_full_coordinates_clip_no_silent_pixel_assignment():
    rgb=np.zeros((16,24,3),np.uint8);general=np.zeros((16,24),np.uint8);general[2:14,2:22]=160
    masks=np.zeros((2,8,12),bool);masks[0,:,:7]=True;masks[1,:,5:]=True
    before=masks.copy();result=sam.export_people(rgb,general,[0,1],masks,[.9,.8])
    decoded=[worker.decode(p['mask'],'L') for p in result['people']]
    assert len(decoded)==2 and all(p.shape==general.shape and (p<=general).all() for p in decoded)
    assert result['review']['overlap_pixels']>0 and result['review']['unassigned_pixels']==0
    assert np.array_equal(masks,before) and result['source_width']==24 and result['processed_width']==12
    assert result['device']=='CUDA' and not any(p['confirmed'] for p in result['people'])
    result=sam.export_people(rgb,general,[],np.zeros((0,8,12),bool),[])
    assert result['people']==[] and result['review']['unassigned_pixels']==int((general>0).sum())


def test_coverage_recomputed_after_edit_and_keeps_alpha(monkeypatch):
    general=np.full((8,12),128,np.uint8);first=np.zeros_like(general);first[:,:4]=128
    other=np.zeros_like(general);other[:,3:8]=128
    monkeypatch.setattr(worker,'edit',lambda rgb,mask,**kwargs:{**worker.mask_reply(first),'cancelled':False})
    payload={'op':'edit','jpeg':worker.png(np.zeros((8,12,3),np.uint8)),
             'mask':worker.png(first),'limit':worker.png(general),'other_masks':[worker.png(other)]}
    result=worker.run(payload)
    assert result['review']=={'unassigned_pixels':32,'overlap_pixels':8}
    assert np.array_equal(worker.decode(result['mask'],'L'),first)


def test_offline_guard_is_child_only_and_no_disk_photo(tmp_path):
    code=f'''import sys,socket,os
sys.path.insert(0,{str(ENGINE)!r})
from sam31_model import offline_runtime
offline_runtime()
assert os.environ['HF_HUB_OFFLINE']=='1'
try: socket.create_connection(('example.invalid',443))
except PermissionError: pass
else: raise AssertionError('network allowed')
'''
    result=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,cwd=tmp_path,timeout=10)
    assert result.returncode==0,result.stderr
    assert not list(tmp_path.iterdir())


def test_bridge_sam_route_uses_resolved_python_and_private_paths(tmp_path):
    child=tmp_path/'child.py'
    child.write_text("import os,sys,json\np=json.load(sys.stdin)\nassert p['op']=='sam31'\nassert os.environ['RS_SAM31_RUNTIME']=='runtime fixture'\nprint('unrelated model stdout')\nprint('RS_WORKFLOW_RESULT:'+json.dumps({'model':'SAM31'}))\n")
    selected={'python':Path(sys.executable),'runtime':'runtime fixture','checkpoint':'checkpoint fixture'}
    with patch.object(runtime,'resolve_runtime',return_value=selected),patch.object(bridge,'SAM31_WORKER',child),patch.object(bridge,'discover_python',side_effect=AssertionError('wrong environment')):
        assert bridge.execute({'op':'sam31','jpeg':'PRIVATE'},timeout_seconds=10)=={'model':'SAM31'}


def test_sam_child_deadline_terminates_process(tmp_path):
    child=tmp_path/'child.py';child.write_text('import time\ntime.sleep(60)\n')
    selected={'python':Path(sys.executable),'runtime':'fixture','checkpoint':'fixture'}
    with patch.object(runtime,'resolve_runtime',return_value=selected),patch.object(bridge,'SAM31_WORKER',child):
        with pytest.raises(TimeoutError):bridge.execute({'op':'sam31','jpeg':'PRIVATE'},timeout_seconds=.3)


class CheckpointGuardTests(unittest.TestCase):
    """Independent plugin copy of narrow checkpoint guard regressions from Safe Test."""

    def test_adapter_only_omits_unsupported_false(self):
        calls=[]
        class Model:
            def init_state(self,resource_path,offload_video_to_cpu=False,async_loading_frames=False):
                calls.append(resource_path);return {'ok':True}
        predictor=types.SimpleNamespace(model=Model())
        sam_model.adapt_init_state(predictor)
        self.assertEqual(predictor.model.init_state('photo.png',offload_state_to_cpu=False),{'ok':True})
        self.assertEqual(calls,['photo.png'])
        with self.assertRaises(ValueError):predictor.model.init_state('photo.png',offload_state_to_cpu=True)

    def test_final_checkpoint_mismatch_refused_and_patch_restored(self):
        class Module:
            def load_state_dict(self, *args, **kwargs):
                return types.SimpleNamespace(missing_keys=['missing'],unexpected_keys=[])
        final_type=type('Sam3MultiplexTrackingWithInteractivity',(Module,),{})
        fake=types.ModuleType('torch');fake.nn=types.SimpleNamespace(Module=Module)
        original=Module.load_state_dict
        with patch.dict(sys.modules,{'torch':fake}):
            with self.assertRaisesRegex(RuntimeError,'mismatch'):
                with sam_model.final_checkpoint_guard():final_type().load_state_dict({})
            self.assertIs(Module.load_state_dict,original)
            with self.assertRaisesRegex(RuntimeError,'not observed'):
                with sam_model.final_checkpoint_guard():Module().load_state_dict({})
            self.assertIs(Module.load_state_dict,original)

    def rope_fixture(self):
        # Minimal tensor mock backed by NumPy. This is NOT a Torch/GPU test.
        class Tensor:
            def __init__(self, values):self.values=np.asarray(values);self.device='cuda:0'
            @property
            def shape(self):return self.values.shape
            @property
            def dtype(self):return self.values.dtype
            @property
            def real(self):return Tensor(self.values.real)
            @property
            def imag(self):return Tensor(self.values.imag)
            def clone(self):return Tensor(self.values.copy())
            def copy_(self,source):self.values[:]=source.values;return self
        name='detector.backbone.vision_backbone.trunk.blocks.0.attn'
        Attention=type('Attention',(),{'__module__':'sam3.model.vitdet'})
        attention=Attention();attention.use_rope=True;attention.use_rope_real=True;attention.use_ve_rope=False
        attention._parameters={}
        base=Tensor(np.array([[1+2j,3+4j]],dtype=np.complex64))
        attention._buffers={'freqs_cis':base,'freqs_cis_real':Tensor(np.zeros((1,2),dtype=np.float32)),
                            'freqs_cis_imag':Tensor(np.zeros((1,2),dtype=np.float32))}
        model=types.SimpleNamespace(get_submodule=lambda path:attention)
        state={name+'.freqs_cis':base}
        missing=[name+'.freqs_cis_real',name+'.freqs_cis_imag']
        fake=types.ModuleType('torch');fake.is_complex=lambda t:np.iscomplexobj(t.values)
        fake.isfinite=lambda t:np.isfinite(t.values);fake.no_grad=contextlib.nullcontext
        return name,model,attention,state,missing,fake

    def test_rope_caches_reconstructed_from_loaded_complex_not_defaults(self):
        name,model,module,state,missing,fake=self.rope_fixture()
        with patch.dict(sys.modules,{'torch':fake}):
            self.assertEqual(sam_model.restore_derived_rope_buffers(model,state,missing),missing)
        np.testing.assert_array_equal(module._buffers['freqs_cis_real'].values,[[1,3]])
        np.testing.assert_array_equal(module._buffers['freqs_cis_imag'].values,[[2,4]])
        np.testing.assert_array_equal(state[name+'.freqs_cis'].values,[[1+2j,3+4j]])

    def test_rope_weight_or_wrong_path_never_allowlisted(self):
        name,model,module,state,missing,fake=self.rope_fixture()
        invalid=[name+'.qkv.weight','other.freqs_cis_real',name+'.freqs_cis',
                 name.replace('detector.','tracker.')+'.freqs_cis_real']
        with patch.dict(sys.modules,{'torch':fake}):
            self.assertEqual(sam_model.restore_derived_rope_buffers(model,state,invalid),[])

    def test_rope_requires_checkpoint_complex_source_and_matching_buffers(self):
        for problem in ('absent_source','missing_source','noncomplex','nan','shape','dtype','device','parameter','wrong_module','disabled'):
            with self.subTest(problem=problem):
                name,model,module,state,missing,fake=self.rope_fixture()
                if problem=='absent_source':state.clear()
                elif problem=='missing_source':missing.append(name+'.freqs_cis')
                elif problem=='noncomplex':module._buffers['freqs_cis'].values=np.zeros((1,2),np.float32)
                elif problem=='nan':module._buffers['freqs_cis'].values[:]=complex(float('nan'),0)
                elif problem=='shape':
                    for key in ('freqs_cis_real','freqs_cis_imag'):module._buffers[key].values=np.zeros((2,2),np.float32)
                elif problem=='dtype':
                    for key in ('freqs_cis_real','freqs_cis_imag'):module._buffers[key].values=np.zeros((1,2),np.float64)
                elif problem=='device':
                    for key in ('freqs_cis_real','freqs_cis_imag'):module._buffers[key].device='cpu'
                elif problem=='parameter':module._parameters={'freqs_cis_real':None,'freqs_cis_imag':None}
                elif problem=='wrong_module':module.__class__=type('Attention',(),{'__module__':'other'})
                elif problem=='disabled':module.use_rope_real=False
                with patch.dict(sys.modules,{'torch':fake}):
                    self.assertEqual(sam_model.restore_derived_rope_buffers(model,state,missing),[])

    def test_final_guard_accepts_only_restored_rope_and_audits_all_keys(self):
        name,model,module,state,missing,fake=self.rope_fixture()
        class Module:
            def load_state_dict(self,*args,**kwargs):
                return types.SimpleNamespace(missing_keys=list(missing),unexpected_keys=[])
        Final=type('Sam3MultiplexTrackingWithInteractivity',(Module,),{'get_submodule':lambda self,path:module})
        fake.nn=types.SimpleNamespace(Module=Module)
        original=Module.load_state_dict
        with patch.dict(sys.modules,{'torch':fake}),contextlib.redirect_stdout(__import__('io').StringIO()):
            with sam_model.final_checkpoint_guard() as audit:Final().load_state_dict(state)
            self.assertEqual(audit['restored_derived_rope_buffers'],missing)
            self.assertEqual(audit['unresolved_missing_keys'],[])
            self.assertIs(Module.load_state_dict,original)
            missing.append(name+'.qkv.weight')
            with self.assertRaisesRegex(RuntimeError,'qkv.weight'):
                with sam_model.final_checkpoint_guard():Final().load_state_dict(state)
            self.assertIs(Module.load_state_dict,original)

    def test_final_guard_still_refuses_unexpected_keys(self):
        class Module:
            def load_state_dict(self,*args,**kwargs):return types.SimpleNamespace(missing_keys=[],unexpected_keys=['wrong.weight'])
        Final=type('Sam3MultiplexTrackingWithInteractivity',(Module,),{})
        fake=types.ModuleType('torch');fake.nn=types.SimpleNamespace(Module=Module)
        with patch.dict(sys.modules,{'torch':fake}):
            with self.assertRaisesRegex(RuntimeError,'wrong.weight'):
                with sam_model.final_checkpoint_guard():Final().load_state_dict({})


def test_builder_uses_proven_local_flags(tmp_path,monkeypatch):
    captured={}
    vocab=tmp_path/'sam3_source/sam3/assets/bpe_simple_vocab_16e6.txt.gz'
    vocab.parent.mkdir(parents=True);vocab.write_bytes(b'fixture')
    def builder(**kwargs):
        captured.update(kwargs)
        return types.SimpleNamespace(model=types.SimpleNamespace(init_state=lambda resource_path:None))
    module=types.ModuleType('sam3.model_builder');module.build_sam3_multiplex_video_predictor=builder
    monkeypatch.setattr(sam_model,'RUNTIME',tmp_path)
    monkeypatch.setattr(sam_model,'final_checkpoint_guard',lambda:contextlib.nullcontext({'final_model_checked':True}))
    with patch.dict(sys.modules,{'sam3':types.ModuleType('sam3'),'sam3.model_builder':module}):
        sam_model.build_predictor(tmp_path/'local.pt')
    assert captured['checkpoint_path']==str(tmp_path/'local.pt')
    assert captured['bpe_path']==str(vocab)
    assert captured['max_num_objects']==4 and captured['multiplex_count']==16
    assert captured['use_rope_real'] and not captured['use_fa3']
    assert not captured['compile'] and not captured['warm_up'] and not captured['async_loading_frames']


def test_whole_mock_worker_restores_dimensions_and_no_photo_files(tmp_path,monkeypatch):
    rgb=np.zeros((30,2200,3),np.uint8);general=np.full((30,2200),128,np.uint8)
    calls=[]
    class Predictor:
        def handle_request(self,r):
            calls.append(r['type'])
            if r['type']=='start_session':
                image=r['resource_path'][0]
                assert image.size==(2048,28)
                return {'session_id':'s'}
            if r['type']=='close_session':return {}
            return {'outputs':{'out_obj_ids':[0],'out_probs':[.8],'out_binary_masks':np.ones((1,28,2048),bool)}}
    fake=types.SimpleNamespace(inference_mode=contextlib.nullcontext,autocast=lambda *a,**k:contextlib.nullcontext(),
      bfloat16='bf16',cuda=types.SimpleNamespace(reset_peak_memory_stats=lambda:None,synchronize=lambda:None,max_memory_allocated=lambda:42))
    monkeypatch.setenv('RS_SAM31_CHECKPOINT','fixture.pt')
    monkeypatch.setattr(sam,'preflight',lambda checkpoint:None)
    monkeypatch.setattr(sam,'build_predictor',lambda checkpoint:Predictor())
    monkeypatch.chdir(tmp_path)
    with patch.dict(sys.modules,{'torch':fake}):
        result=sam.run({'op':'sam31','jpeg':worker.png(rgb),'mask':worker.png(general)})
    assert result['source_width']==2200 and result['processed_width']==2048
    assert np.array_equal(worker.decode(result['people'][0]['mask'],'L'),general)
    assert not list(tmp_path.iterdir())
    assert calls==['start_session','add_prompt','close_session']


def test_sam_cancel_event_terminates_child(tmp_path):
    import threading
    child=tmp_path/'child.py';child.write_text('import time\ntime.sleep(60)\n')
    selected={'python':Path(sys.executable),'runtime':'fixture','checkpoint':'fixture'}
    cancel=threading.Event();timer=threading.Timer(.2,cancel.set)
    with patch.object(runtime,'resolve_runtime',return_value=selected),patch.object(bridge,'SAM31_WORKER',child):
        timer.start()
        try:
            with pytest.raises(RuntimeError,match='скасовано'):bridge.execute({'op':'sam31','jpeg':'PRIVATE'},cancel_event=cancel,timeout_seconds=10)
        finally:timer.join()


def test_current_package_contains_sam_adapter_without_private_runtime():
    import zipfile
    version=json.loads((ENGINE/'manifest.json').read_text())['version']
    root=ENGINE.parents[1]
    with zipfile.ZipFile(root/f'Retouch_Studio_{version}_full.zip') as archive:
        names=set(archive.namelist())
        expected={'local_engine/'+name for name in ('sam31_contact.py','mask_composition.py','sam31_worker.py','sam31_model.py','sam31_gpu_probe.py','sam31_runtime.py','CONFIGURE_SAM31.bat','configure_sam31.ps1')}
        assert expected<=names
        assert not any(name.endswith(('.pt','.onnx')) or '/runtime/' in name or name.endswith('sam31_config.json') or '.sam31_cache/' in name for name in names)
