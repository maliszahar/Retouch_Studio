"""Standalone mother's photo probe: synthetic contracts, NOT real model QA."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import zipfile

import numpy as np
from PIL import Image
import pytest

ROOT=Path(__file__).resolve().parents[1]
ENGINE=ROOT/'Retouch_Studio/local_engine'
sys.path.insert(0,str(ENGINE))
sys.path.insert(0,str(ROOT/'tools/retouch_photo_test'))
sys.path.insert(0,str(ROOT/'tools/retouch_weights_check'))

def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

photo=load('local_photo_probe',ROOT/'tools/retouch_photo_test/photo_test.py')
package=load('local_photo_package',ROOT/'scripts/package_retouch_photo_test.py')


def blob(monkeypatch,data=b'weights'):
    monkeypatch.setattr(photo,'PARSER_SIZE',len(data))
    monkeypatch.setattr(photo,'PARSER_SHA',hashlib.sha256(data).hexdigest())
    return data


def test_downloader_verifies_caches_and_does_not_send_photo_paths(tmp_path,monkeypatch):
    data=blob(monkeypatch);calls=[]
    def download(url,timeout):calls.append((url,timeout));return io.BytesIO(data)
    monkeypatch.setattr(photo.urllib.request,'urlopen',download)
    result=photo.download_parser(tmp_path/'models')
    assert result.read_bytes()==data
    assert calls==[(photo.PARSER_URL,30)]
    assert photo.download_parser(tmp_path/'models')==result
    assert len(calls)==1 and not list(result.parent.glob('*.part'))


def test_existing_wrong_file_is_not_overwritten_or_removed(tmp_path,monkeypatch):
    blob(monkeypatch)
    target=tmp_path/'resnet18.pt';target.write_bytes(b'wrong!!')
    monkeypatch.setattr(photo.urllib.request,'urlopen',lambda *a,**k:pytest.fail('must not download over old file'))
    with pytest.raises(photo.probe.ProbeError):photo.download_parser(tmp_path)
    assert target.read_bytes()==b'wrong!!'


def test_oversize_download_removes_only_own_partial(tmp_path,monkeypatch):
    blob(monkeypatch)
    keep=tmp_path/'old.part';keep.write_bytes(b'do not touch')
    monkeypatch.setattr(photo.urllib.request,'urlopen',lambda *a,**k:io.BytesIO(b'x'*30))
    with pytest.raises(photo.probe.ProbeError):photo.download_parser(tmp_path)
    assert keep.read_bytes()==b'do not touch' and list(tmp_path.iterdir())==[keep]


def test_download_folder_symlinks_refused(tmp_path,monkeypatch):
    blob(monkeypatch);real=tmp_path/'real';real.mkdir();link=tmp_path/'link';link.symlink_to(real)
    with pytest.raises(photo.probe.ProbeError):photo.download_parser(link)
    assert list(real.iterdir())==[]


def test_user_cancellation_stops_before_inference(tmp_path,monkeypatch):
    import selection
    source=tmp_path/'local.png';Image.new('RGB',(600,900)).save(source)
    monkeypatch.setattr(photo,'start_parent_guard',lambda *a:None)
    monkeypatch.setattr(photo.probe,'verify_runtime',lambda *a:None)
    monkeypatch.setattr(photo.probe,'engine_is_running',lambda:False)
    monkeypatch.setattr(photo.probe,'offline',lambda:None)
    monkeypatch.setattr(photo.probe,'checkpoint_info',lambda *a:{'checkpoint_matches_candidate':True})
    monkeypatch.setattr(selection,'confirm_roi',lambda *a:None)
    out=photo.child(NS(stage='preflight',runtime=tmp_path,photo=source,checkpoint=tmp_path/'x',parent_pid=1))
    assert out['error_code']=='selection_cancelled' and out['status']=='error'


def test_native_output_changes_only_authorized_roi_and_effect_pixels(tmp_path,monkeypatch):
    monkeypatch.setattr(photo,'ROI',(10,12,17,19))
    rgb=np.random.default_rng(7).integers(0,256,size=(20,25,3),dtype=np.uint8)
    image=Image.fromarray(rgb);corrected=255-rgb[4:11,3:10]
    alpha=np.ones((7,7),np.float32);alpha[2:4,2:5]=0;alpha[:,0]=.17
    checks,changed=photo.render_outputs(image,corrected,alpha,tmp_path,roi=(3,4,10,11))
    assert all(checks.values()) and changed['70']>0
    full=np.asarray(Image.open(tmp_path/'FULL_70.png'))
    outside=np.ones(rgb.shape[:2],bool);outside[4:11,3:10]=False
    assert np.array_equal(full[outside],rgb[outside])
    assert np.array_equal(full[4:11,3:10][alpha==0],rgb[4:11,3:10][alpha==0])
    from retouch_core import composite
    for label,amount in [('35',.35),('70',.7)]:
        out=np.asarray(Image.open(tmp_path/('MOTHER_'+label+'.png')))
        assert np.array_equal(out,composite(rgb[4:11,3:10],corrected,alpha,amount))
    assert image.tobytes()==rgb.tobytes()


def test_invalid_or_empty_effect_alpha_no_fallback(tmp_path,monkeypatch):
    monkeypatch.setattr(photo,'ROI',(1,1,3,3))
    image=Image.new('RGB',(4,4));corrected=np.zeros((2,2,3),np.uint8)
    for alpha in (np.zeros((2,2),np.float32),np.full((2,2),np.nan,np.float32),np.ones((1,2),np.float32)):
        with pytest.raises(photo.probe.ProbeError):photo.render_outputs(image,corrected,alpha,tmp_path)
    assert list(tmp_path.iterdir())==[]


def test_output_png_is_fresh_no_inherited_exif_or_camera_metadata(tmp_path):
    image=Image.new('RGB',(4,5),(20,30,40))
    image.info.update(exif=b'Exif\0\0private camera info',comment='private',description='private')
    photo.write_png(image,tmp_path/'test.png')
    with Image.open(tmp_path/'test.png') as out:
        assert out.tobytes()==image.tobytes()
        assert 'icc_profile' in out.info and 'exif' not in out.info
        assert not out.getexif() and 'comment' not in out.info


def test_parent_death_monitor_terminates_own_worker_only():
    states=iter([True,False]);codes=[]
    photo.monitor_parent(lambda:next(states),terminate=codes.append,interval=.001)
    assert codes==[124]


def test_guard_requires_live_parent_before_starting_model():
    for pid in (None,0,-1):
        with pytest.raises(photo.probe.ProbeError):photo.start_parent_guard(pid)
    if sys.platform!='win32':
        with pytest.raises(photo.probe.ProbeError):photo.start_parent_guard(os.getppid()+987654)


def run_main(tmp_path,monkeypatch,fail=None,unconfirmed=False,commands=None,extra=(),no_local_change=False):
    calls=[]
    monkeypatch.setattr(photo.probe,'verify_runtime',lambda *a:None)
    def run(command,timeout):
        if commands is not None:commands.append(command)
        stage=command[command.index('--stage')+1];calls.append(stage)
        assert '--parent-pid' in command and command[command.index('--parent-pid')+1]==str(os.getpid())
        if stage==fail:
            if unconfirmed:raise photo.probe.ProbeError('child_exit_unconfirmed','test unconfirmed')
            return {'status':'error','stage':stage,'error_code':'guard_skipped','child_exit_confirmed':True}
        return {'status':'success','stage':stage,'child_exit_confirmed':True,
                'selection_confirmed':True,'approved_sha256':'a'*64,'approved_roi':[100,100,300,300],
                **({'changed_pixels':{'70':0}} if no_local_change and stage=='inpaint' else {})}
    monkeypatch.setattr(photo.probe,'run_child',run)
    monkeypatch.setattr(sys,'argv',['photo_test.py','--photo','some photo.jpg','--checkpoint','some weights.pt',
                                 '--runtime','runtime','--out',str(tmp_path),*extra])
    rc=photo.main()
    return rc,calls,json.loads((tmp_path/'RESULT.txt').read_text())


def test_pipeline_order_and_confirmed_exits(tmp_path,monkeypatch):
    rc,calls,out=run_main(tmp_path,monkeypatch)
    assert rc==0 and calls==['preflight','download','parse','retouch']
    assert out['all_child_exits_confirmed'] is True and out['quality_validated'] is False
    assert out['photoshop_tested'] is False


def test_no_retouch_after_unreliable_face_parser(tmp_path,monkeypatch):
    rc,calls,out=run_main(tmp_path,monkeypatch,fail='parse')
    assert rc==1 and calls==['preflight','download','parse']
    assert out['status']=='error'


def test_unconfirmed_child_never_claims_all_exits_confirmed(tmp_path,monkeypatch):
    rc,calls,out=run_main(tmp_path,monkeypatch,fail='retouch',unconfirmed=True)
    assert rc==1 and out['all_child_exits_confirmed'] is False
    assert out['error_code']=='child_exit_unconfirmed'


def test_archive_exact_no_user_pixels_or_weights(tmp_path,monkeypatch):
    monkeypatch.setattr(package,'OUT',tmp_path/'photo.zip')
    package.main();first=package.OUT.read_bytes();package.main();assert first==package.OUT.read_bytes()
    with zipfile.ZipFile(package.OUT) as z:
        assert len(z.namelist())==len(package.payload())
        assert not any(n.endswith(('.png','.jpg','.pt','.pth','.onnx','.exe','.npy')) for n in z.namelist())
        receipt=json.loads(z.read(package.PREFIX+'package_files.json'))
        assert receipt['version']==photo.VERSION
        assert receipt['photos_included'] is False and receipt['weights_included'] is False
        for name,meta in receipt['files'].items():
            data=z.read(package.PREFIX+name)
            assert len(data)==meta['size'] and hashlib.sha256(data).hexdigest()==meta['sha256']
        assert z.read(package.PREFIX+'start_photo_test.ps1').startswith(b'\xef\xbb\xbf')
        bat=z.read(package.PREFIX+'START_PHOTO_TEST.bat')
        assert b'\n' not in bat.replace(b'\r\n',b'')


def test_vendor_safe_loading_and_no_pretrained_implicit_downloads():
    vendor=ROOT/'tools/retouch_photo_test/vendor'
    code=(vendor/'face_bisenet.py').read_text()
    assert 'resnet18(weights=None)' in code and 'resnet34(weights=None)' in code
    assert 'from .face_resnet import' in code
    assert 'MIT License' in (vendor/'LICENSE_face_parsing.txt').read_text()
    assert 'BSD 3-Clause' in (vendor/'LICENSE_torchvision.txt').read_text()
    src=(ROOT/'tools/retouch_photo_test/photo_test.py').read_text()
    assert 'weights_only=True' in src and 'strict=True' in src
    assert 'probe.offline()' in src and 'os.link(partial,target)' in src
    assert 'os._exit' in src and 'WaitForSingleObject' in src
    assert 'map_location=\'cpu\'' in src


def test_windows_no_hardlink_fallback_keeps_verified_download(tmp_path,monkeypatch):
    data=blob(monkeypatch)
    monkeypatch.setattr(photo.urllib.request,'urlopen',lambda *a,**k:io.BytesIO(data))
    monkeypatch.setattr(photo.os,'link',lambda *a:(_ for _ in ()).throw(OSError('no hardlinks')))
    monkeypatch.setattr(photo.sys,'platform','win32')
    target=photo.download_parser(tmp_path)
    assert target.read_bytes()==data and not list(tmp_path.glob('*.part'))


def test_preflight_failure_never_downloads_or_runs_models(tmp_path,monkeypatch):
    rc,calls,out=run_main(tmp_path,monkeypatch,fail='preflight')
    assert rc==1 and calls==['preflight'] and out['status']=='error'


def test_unexpected_error_diagnostic_keeps_model_keys_but_removes_local_paths():
    args=NS(photo=r'D:\Photos\private.jpg',checkpoint=r'D:\weights\private.pt',runtime=r'D:\private-env',models=r'D:\models',out=r'D:\results')
    text=photo.safe_diagnostic(RuntimeError('Missing keys: fpn.backbone.conv1.weight; '+args.photo+'; '+args.checkpoint),args)
    assert 'fpn.backbone.conv1.weight' in text and '<local-path>' in text
    assert args.photo not in text and args.checkpoint not in text


def test_local_photo_approval_and_immutable_source_binding(tmp_path,monkeypatch):
    import selection
    path=tmp_path/'my local photo.png';Image.new('RGB',(600,900),(100,70,30)).save(path)
    monkeypatch.setattr(selection,'confirm_roi',lambda image,initial:(100,140,350,450))
    ticket=selection.approve_photo(path)
    assert ticket['selection_confirmed'] and ticket['approved_roi']==[100,140,350,450]
    image,roi=selection.approved_photo(path,ticket['approved_sha256'],ticket['approved_roi'])
    assert image.size==(600,900) and roi==(100,140,350,450)
    Image.new('RGB',(600,900),(99,70,30)).save(path)
    with pytest.raises(photo.probe.ProbeError) as error:selection.approved_photo(path,ticket['approved_sha256'],ticket['approved_roi'])
    assert error.value.code=='source_changed'


def test_source_changed_while_preview_open_is_rejected(tmp_path,monkeypatch):
    import selection
    path=tmp_path/'local.png';Image.new('RGB',(600,900),(100,70,30)).save(path)
    def change(image,initial):
        Image.new('RGB',(600,900),(50,70,30)).save(path)
        return (100,140,350,450)
    monkeypatch.setattr(selection,'confirm_roi',change)
    with pytest.raises(photo.probe.ProbeError) as error:selection.approve_photo(path)
    assert error.value.code=='source_changed'


def test_selection_checks_native_bounds_and_minimum_size():
    import selection
    assert selection.checked_roi((600,900),[100,100,300,300])==(100,100,300,300)
    assert selection.suggested_roi((3840,5760))==(1360,1140,1980,1880)
    assert selection.suggested_roi((1920,2880))==(680,570,990,940)
    for roi in ([-1,0,300,300],[0,0,700,300],[1,1,20,20],[100,100,90,300],['1',0,300,300]):
        with pytest.raises(photo.probe.ProbeError):selection.checked_roi((600,900),roi)


def test_models_cannot_read_unknown_source_without_approval(tmp_path):
    import selection
    with pytest.raises(photo.probe.ProbeError) as error:selection.approved_photo(tmp_path/'not read',None,None)
    assert error.value.code=='approval_missing'


def test_approval_is_passed_to_both_models(tmp_path,monkeypatch):
    commands=[]
    rc,calls,out=run_main(tmp_path,monkeypatch,commands=commands)
    assert rc==0
    for command in commands:
        if command[command.index('--stage')+1] in ('parse','retouch'):
            assert command[command.index('--approved-sha')+1]=='a'*64
            start=command.index('--approved-roi')+1
            assert command[start:start+4]==['100','100','300','300']


def test_false_success_without_user_confirmation_blocks_download(tmp_path,monkeypatch):
    calls=[]
    monkeypatch.setattr(photo.probe,'verify_runtime',lambda *a:None)
    def fake(command,timeout):
        stage=command[command.index('--stage')+1];calls.append(stage)
        return {'status':'success','child_exit_confirmed':True,'selection_confirmed':False}
    monkeypatch.setattr(photo.probe,'run_child',fake)
    monkeypatch.setattr(sys,'argv',['photo_test.py','--photo','photo.jpg','--checkpoint','weights.pt','--runtime','runtime','--out',str(tmp_path)])
    assert photo.main()==1 and calls==['preflight']
    assert json.loads((tmp_path/'RESULT.txt').read_text())['error_code']=='approval_missing'


def test_skin_probability_diagnostic_is_viewable_loss_bounded_and_has_no_metadata(tmp_path):
    p=np.linspace(0,1,512*512,dtype=np.float32).reshape(512,512)
    info=photo.write_skin_confidence(p,tmp_path)
    with Image.open(tmp_path/info['file']) as im:
        recovered=np.asarray(im).astype(np.float32)/65535
        assert im.size==(512,512) and im.format=='PNG'
        assert not im.info and not im.getexif()
    assert np.abs(p-recovered).max()<=1/65535
    assert info['photo_metadata_included'] is False
    with pytest.raises(FileExistsError):photo.write_skin_confidence(p,tmp_path)


@pytest.mark.parametrize('value',[float('nan'),float('inf'),-0.1,1.1])
def test_invalid_skin_probability_diagnostic_is_not_written(tmp_path,value):
    p=np.ones((512,512),np.float32);p[0,0]=value
    with pytest.raises(photo.probe.ProbeError):photo.write_skin_confidence(p,tmp_path)
    assert not list(tmp_path.iterdir())


def test_local_download_requires_consent_before_any_io(tmp_path,monkeypatch):
    monkeypatch.setattr(photo.urllib.request,'urlopen',lambda *a,**k:pytest.fail('no download without consent'))
    with pytest.raises(photo.probe.ProbeError,match='згоди'):photo.download_local(tmp_path)
    assert not list(tmp_path.iterdir())


def test_local_download_checks_hash_reuses_cache_and_never_overwrites(tmp_path,monkeypatch):
    import retouch_local
    data=b'joint local checkpoint'
    monkeypatch.setattr(retouch_local,'LOCAL',{'size':len(data),'sha256':hashlib.sha256(data).hexdigest()})
    calls=[]
    def download(url,timeout):calls.append(url);return io.BytesIO(data)
    monkeypatch.setattr(photo.urllib.request,'urlopen',download)
    path=photo.download_local(tmp_path,consent=True)
    assert path.name=='joint_20210926.pth' and path.read_bytes()==data
    assert photo.download_local(tmp_path,consent=True)==path and calls==[photo.LOCAL_URL]
    path.write_bytes(b'foreign file')
    with pytest.raises(photo.probe.ProbeError):photo.download_local(tmp_path,consent=True)
    assert path.read_bytes()==b'foreign file' and len(calls)==1


def test_local_explicit_checkpoint_is_read_only_no_download(tmp_path,monkeypatch):
    import retouch_local
    data=b'joint';original=tmp_path/'original.pth';original.write_bytes(data)
    monkeypatch.setattr(retouch_local,'LOCAL',{'size':len(data),'sha256':hashlib.sha256(data).hexdigest()})
    monkeypatch.setattr(photo.urllib.request,'urlopen',lambda *a,**k:pytest.fail('reuse local file'))
    assert photo.download_local(tmp_path/'unused',consent=True,existing=original)==original
    assert not (tmp_path/'unused').exists() and original.read_bytes()==data


def test_local_pipeline_networks_are_sequential_children_with_bound_source(tmp_path,monkeypatch):
    commands=[]
    rc,calls,out=run_main(tmp_path,monkeypatch,commands=commands,extra=['--allow-local-synthesis'])
    assert rc==0 and calls==['preflight','download','download-local','parse','retouch','detect','inpaint','combined']
    assert out['local_synthesis_consent'] is True and out['mode']=='abpn_local_and_blend_no_whitening'
    for command in commands:
        assert '--allow-local-synthesis' in command
        stage=command[command.index('--stage')+1]
        if stage in ('parse','retouch','detect','inpaint','combined'):
            assert command[command.index('--approved-sha')+1]=='a'*64
            assert command[command.index('--approved-roi')+1:command.index('--approved-roi')+5]==['100','100','300','300']
    assert out['all_child_exits_confirmed'] is True and out['quality_validated'] is False


def test_detector_failure_never_runs_inpainting_or_combined(tmp_path,monkeypatch):
    rc,calls,out=run_main(tmp_path,monkeypatch,fail='detect',extra=['--allow-local-synthesis'])
    assert rc==1 and calls[-1]=='detect' and 'inpaint' not in calls and 'combined' not in calls
    assert out['status']=='error'


def test_render_comparison_prefix_keeps_original_files_and_bitwise_isolation(tmp_path):
    rgb=np.full((200,200,3),120,np.uint8);image=Image.fromarray(rgb)
    corrected=np.full((128,128,3),180,np.uint8);alpha=np.ones((128,128),np.float32);alpha[:30]=0
    for prefix in ('BLEND','LOCAL','MOTHER'):
        checks,_=photo.render_outputs(image,corrected,alpha,tmp_path,roi=(0,0,128,128),prefix=prefix,write_full=prefix=='MOTHER')
        assert all(checks.values())
        assert np.array_equal(np.asarray(Image.open(tmp_path/(prefix+'_70.png')))[:30],rgb[:30,:128])
    assert len(list(tmp_path.glob('*.png')))==7


def test_unconfirmed_inpainting_exit_blocks_next_model(tmp_path,monkeypatch):
    rc,calls,out=run_main(tmp_path,monkeypatch,fail='inpaint',unconfirmed=True,extra=['--allow-local-synthesis'])
    assert rc==1 and calls[-1]=='inpaint' and 'combined' not in calls
    assert out['all_child_exits_confirmed'] is False


def test_local_downloader_cleans_only_its_partial_on_wrong_hash(tmp_path,monkeypatch):
    import retouch_local
    data=b'joint'
    monkeypatch.setattr(retouch_local,'LOCAL',{'size':4,'sha256':'0'*64})
    keep=tmp_path/'unrelated.part';keep.write_bytes(b'keep')
    monkeypatch.setattr(photo.urllib.request,'urlopen',lambda *a,**k:io.BytesIO(data))
    with pytest.raises(photo.probe.ProbeError):photo.download_local(tmp_path,consent=True)
    assert list(tmp_path.iterdir())==[keep] and keep.read_bytes()==b'keep'


def test_package_contains_local_architectures_and_explicit_consent_windows_ui():
    files=package.payload()
    for name in ('retouch_local.py','retouch_vendor/detection_unet_in.py','retouch_vendor/inpainting_unet.py','retouch_vendor/gconv.py'):
        assert name in files
    ps=files['start_photo_test.ps1'].decode('utf-8-sig')
    assert 'MessageBoxDefaultButton]::Button2' in ps and '--allow-local-synthesis' in ps and '@localArgs' in ps
    assert 'retouch-skin-compare-1.0.0' in ps
    assert 'родимки' in ps and 'joint_20210926.pth' in ps


def test_local_files_flow_to_combined_from_raw_local_roi_not_slider_output(tmp_path,monkeypatch):
    import retouch_local,retouch_candidate,selection
    rgb=np.full((180,180,3),100,np.uint8);source=Image.fromarray(rgb);roi=(20,20,148,148)
    monkeypatch.setattr(selection,'approved_photo',lambda *a:(source,roi))
    alpha=np.ones((128,128),np.float32);alpha[:10]=0;alpha[40:60,50:70]=.4
    with (tmp_path/'allowance.npy').open('wb') as stream:np.save(stream,alpha,allow_pickle=False)
    fake_cuda=NS(get_device_name=lambda:'test fake CUDA',max_memory_allocated=lambda:0,max_memory_reserved=lambda:0)
    monkeypatch.setitem(sys.modules,'torch',NS(cuda=fake_cuda,__version__='mock-not-real-inference'))
    generator_inputs=[]
    def blend(crop,*a,**kwargs):
        generator_inputs.append(crop.copy())
        return np.full(crop.shape,.5,np.float32) # neutral blend
    monkeypatch.setattr(retouch_candidate,'infer_blend_map',blend)
    probability=np.zeros((128,128),np.float32);probability[45:50,55:60]=.9
    monkeypatch.setattr(retouch_local,'detect_defects',lambda *a,**k:(probability,{'network':'mock-detector'}))
    def synth(crop,holes,*a,**k):
        corrected=crop.astype(np.float32)/255;corrected[holes>0]=np.float32(200/255)
        return corrected,{'network':'mock-inpainting','model_ran':True}
    monkeypatch.setattr(retouch_local,'inpaint_defects',synth)
    args=NS(allow_local_synthesis=True,photo='photo',approved_sha='a'*64,approved_roi=list(roi),
            out=str(tmp_path),local_checkpoint='joint',models=str(tmp_path),stage='detect')
    photo.retouch('photo','weights',tmp_path,{},'a'*64,list(roi),local_mode=True)
    report={};photo.local_stage(args,report)
    assert report['detected_pixels']==25 and (tmp_path/'DEFECTS.png').is_file()
    args.stage='inpaint';report={};photo.local_stage(args,report)
    assert report['status']=='success' and all(report['checks'].values())
    report={};photo.retouch('photo','weights',tmp_path,report,'a'*64,list(roi),local_mode=True,combined=True)
    assert report['status']=='success' and all(report['checks'].values())
    assert len(generator_inputs)==2
    assert (generator_inputs[0]==100).all() and (generator_inputs[1][45:50,55:60]==200*257).all()
    # Raw local target was used for combined, NOT LOCAL_70 already multiplied by .4*.7.
    local70=np.asarray(Image.open(tmp_path/'LOCAL_70.png'))
    combined70=np.asarray(Image.open(tmp_path/'MOTHER_70.png'))
    assert np.array_equal(local70,combined70) and (combined70[45:50,55:60]==128).all()
    assert np.array_equal(np.asarray(Image.open(tmp_path/'BLEND_70.png')),rgb[20:148,20:148])
    assert source.tobytes()==rgb.tobytes()


def test_execution_success_does_not_hide_no_visible_local_effect(tmp_path,monkeypatch):
    rc,calls,out=run_main(tmp_path,monkeypatch,extra=['--allow-local-synthesis'],no_local_change=True)
    assert rc==0 and calls[-1]=='combined' and out['all_child_exits_confirmed']
    assert 'видимих змінених пікселів немає' in out['effect_notice_uk']
    assert out['quality_validated'] is False


def test_softening_pipeline_uses_cpu_final_stage_after_sequential_local_models(tmp_path,monkeypatch):
    commands=[]
    rc,calls,out=run_main(tmp_path,monkeypatch,commands=commands,extra=['--skin-softening','--allow-local-synthesis','--texture','.9','--fine-lines','.75'])
    assert rc==0 and calls==['preflight','download','download-local','parse','retouch','detect','inpaint','soften']
    assert 'combined' not in calls and out['mode']=='non_neural_skin_softening_plus_neural_defects'
    for command in commands:
        assert '--skin-softening' in command and command[command.index('--texture')+1]=='0.9'
        if command[command.index('--stage')+1]=='soften':
            assert command[command.index('--approved-sha')+1]=='a'*64 and '--approved-roi' in command
    assert out['quality_validated'] is False and out['all_child_exits_confirmed']


def test_softening_without_synthesis_never_downloads_or_runs_local_models(tmp_path,monkeypatch):
    rc,calls,out=run_main(tmp_path,monkeypatch,extra=['--skin-softening'])
    assert rc==0 and calls==['preflight','download','parse','retouch','soften']
    assert out['mode']=='non_neural_skin_softening' and out['local_synthesis_consent'] is False


def test_cpu_softening_stage_writes_visible_outputs_from_original_and_preserves_roi(tmp_path,monkeypatch):
    import selection
    rng=np.random.default_rng(19)
    rgb=rng.integers(125,165,(180,180,3),dtype=np.uint8);image=Image.fromarray(rgb);roi=(20,20,148,148)
    a=np.ones((128,128),np.float32);a[:15]=0;a[50:65,40:65]=0
    with (tmp_path/'allowance.npy').open('wb') as stream:np.save(stream,a,allow_pickle=False)
    monkeypatch.setattr(selection,'approved_photo',lambda *args:(image,roi))
    args=NS(photo='source',approved_sha='a'*64,approved_roi=list(roi),out=str(tmp_path),allow_local_synthesis=False,texture=.9,fine_lines=.75)
    report={};photo.softening_stage(args,report)
    assert report['status']=='success' and report['models_loaded'] is False and report['neural'] is False
    assert report['changed_pixels']['70']>500 and all(report['checks'].values())
    soft=np.asarray(Image.open(tmp_path/'SOFTEN_70.png'));combined=np.asarray(Image.open(tmp_path/'MOTHER_70.png'))
    assert np.array_equal(soft,combined) and np.array_equal(soft[a==0],rgb[20:148,20:148][a==0])
    full=np.asarray(Image.open(tmp_path/'FULL_70.png'))
    assert np.array_equal(full[:20],rgb[:20]) and np.array_equal(full[148:],rgb[148:])
    assert image.tobytes()==rgb.tobytes()


def test_invalid_softening_controls_stop_before_children(tmp_path,monkeypatch):
    rc,calls,out=run_main(tmp_path,monkeypatch,extra=['--skin-softening','--texture','nan'])
    assert rc==1 and calls==[] and out['error_code']=='softening_strength'


def test_softening_zero_controls_keeps_local_defects_and_applies_alpha_only_once(tmp_path,monkeypatch):
    import selection
    rgb=np.full((180,180,3),100,np.uint8);image=Image.fromarray(rgb);roi=(20,20,148,148)
    alpha=np.full((128,128),.4,np.float32);alpha[:10]=0
    local=rgb[20:148,20:148].astype(np.float32)/255;local[50:53,50:53]+=.1
    for name,array in [('allowance.npy',alpha),('local_corrected.npy',local)]:
        with (tmp_path/name).open('wb') as stream:np.save(stream,array,allow_pickle=False)
    monkeypatch.setattr(selection,'approved_photo',lambda *a:(image,roi))
    args=NS(photo='source',approved_sha='a'*64,approved_roi=list(roi),out=str(tmp_path),allow_local_synthesis=True,texture=0,fine_lines=0)
    report={};photo.softening_stage(args,report)
    out=np.asarray(Image.open(tmp_path/'MOTHER_70.png'))
    pure=np.asarray(Image.open(tmp_path/'SOFTEN_70.png'))
    assert (out[50:53,50:53]==107).all() and (pure==100).all()
    assert report['filter_ran'] is False and report['local_synthesis_applied'] is True
    assert all(report['checks'].values()) and report['models_loaded'] is False


def test_windows_launcher_escapes_ukrainian_apostrophes_and_forbids_smart_quotes():
    ps=package.payload()['start_photo_test.ps1'].decode('utf-8-sig')
    assert "Пом''якшення" in ps and "пов''язану" in ps
    assert not any(c in ps for c in '\u2018\u2019\u201c\u201d')
    assert "return @([int]$texture.Value,[int]$lines.Value,[bool]$eyeSkin.Checked)" in ps


@pytest.mark.parametrize('quote',['\u2018','\u2019','\u201c','\u201d'])
def test_package_rejects_smart_delimiters_before_overwriting_zip(tmp_path,monkeypatch,quote):
    tool=tmp_path/'tool';tool.mkdir()
    for name in ('START_PHOTO_TEST.bat','start_photo_test.ps1','photo_test.py','selection.py','README_uk.md',f'TESTING_{photo.VERSION}_uk.md'):
        (tool/name).write_bytes((package.TOOL/name).read_bytes())
    ps=tool/'start_photo_test.ps1';ps.write_bytes(ps.read_bytes()+('\n# accidentally pasted '+quote).encode())
    out=tmp_path/'package.zip';out.write_bytes(b'existing package must survive failed validation')
    monkeypatch.setattr(package,'TOOL',tool);monkeypatch.setattr(package,'OUT',out)
    with pytest.raises(ValueError,match='Smart quotes'):package.main()
    assert out.read_bytes()==b'existing package must survive failed validation'


def test_eye_refinement_is_explicit_on_cli_and_checked_in_windows_ui(tmp_path,monkeypatch):
    commands=[]
    rc,calls,out=run_main(tmp_path,monkeypatch,commands=commands,extra=['--skin-softening'])
    assert rc==0 and out['eye_skin_refinement_requested'] is False
    assert all('--refine-eye-skin' not in c for c in commands)
    commands=[]
    second=tmp_path/'second';second.mkdir()
    rc,calls,out=run_main(second,monkeypatch,commands=commands,extra=['--skin-softening','--refine-eye-skin'])
    assert rc==0 and out['eye_skin_refinement_requested'] is True
    assert all('--refine-eye-skin' in c for c in commands)
    ps=package.payload()['start_photo_test.ps1'].decode('utf-8-sig')
    assert '$eyeSkin.Checked = $true' in ps
    assert "if ($settings[2]) { $textureArgs += '--refine-eye-skin' }" in ps


def test_eye_refinement_without_skin_mode_fails_before_children(tmp_path,monkeypatch):
    rc,calls,out=run_main(tmp_path,monkeypatch,extra=['--refine-eye-skin'])
    assert rc==1 and calls==[] and out['error_code']=='eye_skin_mode'


def test_package_checks_windows_launcher_encoding_before_output(tmp_path,monkeypatch):
    tool=tmp_path/'tool';tool.mkdir()
    for name,data in package.payload().items():
        if '/' not in name:(tool/name).write_bytes(data)
    ps=tool/'start_photo_test.ps1';ps.write_bytes(ps.read_bytes()[3:])
    monkeypatch.setattr(package,'TOOL',tool)
    out=tmp_path/'package.zip';monkeypatch.setattr(package,'OUT',out)
    with pytest.raises(ValueError,match='BOM'):package.main()
    assert not out.exists()


@pytest.mark.parametrize('bad',['\u2013','\u2014','\u00a0','\u200b','\ufeff'])
def test_package_rejects_hidden_unicode_and_typographic_dashes(tmp_path,monkeypatch,bad):
    tool=tmp_path/'tool';tool.mkdir()
    for name,data in package.payload().items():
        if '/' not in name:(tool/name).write_bytes(data)
    ps=tool/'start_photo_test.ps1';ps.write_bytes(ps.read_bytes()+('\n# '+bad).encode('utf-8'))
    monkeypatch.setattr(package,'TOOL',tool)
    with pytest.raises(ValueError,match='hidden Unicode'):package.payload()


def test_child_forwards_explicit_eye_flag_to_parser_not_to_neural_adapter(tmp_path,monkeypatch):
    monkeypatch.setattr(photo,'start_parent_guard',lambda *a:None)
    monkeypatch.setattr(photo.probe,'verify_runtime',lambda *a:None)
    monkeypatch.setattr(photo.probe,'engine_is_running',lambda:False)
    monkeypatch.setattr(photo.probe,'offline',lambda:None)
    calls=[]
    def parser(*args):
        calls.append(args);args[3]['status']='success'
    monkeypatch.setattr(photo,'parsing',parser)
    args=NS(stage='parse',runtime='runtime',photo='photo',models=tmp_path,out=tmp_path,
            approved_sha='a'*64,approved_roi=[10,20,138,148],parent_pid=1,
            skin_softening=True,refine_eye_skin=True)
    report=photo.child(args)
    assert report['status']=='success' and calls[0][-2:]==(True,True)
    args.skin_softening=False
    report=photo.child(args)
    assert report['error_code']=='eye_skin_mode' and len(calls)==1


def guard_scene(strong_count=None):
    p=np.zeros((19,512,512),np.float32);p[0]=1
    def region(cls,y,x):
        p[:,y:y+20,x:x+35]=0;p[cls,y:y+20,x:x+35]=1
    p[:,40:470,55:460]=0;p[1,40:470,55:460]=1
    for cls,y,x in [(2,150,130),(3,150,330),(4,190,130),(5,190,330),(10,230,230),(12,330,200),(13,350,200)]:
        region(cls,y,x)
    if strong_count is not None:
        skin=p[1]==1;ys,xs=np.nonzero(skin)
        p[:,skin]=0;p[1,skin]=.9;p[0,skin]=.1
        ys,xs=ys[:strong_count],xs[:strong_count]
        p[:,ys,xs]=0;p[1,ys,xs]=1
    return p


def assert_rejected_parse_has_diagnostics_and_no_usable_masks(tmp_path):
    for name in ['BEFORE.png','PROTECTION.png','PARSING_LABELS.png','SKIN_CONFIDENCE.png']:
        with Image.open(tmp_path/name) as image:image.verify()
    assert not list(tmp_path.glob('*.npy'))


def test_294_strong_seed_rejection_keeps_all_guard_reports_and_pngs(tmp_path):
    report={};p=guard_scene(strong_count=294)
    with pytest.raises(photo.probe.ProbeError,match='294 / 512') as exc:
        photo.finish_parsing(Image.new('RGB',(620,740)),p,tmp_path,report,skin_softening=True)
    assert exc.value.code=='face_guard_skipped'
    assert report['guard_failure_reason']=='insufficient_confident_face_skin'
    assert report['failed_guard']=='CPU'
    for key in ['parser_guard','local_model_guard']:
        assert report[key]['reason']=='insufficient_confident_face_skin'
        assert report[key]['confident_face_skin_pixels']==294
        assert report[key]['skin_min_seed_pixels']==512
    assert report['skin_confidence_diagnostic']['all_map_pixels_at_seed_confidence']==294
    assert report['roi_native_shape']==[740,620]
    assert_rejected_parse_has_diagnostics_and_no_usable_masks(tmp_path)


def test_model_only_rejection_preserves_cpu_and_model_evidence(tmp_path,monkeypatch):
    import retouch_candidate
    alpha=np.ones((512,512),np.float32)
    guards=iter([(alpha,{'status':'candidate_only'}),
                 (np.zeros_like(alpha),{'status':'skipped','reason':'missing_frontal_features','missing_classes':[5]})])
    monkeypatch.setattr(retouch_candidate,'face_allowance',lambda *a,**k:next(guards))
    report={}
    with pytest.raises(photo.probe.ProbeError,match=r'\[5\]'):
        photo.finish_parsing(Image.new('RGB',(512,512)),guard_scene(),tmp_path,report,skin_softening=True)
    assert report['parser_guard']['status']=='candidate_only'
    assert report['local_model_guard']['missing_classes']==[5]
    assert report['failed_guard']=='face/model'
    assert_rejected_parse_has_diagnostics_and_no_usable_masks(tmp_path)


def test_legacy_intersection_rejection_does_not_leave_model_mask(tmp_path,monkeypatch):
    import retouch_candidate
    alpha=np.ones((512,512),np.float32)
    guards=iter([(alpha,{'status':'candidate_only'}),(alpha,{'status':'candidate_only'}),
                 (np.zeros_like(alpha),{'status':'skipped','reason':'empty_protected_face_skin'})])
    monkeypatch.setattr(retouch_candidate,'face_allowance',lambda *a,**k:next(guards))
    report={}
    with pytest.raises(photo.probe.ProbeError,match='empty_protected_face_skin'):
        photo.finish_parsing(Image.new('RGB',(512,512)),guard_scene(),tmp_path,report,
                             skin_softening=True,refine_eye_skin=True)
    assert report['model_intersection_guard']['status']=='skipped'
    assert report['failed_guard']=='legacy CPU/model intersection'
    assert_rejected_parse_has_diagnostics_and_no_usable_masks(tmp_path)


def test_empty_model_intersection_is_not_an_implicit_cpu_only_success(tmp_path,monkeypatch):
    import retouch_candidate
    alpha=np.zeros((512,512),np.float32);alpha[:,:256]=1
    guards=iter([(alpha,{'status':'candidate_only'}),(1-alpha,{'status':'candidate_only'})])
    monkeypatch.setattr(retouch_candidate,'face_allowance',lambda *a,**k:next(guards))
    report={}
    with pytest.raises(photo.probe.ProbeError,match='empty_model_intersection'):
        photo.finish_parsing(Image.new('RGB',(512,512)),guard_scene(),tmp_path,report,skin_softening=True)
    assert report['local_model_allowed_pixels']==0
    assert_rejected_parse_has_diagnostics_and_no_usable_masks(tmp_path)


@pytest.mark.parametrize('softening,refine',[(False,False),(True,False),(True,True)])
def test_successful_parser_finalization_keeps_original_allowances_and_pngs(tmp_path,softening,refine):
    import retouch_candidate
    p=guard_scene();image=Image.new('RGB',(512,512));report={}
    photo.finish_parsing(image,p,tmp_path,report,skin_softening=softening,refine_eye_skin=refine)
    expected,_=retouch_candidate.face_allowance(p,(512,512),include_skin_zones=softening,refine_eye_skin=refine)
    assert report['status']=='success'
    assert np.array_equal(np.load(tmp_path/'allowance.npy',allow_pickle=False),expected)
    if softening:
        face,_=retouch_candidate.face_allowance(p,(512,512))
        base,_=retouch_candidate.face_allowance(p,(512,512),include_skin_zones=True)
        assert np.array_equal(np.load(tmp_path/'model_allowance.npy',allow_pickle=False),np.minimum(face,np.minimum(base,expected)))
    else:assert not (tmp_path/'model_allowance.npy').exists()
    assert 'failed_guard' not in report
    assert set(p.name for p in tmp_path.glob('*.png'))=={'BEFORE.png','PROTECTION.png','PARSING_LABELS.png','SKIN_CONFIDENCE.png'}


def test_guard_messages_distinguish_layout_missing_features_and_generic_failure():
    message=photo.guard_failure_message({'reason':'implausible_feature_layout','layout_error':'eye_layout'},'CPU')
    assert 'eye_layout' in message and 'PROTECTION.png' in message
    assert '[4]' in photo.guard_failure_message({'reason':'missing_frontal_features','missing_classes':[4]},'face/model')
    assert 'other' in photo.guard_failure_message({'reason':'other'},'CPU')


def roi_history_report(sha,size,roi,*,seeds=853):
    return {'tool':'Retouch Photo Test','status':'success','selection_confirmed':True,
            'all_child_exits_confirmed':True,'roi':list(roi),'stages':[
                {'stage':'preflight','status':'success','child_exit_confirmed':True,
                 'selection_confirmed':True,'approved_sha256':sha,'photo_size':list(size),'approved_roi':list(roi)},
                {'stage':'parse','status':'success','child_exit_confirmed':True,'roi':list(roi),
                 'parser_guard':{'status':'candidate_only','skin_seed_confidence':.95,
                                 'skin_min_seed_pixels':512,'confident_face_skin_pixels':seeds}}]}


def history_file(root,report,name='success',mtime=1000):
    file=root/'results'/name/'RESULT.txt';file.parent.mkdir(parents=True,exist_ok=True)
    file.write_text(json.dumps(report),encoding='utf-8-sig');os.utime(file,(mtime,mtime))
    return file


def test_successful_roi_history_uses_exact_photo_and_skips_newer_failed_run(tmp_path):
    import selection
    current=tmp_path/'Retouch_Photo_Test_1.4.1';current.mkdir()
    roi=[20,30,220,330];size=[600,900];sha='a'*64
    report=roi_history_report(sha,size,roi)
    history_file(tmp_path/'Retouch_Photo_Test_1.3.1',report)
    failed=json.loads(json.dumps(report));failed['status']='error'
    failed['stages'][1]['parser_guard']['confident_face_skin_pixels']=479
    failed['stages'][1]['parser_guard']['status']='skipped'
    history_file(tmp_path/'Retouch_Photo_Test_1.4.0',failed,mtime=2000)
    assert selection.find_successful_roi(current,sha,size)==tuple(roi)
    assert selection.find_successful_roi(current,'b'*64,size) is None
    assert selection.find_successful_roi(current,sha,[601,900]) is None


@pytest.mark.parametrize('change',[
    lambda r:r.update(status='error'),
    lambda r:r.update(all_child_exits_confirmed=False),
    lambda r:r.update(selection_confirmed=False),
    lambda r:r['stages'][1].update(status='error'),
    lambda r:r['stages'][1].update(child_exit_confirmed=False),
    lambda r:r['stages'][1]['parser_guard'].update(status='skipped'),
    lambda r:r['stages'][1]['parser_guard'].update(confident_face_skin_pixels=479),
    lambda r:r['stages'][1]['parser_guard'].update(confident_face_skin_pixels=True),
    lambda r:r['stages'][1]['parser_guard'].update(skin_seed_confidence=.9),
    lambda r:r['stages'][0].update(photo_size=[601,900]),
    lambda r:r['stages'][0].update(approved_sha256='b'*64),
    lambda r:r['stages'][0].update(selection_confirmed=False),
    lambda r:r['stages'][1].update(roi=[30,30,230,330]),
    lambda r:r.update(roi=[0,0,1,1]),
    lambda r:r.update(stages=[]),
    lambda r:r.update(tool='unrelated'),
])
def test_roi_history_rejects_failed_incomplete_mismatched_records(change):
    import selection
    report=roi_history_report('a'*64,[600,900],[20,30,220,330]);change(report)
    assert selection.successful_roi_record(report,'a'*64,[600,900]) is None


def test_roi_history_handles_nested_zip_extraction_and_selects_latest_valid(tmp_path):
    import selection
    current=tmp_path/'Retouch_Photo_Test_1.4.1'/'Retouch_Photo_Test_1.4.1';current.mkdir(parents=True)
    old=tmp_path/'Retouch_Photo_Test_1.3.1'/'Retouch_Photo_Test_1.3.1'
    first=[20,30,220,330];last=[40,50,240,350]
    history_file(old,roi_history_report('a'*64,[600,900],first),'first',1000)
    history_file(old,roi_history_report('a'*64,[600,900],last),'last',2000)
    assert selection.find_successful_roi(current,'a'*64,[600,900])==tuple(last)


def test_roi_history_does_not_follow_symlinks_or_read_huge_or_malformed_json(tmp_path):
    import selection
    current=tmp_path/'Retouch_Photo_Test_1.4.1';current.mkdir()
    outside=tmp_path/'unrelated';valid=history_file(outside,roi_history_report('a'*64,[600,900],[20,30,220,330]))
    (tmp_path/'Retouch_Photo_Test_link').symlink_to(outside,target_is_directory=True)
    (current/'results').mkdir();(current/'results'/'linked_run').symlink_to(valid.parent,target_is_directory=True)
    file=current/'results'/'linked_file'/'RESULT.txt';file.parent.mkdir();file.symlink_to(valid)
    huge=current/'results'/'huge'/'RESULT.txt';huge.parent.mkdir();huge.write_bytes(b' '*262145)
    broken=current/'results'/'broken'/'RESULT.txt';broken.parent.mkdir();broken.write_text('{broken')
    assert selection.find_successful_roi(current,'a'*64,[600,900]) is None
    assert valid.read_text(encoding='utf-8-sig').startswith('{')


def test_historical_roi_is_only_a_suggestion_and_still_requires_confirmation(tmp_path,monkeypatch):
    import selection
    image_path=tmp_path/'source.png';Image.new('RGB',(600,900)).save(image_path)
    current=tmp_path/'Retouch_Photo_Test_1.4.1';current.mkdir()
    roi=[20,30,220,330]
    history_file(tmp_path/'Retouch_Photo_Test_1.3.1',roi_history_report(selection.digest(image_path),[600,900],roi))
    calls=[]
    def confirm(image,initial,reused=False):
        calls.append((initial,reused));return initial
    monkeypatch.setattr(selection,'confirm_roi',confirm)
    ticket=selection.approve_photo(image_path,history_root=current)
    assert calls==[(tuple(roi),True)]
    assert ticket['selection_confirmed'] and ticket['historical_roi_kept']
    assert ticket['initial_roi_source']=='same_photo_successful_history'
    assert str(current) not in json.dumps(ticket)
    monkeypatch.setattr(selection,'confirm_roi',lambda *a:None)
    with pytest.raises(photo.probe.ProbeError,match='скасовано'):
        selection.approve_photo(image_path,history_root=current)


def test_history_frame_can_be_changed_for_another_person(tmp_path,monkeypatch):
    import selection
    image_path=tmp_path/'source.png';Image.new('RGB',(600,900)).save(image_path)
    current=tmp_path/'Retouch_Photo_Test_1.4.1';current.mkdir()
    old=[20,30,220,330];new=[300,400,500,700]
    history_file(current,roi_history_report(selection.digest(image_path),[600,900],old))
    monkeypatch.setattr(selection,'confirm_roi',lambda *a:tuple(new))
    ticket=selection.approve_photo(image_path,history_root=current)
    assert ticket['approved_roi']==new and ticket['historical_roi_kept'] is False


def test_preflight_passes_only_installed_tool_root_for_history(tmp_path,monkeypatch):
    import selection
    monkeypatch.setattr(photo,'start_parent_guard',lambda *a:None)
    monkeypatch.setattr(photo.probe,'verify_runtime',lambda *a:None)
    monkeypatch.setattr(photo.probe,'engine_is_running',lambda:False)
    monkeypatch.setattr(photo.probe,'offline',lambda:None)
    monkeypatch.setattr(photo.probe,'checkpoint_info',lambda *a:{'checkpoint_matches_candidate':True})
    calls=[]
    def approve(path,history_root):
        calls.append(history_root);return {'approved_roi':[20,30,220,330]}
    monkeypatch.setattr(selection,'approve_photo',approve)
    report=photo.child(NS(stage='preflight',runtime=tmp_path,photo='photo',checkpoint='weights',parent_pid=1))
    assert report['status']=='success' and calls==[photo.ROOT]
