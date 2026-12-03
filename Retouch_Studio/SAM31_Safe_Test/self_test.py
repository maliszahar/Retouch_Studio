"""SAM31 Safe Test 1.0.1: synthetic safety/API tests. NEVER real model accuracy."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
import zipfile

import numpy as np
from PIL import Image

import backend
import safe_core as core
import source_install


class SafeTest(unittest.TestCase):
    def test_wrong_checkpoint_hash_refuses_load(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'sam3.1_multiplex.pt';path.write_bytes(b'not a real model')
            before=path.read_bytes()
            with self.assertRaisesRegex(ValueError,'SHA-256'):core.verify_checkpoint(path)
            self.assertEqual(path.read_bytes(),before)

    def test_expected_hash_read_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'model.pt';path.write_bytes(b'synthetic')
            digest=hashlib.sha256(path.read_bytes()).hexdigest()
            with patch.object(core,'EXPECTED_SHA256',digest):
                self.assertEqual(core.verify_checkpoint(path)['sha256'],digest)

    def test_prompt_validation(self):
        valid={'1':[[.1,.2,1],[.4,.3,0]],'2':[[.7,.7,1]],'roi':[.2,.2,.8,.8]}
        self.assertEqual(core.validate_prompts(valid),valid)
        for invalid in ({'1':[[.1,.1,0]],'2':[[.5,.5,1]]},
                        {'1':[[float('nan'),.1,1]],'2':[[.5,.5,1]]},
                        {'1':[[.1,.1,True]],'2':[[.5,.5,1]]},
                        {**valid,'roi':[.8,.1,.2,.6]}):
            with self.assertRaises(ValueError):core.validate_prompts(invalid)

    def test_unique_output_folders(self):
        with tempfile.TemporaryDirectory() as directory:
            first,second=core.new_run(directory),core.new_run(directory)
            self.assertNotEqual(first,second)

    def test_orientation_resize_never_changes_source(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'input.jpg'
            exif=Image.Exif();exif[274]=6
            Image.new('RGB',(30,20),'red').save(path,exif=exif)
            before=core.sha256(path)
            copy=core.load_photo(path,1600)
            self.assertEqual(copy.size,(20,30));self.assertEqual(core.sha256(path),before)
            self.assertFalse(copy.getexif())

    def test_exports_keep_overlap_rgb_alpha_and_hands_roi(self):
        with tempfile.TemporaryDirectory() as directory:
            source=np.arange(12*10*3,dtype=np.uint8).reshape(10,12,3)
            image=Image.fromarray(source)
            masks=np.zeros((2,10,12),dtype=bool);masks[0,1:8,1:7]=True;masks[1,2:9,5:10]=True
            before=masks.copy()
            out=Path(directory)/'exports'
            result=core.export_masks(out,image,[1,2],masks,[.8,.7],[.25,.2,.75,.8])
            self.assertGreater(result['overlap_pixels'],0)
            self.assertTrue(np.array_equal(masks,before),'Wrapper must not force disjoint masks')
            with Image.open(out/'object_1_cutout.png') as cut:
                pixels=np.array(cut)
                self.assertTrue(np.array_equal(pixels[:,:,:3],source))
                self.assertTrue(np.array_equal(pixels[:,:,3],masks[0]*255))
            with Image.open(out/'hands_input.png') as crop:self.assertEqual(crop.size,(6,6))
            self.assertIn('НЕ доводить',result['warning'])
            with self.assertRaises(FileExistsError):core.export_masks(out,image,[1,2],masks,[.8,.7])

    def test_zero_detections_are_not_fabricated(self):
        with tempfile.TemporaryDirectory() as directory:
            out=Path(directory)/'empty'
            summary=core.export_masks(out,Image.new('RGB',(10,8)),[],np.zeros((0,8,10),bool),[])
            self.assertEqual(summary['count'],0);self.assertEqual(summary['general_pixels'],0)
            self.assertFalse(list(out.glob('object_*_mask.png')))

    def test_model_output_validation_and_copy(self):
        masks=np.ones((1,1,8,10),bool)
        result={'out_obj_ids':np.array([5]),'out_probs':np.array([.9]),'out_binary_masks':masks}
        ids,copied,scores=core.unpack_outputs(result,(10,8));masks[:]=False
        self.assertTrue(copied.all());self.assertEqual(ids,[5])
        for invalid in ({**result,'out_binary_masks':np.zeros((1,2,3))},
                        {**result,'out_probs':np.array([float('nan')])}):
            with self.assertRaises(ValueError):core.unpack_outputs(invalid,(10,8))

    def test_adapter_only_omits_unsupported_false(self):
        calls=[]
        class Model:
            def init_state(self,resource_path,offload_video_to_cpu=False,async_loading_frames=False):
                calls.append(resource_path);return {'ok':True}
        predictor=types.SimpleNamespace(model=Model())
        backend.adapt_init_state(predictor)
        self.assertEqual(predictor.model.init_state('photo.png',offload_state_to_cpu=False),{'ok':True})
        self.assertEqual(calls,['photo.png'])
        with self.assertRaises(ValueError):predictor.model.init_state('photo.png',offload_state_to_cpu=True)

    def test_api_uses_one_image_and_normalized_points_separate_from_text(self):
        requests=[]
        class Predictor:
            def handle_request(self,request):
                requests.append(request)
                if request['type']=='start_session':return {'session_id':'s'}
                if request['type']=='close_session':return {}
                return {'outputs':{'out_obj_ids':np.array([1,2]),'out_probs':np.array([.8,.8]),
                                   'out_binary_masks':np.zeros((2,8,10),bool)}}
        with tempfile.TemporaryDirectory() as directory:
            photo=Path(directory)/'input_copy.png';Image.new('RGB',(10,8)).save(photo)
            backend.infer(Predictor(),photo,'auto',None,.5,lambda phase:None)
            self.assertEqual(requests[1]['text'],'person');self.assertEqual(requests[-1]['type'],'close_session')
            requests.clear()
            prompts=core.validate_prompts({'1':[[.1,.2,1],[.3,.4,0]],'2':[[.7,.8,1]]})
            backend.infer(Predictor(),photo,'refine',prompts,.5,lambda phase:None)
            additions=[r for r in requests if r['type']=='add_prompt']
            self.assertEqual([r['obj_id'] for r in additions],[1,2])
            self.assertEqual(additions[0]['points'],[[.1,.2],[.3,.4]])
            self.assertEqual(additions[0]['point_labels'],[1,0])
            self.assertTrue(all(r['rel_coordinates'] and 'text' not in r for r in additions))

    def test_session_closed_even_when_model_output_invalid(self):
        calls=[]
        class Predictor:
            def handle_request(self,request):
                calls.append(request['type'])
                if request['type']=='start_session':return {'session_id':'s'}
                return {'outputs':None}
        with tempfile.TemporaryDirectory() as directory:
            photo=Path(directory)/'photo.png';Image.new('RGB',(8,8)).save(photo)
            with self.assertRaises(ValueError):backend.infer(Predictor(),photo,'auto',None,.5,lambda p:None)
            self.assertEqual(calls[-1],'close_session')

    def test_builder_flags_do_not_download_compile_or_enable_fa3(self):
        captured={}
        class Model:
            def init_state(self,resource_path):return {}
        def builder(**kwargs):captured.update(kwargs);return types.SimpleNamespace(model=Model())
        module=types.ModuleType('sam3.model_builder');module.build_sam3_multiplex_video_predictor=builder
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);vocab=root/'runtime/sam3_source/sam3/assets/bpe_simple_vocab_16e6.txt.gz'
            vocab.parent.mkdir(parents=True);vocab.write_bytes(b'fixture')
            with patch.object(backend,'final_checkpoint_guard',lambda:contextlib.nullcontext({})),patch.object(backend,'ROOT',root),patch.dict(sys.modules,{'sam3':types.ModuleType('sam3'),'sam3.model_builder':module}):
                backend.build_predictor(root/'local.pt')
        self.assertFalse(captured['compile']);self.assertFalse(captured['warm_up']);self.assertFalse(captured['use_fa3'])
        self.assertEqual(captured['multiplex_count'],16);self.assertTrue(captured['checkpoint_path'].endswith('local.pt'))

    def test_final_checkpoint_mismatch_refused_and_patch_restored(self):
        class Module:
            def load_state_dict(self, *args, **kwargs):
                return types.SimpleNamespace(missing_keys=['missing'],unexpected_keys=[])
        final_type=type('Sam3MultiplexTrackingWithInteractivity',(Module,),{})
        fake=types.ModuleType('torch');fake.nn=types.SimpleNamespace(Module=Module)
        original=Module.load_state_dict
        with patch.dict(sys.modules,{'torch':fake}):
            with self.assertRaisesRegex(RuntimeError,'mismatch'):
                with backend.final_checkpoint_guard():final_type().load_state_dict({})
            self.assertIs(Module.load_state_dict,original)
            with self.assertRaisesRegex(RuntimeError,'not observed'):
                with backend.final_checkpoint_guard():Module().load_state_dict({})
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
            self.assertEqual(backend.restore_derived_rope_buffers(model,state,missing),missing)
        np.testing.assert_array_equal(module._buffers['freqs_cis_real'].values,[[1,3]])
        np.testing.assert_array_equal(module._buffers['freqs_cis_imag'].values,[[2,4]])
        np.testing.assert_array_equal(state[name+'.freqs_cis'].values,[[1+2j,3+4j]])

    def test_rope_weight_or_wrong_path_never_allowlisted(self):
        name,model,module,state,missing,fake=self.rope_fixture()
        invalid=[name+'.qkv.weight','other.freqs_cis_real',name+'.freqs_cis',
                 name.replace('detector.','tracker.')+'.freqs_cis_real']
        with patch.dict(sys.modules,{'torch':fake}):
            self.assertEqual(backend.restore_derived_rope_buffers(model,state,invalid),[])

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
                    self.assertEqual(backend.restore_derived_rope_buffers(model,state,missing),[])

    def test_final_guard_accepts_only_restored_rope_and_audits_all_keys(self):
        name,model,module,state,missing,fake=self.rope_fixture()
        class Module:
            def load_state_dict(self,*args,**kwargs):
                return types.SimpleNamespace(missing_keys=list(missing),unexpected_keys=[])
        Final=type('Sam3MultiplexTrackingWithInteractivity',(Module,),{'get_submodule':lambda self,path:module})
        fake.nn=types.SimpleNamespace(Module=Module)
        original=Module.load_state_dict
        with patch.dict(sys.modules,{'torch':fake}),contextlib.redirect_stdout(__import__('io').StringIO()):
            with backend.final_checkpoint_guard() as audit:Final().load_state_dict(state)
            self.assertEqual(audit['restored_derived_rope_buffers'],missing)
            self.assertEqual(audit['unresolved_missing_keys'],[])
            self.assertIs(Module.load_state_dict,original)
            missing.append(name+'.qkv.weight')
            with self.assertRaisesRegex(RuntimeError,'qkv.weight'):
                with backend.final_checkpoint_guard():Final().load_state_dict(state)
            self.assertIs(Module.load_state_dict,original)

    def test_builder_persists_full_audit_on_rejected_checkpoint(self):
        @contextlib.contextmanager
        def guard():
            yield {'final_model_checked':True,'missing_keys':['real.weight'],'unexpected_keys':[]}
        def builder(**kwargs):raise RuntimeError('checkpoint mismatch')
        module=types.ModuleType('sam3.model_builder');module.build_sam3_multiplex_video_predictor=builder
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);vocab=root/'runtime/sam3_source/sam3/assets/bpe_simple_vocab_16e6.txt.gz'
            vocab.parent.mkdir(parents=True);vocab.write_bytes(b'fixture')
            audit=root/'checkpoint_key_audit.json'
            with patch.object(backend,'ROOT',root),patch.object(backend,'final_checkpoint_guard',guard),patch.dict(sys.modules,{'sam3':types.ModuleType('sam3'),'sam3.model_builder':module}):
                with self.assertRaisesRegex(RuntimeError,'checkpoint mismatch'):
                    backend.build_predictor(root/'local.pt',audit)
            self.assertEqual(json.loads(audit.read_text())['missing_keys'],['real.weight'])

    def test_final_guard_still_refuses_unexpected_keys(self):
        class Module:
            def load_state_dict(self,*args,**kwargs):return types.SimpleNamespace(missing_keys=[],unexpected_keys=['wrong.weight'])
        Final=type('Sam3MultiplexTrackingWithInteractivity',(Module,),{})
        fake=types.ModuleType('torch');fake.nn=types.SimpleNamespace(Module=Module)
        with patch.dict(sys.modules,{'torch':fake}):
            with self.assertRaisesRegex(RuntimeError,'wrong.weight'):
                with backend.final_checkpoint_guard():Final().load_state_dict({})

    def test_inference_socket_guard_in_child(self):
        script="import backend,socket,os;os.environ['HF_TOKEN']='dummy';backend.offline_runtime();assert 'HF_TOKEN' not in os.environ\ntry:socket.create_connection(('127.0.0.1',9))\nexcept PermissionError:print('blocked')\nelse:raise AssertionError('network allowed')"
        result=subprocess.run([sys.executable,'-c',script],cwd=core.ROOT,capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(result.stdout.strip(),'blocked')

    def test_cli_failure_creates_report_without_importing_torch(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);checkpoint=root/'wrong.pt';checkpoint.write_bytes(b'wrong')
            result=subprocess.run([sys.executable,str(core.ROOT/'run_cli.py'),'--mode','diagnose',
                                   '--checkpoint',str(checkpoint),'--results-root',str(root/'results')],
                                  cwd=root,capture_output=True,text=True,timeout=15)
            self.assertEqual(result.returncode,1,result.stderr)
            reports=list((root/'results').glob('run_*/report.json'))
            self.assertEqual(len(reports),1)
            report=json.loads(reports[0].read_text(encoding='utf-8'))
            self.assertEqual(report['status'],'failed');self.assertIn('SHA-256',report['error'])
            self.assertFalse((reports[0].parent/'input_copy.png').exists())
            self.assertEqual(checkpoint.read_bytes(),b'wrong')

    def test_job_mock_success_keeps_original_and_exports(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);photo=root/'photo.png';Image.new('RGB',(10,8),'blue').save(photo)
            digest=core.sha256(photo);out=core.new_run(root/'results')
            core.write_json(out/'job.json',{'mode':'auto','checkpoint':'mock.pt','photo':str(photo),
                                          'photo_sha256':digest,'max_side':1600,'roi':None})
            fake=types.ModuleType('torch')
            fake.cuda=types.SimpleNamespace(reset_peak_memory_stats=lambda:None,max_memory_allocated=lambda:123)
            fake.inference_mode=contextlib.nullcontext;fake.autocast=lambda *a,**kw:contextlib.nullcontext()
            fake.bfloat16='bf16'
            predictor=types.SimpleNamespace(safe_test_checkpoint_audit={'final_model_checked':True})
            masks=np.ones((1,8,10),bool)
            with patch.object(backend,'offline_runtime'),patch.object(backend,'preflight',return_value={'mock':True}),patch.object(backend,'build_predictor',return_value=predictor),patch.object(backend,'infer',return_value=([4],masks,[.9])),patch.dict(sys.modules,{'torch':fake}),contextlib.redirect_stdout(__import__('io').StringIO()):
                self.assertEqual(backend.run_job(out/'job.json'),0)
            report=json.loads((out/'report.json').read_text(encoding='utf-8'))
            self.assertTrue(report['original_unchanged']);self.assertFalse(report['quality_verified'])
            self.assertEqual(core.sha256(photo),digest)
            self.assertTrue((out/'masks/object_4_mask.png').is_file())
            with self.assertRaises(FileExistsError):backend.run_job(out/'job.json')

    def test_wrong_official_source_archive_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);archive=root/'fake.zip';archive.write_bytes(b'not source')
            with self.assertRaises(ValueError):source_install.extract(archive,root/'source')
            self.assertFalse((root/'source').exists())

    def test_zip_slip_refused_even_with_test_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);archive=root/'fake.zip'
            with zipfile.ZipFile(archive,'w') as z:z.writestr(f'sam3-{source_install.COMMIT}/sam3/../../escape.py','bad')
            with patch.object(source_install,'ARCHIVE_SHA256',source_install.digest(archive)):
                with self.assertRaises(ValueError):source_install.extract(archive,root/'source')
            self.assertFalse((root/'escape.py').exists())

    def test_installer_is_scoped_and_explicit_about_community_dependency(self):
        script=(core.ROOT/'install.ps1').read_text()
        self.assertIn("$consent -cne 'YES'",script)
        self.assertIn('COMMUNITY triton-windows',script)
        self.assertNotIn('--user',script)
        self.assertNotIn('hf auth',script)
        self.assertIn('https://download.pytorch.org/whl/cu128',script)
        self.assertIn('sam31-safe-test-1.0.1',script)
        self.assertIn("Join-Path $Venv 'Scripts\\python.exe'",script)


if __name__=='__main__':unittest.main(verbosity=2)
