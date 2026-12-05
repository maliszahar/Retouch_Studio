"""2.0.35 integration/lifetime contracts; no fake claim of GPU model execution."""
import base64
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace as NS
import zipfile

import numpy as np
from PIL import Image
import pytest

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT/'Retouch_Studio/local_engine'
sys.path.insert(0,str(ENGINE))
import model_lifecycle as life
import people_workflow as bridge
import sapiens_runtime as runtime
import sapiens_worker as worker


def fake_runtime(root):
    folder = root/'Retouch_Skin_Compare_1.0.0/runtime'
    (folder/'venv/Scripts').mkdir(parents=True)
    (folder/'venv/Scripts/python.exe').write_text('synthetic')
    (folder/'venv/pyvenv.cfg').write_text('include-system-site-packages = false')
    (folder/'.skin_compare_owner').write_text('retouch-skin-compare-1.0.0')
    return folder


def bundle(root,key):
    folder = root/key; folder.mkdir()
    files = {}
    for name in ['config.json','preprocessor_config.json','model.safetensors']:
        (folder/name).write_bytes(b'synthetic')
        files[name] = {'size':9,'sha256':hashlib.sha256(b'synthetic').hexdigest()}
    receipt = {'version':'1.0.0','repo':runtime.BUNDLES[key]['repo'],
        'revision':runtime.BUNDLES[key]['revision'],'files':files}
    (folder/'verified.json').write_text(json.dumps(receipt))
    return folder, receipt


def test_exact_two_models_and_user_tested_revisions():
    assert set(runtime.BUNDLES) == {'sapiens2_1b','sapiens2_04b'}
    assert runtime.DEFAULT_MODEL == 'sapiens2_1b'
    assert runtime.BUNDLES['sapiens2_1b']['revision'] == '60cf0b3584d68dccca9adb3b59677b72a5611378'
    assert runtime.BUNDLES['sapiens2_04b']['revision'] == '449b3c5335e6722bb94990abdd1aa6e612432f22'
    with pytest.raises(ValueError): runtime.select_model('pyrafuse_base')


def test_runtime_autodiscovery_read_only_and_no_sam_adoption(tmp_path,monkeypatch):
    for name in ('RS_SKIN_COMPARE_DIR','RS_SAPIENS_MODELS'): monkeypatch.delenv(name,raising=False)
    folder = fake_runtime(tmp_path)
    result = runtime.resolve_runtime(tmp_path/'Retouch_Studio',tmp_path/'no-config')
    assert result['runtime'] == folder
    assert result['python'] == folder/'venv/Scripts/python.exe'
    (folder/'.skin_compare_owner').write_text('sam31-safe-test-1.0.1')
    with pytest.raises(FileNotFoundError): runtime.resolve_runtime(tmp_path/'Retouch_Studio',tmp_path/'no-config')


def test_explicit_runtime_and_model_root_config_no_environment_mutation(tmp_path,monkeypatch):
    for name in ('RS_SKIN_COMPARE_DIR','RS_SAPIENS_MODELS'): monkeypatch.delenv(name,raising=False)
    folder = fake_runtime(tmp_path)
    config = tmp_path/'config.json'
    config.write_text(json.dumps({'test_dir':str(folder.parent),'model_root':str(tmp_path/'models')}))
    before = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob('*'))
    result = runtime.resolve_runtime(tmp_path/'elsewhere',config)
    assert result['model_root'] == tmp_path/'models'
    assert sorted(p.relative_to(tmp_path) for p in tmp_path.rglob('*')) == before
    (folder/'venv/pyvenv.cfg').write_text('include-system-site-packages = true')
    with pytest.raises(FileNotFoundError): runtime.resolve_runtime(tmp_path/'elsewhere',config)


@pytest.mark.parametrize('key',list(runtime.BUNDLES))
def test_only_selected_bundle_verified_revisions_hashes_and_read_only(tmp_path,key):
    folder,receipt = bundle(tmp_path,key)
    assert runtime.verify_bundle(tmp_path,key)[0] == folder
    receipt['revision'] = 'a'*40
    (folder/'verified.json').write_text(json.dumps(receipt))
    with pytest.raises(ValueError,match='ревізію'): runtime.verify_bundle(tmp_path,key)
    receipt['revision'] = runtime.BUNDLES[key]['revision']
    (folder/'verified.json').write_text(json.dumps(receipt))
    (folder/'model.safetensors').write_bytes(b'changed!!')
    with pytest.raises(ValueError,match='SHA-256'): runtime.verify_bundle(tmp_path,key)
    assert (folder/'model.safetensors').read_bytes() == b'changed!!'
    assert not (tmp_path/({'sapiens2_1b','sapiens2_04b'}-{key}).pop()).exists()


@pytest.mark.parametrize('name',['../outside','D:/outside','/outside','dir\\file',''])
def test_model_manifest_cannot_escape_folder(tmp_path,name):
    with pytest.raises(ValueError): runtime.safe_file(tmp_path,name)


def test_mapped_classes_exclude_clothing_shoes_hair_lips_teeth_and_bg():
    labels = {i:'LABEL_'+str(i) for i in range(29)}
    assert runtime.check_labels(NS(num_labels=29,id2label=labels)) == sorted(runtime.SKIN_CLASSES)
    assert not set(runtime.SKIN_CLASSES)&{0,1,2,4,9,10,13,18,19,23,24,25,26,27,28}
    labels[22] = 'Clothing'
    with pytest.raises(ValueError): runtime.check_labels(NS(num_labels=29,id2label=labels))


def test_native_projection_threshold_soft_alpha_and_source_unchanged():
    alpha = np.zeros((180,120),np.uint8);alpha[20:100,30:80]=80
    person = Image.fromarray(alpha);before=person.tobytes()
    mask=worker.project(np.ones((16,12),np.float32),person)
    np.testing.assert_array_equal(np.asarray(mask),alpha)
    assert person.tobytes() == before
    assert not np.asarray(worker.project(np.full((16,12),.5,np.float32),person)).any()
    with pytest.raises(ValueError): worker.project(np.full((16,12),np.nan,np.float32),person)


@pytest.mark.parametrize('key',list(runtime.BUNDLES))
@pytest.mark.parametrize('bad_keys',[False,True])
def test_inference_wiring_with_synthetic_logits_not_a_real_model(monkeypatch,tmp_path,key,bad_keys):
    import contextlib
    import importlib.metadata
    from types import ModuleType
    calls=[]
    monkeypatch.setattr(worker,'offline',lambda:calls.append('offline'))
    monkeypatch.setattr(worker,'verify_bundle',lambda root,model:(tmp_path,{'repo':runtime.BUNDLES[model]['repo'],'revision':runtime.BUNDLES[model]['revision']}))
    monkeypatch.setattr(importlib.metadata,'version',lambda name:{'torchvision':'0.25.0+cu128','transformers':'5.26.0'}[name])
    class Tensor:
        def __init__(self,data):self.data=np.asarray(data)
        @property
        def shape(self):return self.data.shape
        @property
        def ndim(self):return self.data.ndim
        def to(self,**kw):return self
        def float(self):return self
        def __getitem__(self,key):return Tensor(self.data[key])
        def sum(self,dim):return Tensor(self.data.sum(axis=dim))
        def clamp(self,a,b):return Tensor(self.data.clip(a,b))
        def cpu(self):return self
        def numpy(self):return self.data
    torch=ModuleType('torch');torch.__version__='2.10.0+cu128';torch.float16='fp16'
    torch.set_num_threads=lambda n:None
    torch.inference_mode=contextlib.nullcontext;torch.autocast=lambda *a,**kw:contextlib.nullcontext()
    torch.isfinite=lambda t:NS(all=lambda:NS(item=lambda:bool(np.isfinite(t.data).all())))
    def softmax(t,dim):
        x=np.exp(t.data-t.data.max(axis=dim,keepdims=True));return Tensor(x/x.sum(axis=dim,keepdims=True))
    torch.softmax=softmax
    torch.cuda=NS(is_available=lambda:True,reset_peak_memory_stats=lambda:None,synchronize=lambda:None,
        max_memory_allocated=lambda:1024,max_memory_reserved=lambda:2048,get_device_name=lambda:'synthetic CUDA stub')
    logits=np.full((1,29,4,3),-20,np.float32);logits[:,3]=20
    class Model:
        config=NS(num_labels=29,id2label={i:'LABEL_'+str(i) for i in range(29)})
        def to(self,**kw):assert kw=={'device':'cuda','dtype':'fp16'};return self
        def eval(self):return self
        def __call__(self,tensor):calls.append('forward');return NS(logits=Tensor(logits))
    def load(path,**kw):
        calls.append(('load',kw));return Model(),{'missing_keys':['bad'] if bad_keys else []}
    rgb=Image.new('RGB',(120,180),(240,130,30));person=Image.new('L',rgb.size);person.paste(80,(20,30,60,90))
    rgb_before,alpha_before=rgb.tobytes(),person.tobytes()
    class Processor:
        image_mean=[.485,.456,.406];image_std=[.229,.224,.225]
        def __call__(self,**kw):
            assert kw['images'] is rgb and kw['images'].size==(120,180)
            assert kw['size']=={'height':1024,'width':768}
            assert kw['do_pad'] is kw['do_center_crop'] is False
            calls.append('processor');return {'pixel_values':Tensor(np.zeros((1,3,1024,768),np.float32))}
    transformers=ModuleType('transformers')
    transformers.Sapiens2ForSemanticSegmentation=NS(from_pretrained=load)
    transformers.AutoImageProcessor=NS(from_pretrained=lambda *a,**kw:Processor())
    monkeypatch.setitem(sys.modules,'torch',torch);monkeypatch.setitem(sys.modules,'transformers',transformers)
    if bad_keys:
        with pytest.raises(ValueError,match='Ключі'):worker.infer(rgb,person,key,tmp_path)
        assert 'forward' not in calls and 'processor' not in calls
    else:
        result=worker.infer(rgb,person,key,tmp_path)
        assert worker.decode(result['mask'],'L').tobytes()==alpha_before
        assert result['skin_info']['model']==key and result['skin_info']['context']=='original_full_frame'
        assert result['skin_info']['unload_policy']=='process_exit_before_next_job'
        assert result['skin_info']['device']=='synthetic CUDA stub'
    assert calls[0]=='offline'
    opts=next(call[1] for call in calls if isinstance(call,tuple) and call[0]=='load')
    assert opts['local_files_only'] is True and opts['trust_remote_code'] is False
    assert opts['use_safetensors'] is True and opts['output_loading_info'] is True
    assert rgb.tobytes()==rgb_before and person.tobytes()==alpha_before
    assert list(tmp_path.iterdir())==[]


def test_reply_is_native_mask_cyan_only_display_and_no_rgb_exports():
    mask=Image.new('L',(180,120));mask.paste(80,(30,20,70,60))
    result=worker.reply(mask,{'model':'sapiens2_1b'})
    assert result['kind']=='skin' and result['width']==180 and result['height']==120
    assert worker.decode(result['mask'],'L').tobytes()==mask.tobytes()
    overlay=np.array(worker.decode(result['overlay'],'RGBA'))
    assert (overlay[:,:,:3]==[0,200,255]).all()
    assert overlay[:,:,3].max()==28
    assert result['maskCoverage']['cols']==96
    assert not {'jpeg','rgb','photo','cutout'}&set(result)


def test_offline_blocks_socket_in_child_only():
    code="from sapiens_runtime import offline; offline(); import socket; socket.create_connection(('example.invalid',443))"
    result=subprocess.run([sys.executable,'-c',code],cwd=ENGINE,capture_output=True,timeout=5)
    assert result.returncode!=0 and b'Network disabled' in result.stderr


@pytest.mark.parametrize('key',list(runtime.BUNDLES))
def test_bridge_uses_existing_compare_python_not_sam_and_waits_for_exit(tmp_path,monkeypatch,key):
    child=tmp_path/'child.py'
    child.write_text("import json,sys,time,os\np=json.load(sys.stdin)\nprint('RS_WORKFLOW_RESULT:'+json.dumps({'key':p['skin_model'],'runtime':os.environ['RS_SAPIENS_RUNTIME']}),flush=True)\ntime.sleep(.15)\n")
    selected={'python':Path(sys.executable),'runtime':tmp_path/'runtime','model_root':tmp_path/'models'}
    monkeypatch.setattr(runtime,'resolve_runtime',lambda:selected)
    monkeypatch.setattr(bridge,'SAPIENS_WORKER',child)
    monkeypatch.setattr(bridge,'discover_python',lambda *a,**kw:pytest.fail('must not use old engine/SAM Python'))
    began=time.monotonic()
    result=bridge.execute({'op':'skin','skin_model':key},timeout_seconds=5)
    assert result=={'key':key,'runtime':str(selected['runtime'])}
    assert time.monotonic()-began>=.15


def test_two_real_bridge_children_never_overlap_even_after_early_result(tmp_path,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    log=tmp_path/'synthetic-lifetime.txt'
    child=tmp_path/'child.py'
    child.write_text("import sys,json,time\np=json.load(sys.stdin)\n"+
        "with open("+repr(str(log))+",'a') as f:f.write('start '+p['skin_model']+'\\n')\n"+
        "print('RS_WORKFLOW_RESULT:{}',flush=True)\ntime.sleep(.15)\n"+
        "with open("+repr(str(log))+",'a') as f:f.write('end '+p['skin_model']+'\\n')\n")
    monkeypatch.setattr(bridge,'MODEL_RESOURCES',life.ModelLifecycle())
    monkeypatch.setattr(bridge,'SAPIENS_WORKER',child)
    monkeypatch.setattr(runtime,'resolve_runtime',lambda:{'python':Path(sys.executable),'runtime':tmp_path,'model_root':tmp_path})
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(bridge.execute,{'op':'skin','skin_model':key},timeout_seconds=5) for key in runtime.BUNDLES]
        assert all(f.result()=={} for f in futures)
    events=log.read_text().splitlines()
    assert len(events)==4
    assert events[0].startswith('start ') and events[1]==events[0].replace('start ','end ')
    assert events[2].startswith('start ') and events[3]==events[2].replace('start ','end ')


def test_skin_timeout_reaps_child_and_next_request_can_run(tmp_path,monkeypatch):
    child=tmp_path/'child.py';child.write_text('import time;time.sleep(30)')
    monkeypatch.setattr(bridge,'MODEL_RESOURCES',life.ModelLifecycle())
    monkeypatch.setattr(bridge,'SAPIENS_WORKER',child)
    monkeypatch.setattr(runtime,'resolve_runtime',lambda:{'python':Path(sys.executable),'runtime':tmp_path,'model_root':tmp_path})
    popen=subprocess.Popen;children=[]
    def spawn(*a,**kw):
        process=popen(*a,**kw);children.append(process);return process
    monkeypatch.setattr(bridge.subprocess,'Popen',spawn)
    with pytest.raises(TimeoutError):bridge.execute({'op':'skin'},timeout_seconds=.2)
    assert len(children)==1 and children[0].poll() is not None
    assert not bridge.MODEL_RESOURCES.blocked
    child.write_text("import sys,json;json.load(sys.stdin);print('RS_WORKFLOW_RESULT:{}')")
    assert bridge.execute({'op':'skin'},timeout_seconds=5)=={}


def test_unreaped_owned_child_quarantines_further_models(monkeypatch):
    manager=life.ModelLifecycle();monkeypatch.setattr(bridge,'MODEL_RESOURCES',manager)
    class Stuck:
        def poll(self):return None
        def kill(self):pass
        def wait(self,timeout):raise subprocess.TimeoutExpired('synthetic',timeout)
    with pytest.raises(RuntimeError,match='заблоковано'):bridge.reap_worker(Stuck())
    assert manager.blocked
    with pytest.raises(RuntimeError,match='заблоковано'):
        with manager.use():pytest.fail('cannot start a second model')


def test_unknown_model_refused_before_discovery_or_spawn(monkeypatch):
    monkeypatch.setattr(runtime,'resolve_runtime',lambda:pytest.fail('no discovery'))
    with pytest.raises(ValueError): bridge.execute({'op':'skin','skin_model':'other'})


def test_idle_60_seconds_no_health_refresh_and_no_release_while_busy():
    now=[0.];manager=life.ModelLifecycle(lambda:now[0]);released=[]
    manager.register(lambda:released.append(now[0]))
    with manager.use():
        now[0]=120
        assert not manager.release_idle(), 'long inference is NOT idle'
    now[0]=179.99;assert not manager.release_idle()
    now[0]=180;assert manager.release_idle()
    assert released==[180]
    now[0]=240;assert not manager.release_idle(), 'do not run gc every second forever'


def test_switch_releases_cached_models_before_child_and_excludes_concurrent_model():
    manager=life.ModelLifecycle();events=[];manager.register(lambda:events.append('release'))
    entered=threading.Event();release=threading.Event()
    def first():
        with manager.use(release_before=True):
            events.append('sam');entered.set();release.wait(3);events.append('sam_exited')
    thread=threading.Thread(target=first);thread.start();assert entered.wait(2)
    assert not manager.release_idle()
    def second():
        with manager.use(release_before=True):events.append('sapiens')
    next_thread=threading.Thread(target=second);next_thread.start()
    time.sleep(.05);assert 'sapiens' not in events
    release.set();thread.join(2);next_thread.join(2)
    assert events==['release','sam','sam_exited','release','sapiens']


def test_waiting_for_model_lease_remains_cancellable():
    manager=life.ModelLifecycle();entered=threading.Event();release=threading.Event()
    def hold():
        with manager.use():entered.set();release.wait(3)
    thread=threading.Thread(target=hold);thread.start();assert entered.wait(2)
    def cancelled():raise InterruptedError('cancel')
    try:
        with pytest.raises(InterruptedError):
            with manager.use(check=cancelled):pytest.fail('cannot enter occupied model lease')
    finally:release.set();thread.join(2)


def test_legacy_server_closes_all_persistent_models_not_just_landmarker():
    spec=importlib.util.spec_from_file_location('rs_sapiens_lifecycle_test_server',ENGINE/'server.py')
    server=importlib.util.module_from_spec(spec);spec.loader.exec_module(server)
    closed=[]
    server.landmarker=NS(close=lambda:closed.append('landmarker'))
    server._MP_TASK_DET=NS(close=lambda:closed.append('task'))
    server._YUNET_DET=object();server._YUNET_SIZE=(100,100)
    server.release_cached_models()
    assert closed==['landmarker','task']
    assert server.landmarker is server._MP_TASK_DET is server._YUNET_DET is server._YUNET_SIZE is None
    assert server.MODEL_IDLE_UNLOAD_SEC==60 and server.MODEL_RESOURCES is bridge.MODEL_RESOURCES
    server.release_cached_models()  # idempotent, no double close
    assert closed==['landmarker','task']


def test_worker_code_keeps_user_tested_api_and_no_caches_downloads_or_photo_files():
    source=(ENGINE/'sapiens_worker.py').read_text()
    assert source.index('    offline()')<source.index('    import torch')
    for contract in ["images=rgb",'local_files_only=True','trust_remote_code=False',"dtype=torch.float16",
                     "attn_implementation='sdpa'",'output_loading_info=True',"do_pad=False",'do_center_crop=False']:
        assert contract in source
    assert '.cpu().numpy()' in source and 'torch.softmax(logits.float()' in source
    assert 'cv2' not in source and 'torch.hub' not in source
    assert "open('w" not in source and 'Image.open(io.BytesIO' in source


def test_archives_include_exact_modules_and_no_runtime_config_or_models():
    version=json.loads((ENGINE/'manifest.json').read_text())['version'];assert version=='2.0.35'
    with zipfile.ZipFile(ROOT/f'Retouch_Studio_{version}_full.zip') as archive:
        for name in ['sapiens_runtime.py','sapiens_worker.py','model_lifecycle.py','CONFIGURE_SKIN_MODELS.bat','configure_skin_models.ps1']:
            assert archive.read('local_engine/'+name)==(ENGINE/name).read_bytes()
        assert not any('sapiens_config.json' in n or '/runtime/' in n or n.endswith(('.jpg','.pt','.safetensors')) for n in archive.namelist())
    with zipfile.ZipFile(ROOT/f'Retouch_Studio/Retouch_Studio_{version}.ccx') as archive:
        for name in ['sapiens_runtime.py','sapiens_worker.py','model_lifecycle.py']:
            assert archive.read(name)==(ENGINE/name).read_bytes()
