"""Real native CPU composition + synthetic model boundaries, NOT Photoshop/CUDA QA."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT/'Retouch_Studio/local_engine'
sys.path.insert(0,str(ENGINE))
import retouch_worker as rw
import retouch_runtime as runtime
import people_worker as pw
import people_workflow as bridge


def scene(depth=8):
    rng=np.random.default_rng(2036)
    source=rng.integers(90,170,(128,128,3),dtype=np.uint8)
    if depth==16: source=source.astype('<u2')*257+1
    alpha=np.zeros((128,128),np.float32);alpha[20:110,20:110]=.8;alpha[45:55,35:90]=0
    return source,alpha


def payload(depth=8,mode='soft'):
    source,alpha=scene(depth)
    return dict(op='retouch_finish',mode=mode,width=128,height=128,depth=depth,
        profile='sRGB IEC61966-2.1',native=rw.pack(source),alpha=rw.pack(alpha),amount=.7),source,alpha


@pytest.mark.parametrize('depth',[8,16])
def test_real_native_softening_isolation_zero_no_quantization_roundtrip(depth):
    p,source,alpha=payload(depth);before=source.tobytes()
    result=rw.run(p)
    rendered=rw.unpack(result['rendered'],source.dtype,source.shape)
    assert rendered.dtype==source.dtype and result['changed']>0
    np.testing.assert_array_equal(rendered[alpha==0],source[alpha==0])
    assert result['outside_unchanged'] is True and source.tobytes()==before
    assert rw.unpack(result['support'],'u1',alpha.shape).max()==255
    p['amount']=0
    np.testing.assert_array_equal(rw.unpack(rw.run(p)['rendered'],source.dtype,source.shape),source)


@pytest.mark.parametrize('change',[
    {'profile':'Adobe RGB (1998)'},{'depth':32},{'depth':True},{'width':127},{'width':20000},
    {'amount':True},{'amount':-1},{'amount':float('nan')},{'mode':'fake_model'},
    {'native':'bad'}, {'alpha':'bad'},
])
def test_native_protocol_rejects_invalid_inputs(change):
    p,_,_=payload();p.update(change)
    with pytest.raises((ValueError,KeyError)): rw.run(p)


def test_finish_rejects_model_change_outside_permission():
    p,source,alpha=payload(mode='soft_local');target=source.astype(np.float32)/255;target[0,0]=1
    p['target']=rw.pack(target)
    with pytest.raises(ValueError,match='захищені'): rw.run(p)


def test_parse_caps_skin_person_and_hard_excludes_neighbour(monkeypatch):
    p,source,alpha=payload();p['op']='retouch_parse'
    cap=np.full((128,128),100,np.uint8);cap[:,:40]=0
    p['ownership']=pw.png(cap)
    monkeypatch.setattr(rw,'parse',lambda *a:(alpha.copy(),alpha.copy(),{'status':'candidate_only'}))
    result=rw.run(p);out=rw.unpack(result['alpha'],'<f4',alpha.shape)
    assert (out[:,:40]==0).all() and out.max()<=100/255+1e-6
    np.testing.assert_array_equal(out[alpha==0],alpha[alpha==0])


def test_model_stage_wiring_and_no_hidden_fallback(monkeypatch):
    import retouch_candidate as candidate
    import retouch_local as local
    monkeypatch.setenv('RS_RETOUCH_WEIGHTS',json.dumps({'generator':'GEN','local':'LOCAL'}))
    p,source,alpha=payload(mode='abpn');p['op']='retouch_blend'
    calls=[]
    def blend(rgb,checkpoint,**kw):
        np.testing.assert_array_equal(rgb,source);assert checkpoint=='GEN';assert kw['explicit_research'] is True
        calls.append('blend');return np.full(rgb.shape,.6,np.float32)
    monkeypatch.setattr(candidate,'infer_blend_map',blend)
    result=rw.run(p);target=rw.unpack(result['target'],'<f4',source.shape)
    np.testing.assert_array_equal(target[alpha==0],(source.astype(np.float32)/255)[alpha==0])
    assert calls==['blend']
    monkeypatch.setattr(candidate,'infer_blend_map',lambda *a,**kw:(_ for _ in ()).throw(RuntimeError('CUDA unavailable')))
    with pytest.raises(RuntimeError,match='CUDA unavailable'):rw.run(p)
    p['mode']='soft_local';p['op']='retouch_inpaint';p['consent']=True
    holes=np.zeros_like(alpha);holes[70,70]=1;p['holes']=rw.pack(holes)
    def inpaint(rgb,h,checkpoint,**kw):
        assert checkpoint=='LOCAL' and kw['consent'] and kw['return_unit'];calls.append('inpaint')
        return rgb.astype(np.float32)/255,{}
    monkeypatch.setattr(local,'inpaint_defects',inpaint);rw.run(p)
    holes[0,0]=1;p['holes']=rw.pack(holes)
    with pytest.raises(ValueError,match='захисну'):rw.run(p)
    assert calls==['blend','inpaint']


def test_auto_face_geometry_ownership_ambiguity_and_readonly(monkeypatch,tmp_path):
    rgb=np.full((500,500,3),140,np.uint8)
    mask=np.zeros((500,500),np.uint8);mask[60:450,100:400]=255
    skin=mask.copy();peer=np.zeros_like(mask);peer[:,300:]=255
    p=dict(mode='soft',jpeg=pw.png(rgb),mask=pw.png(mask),skin=pw.png(skin),peers=[pw.png(peer)])
    before=json.dumps(p)
    result=rw.prepare(p,detector=lambda image:[(150,150,130,130)])
    x0,y0,x1,y1=result['roi'];cap=pw.decode(result['ownership'],'L')
    expected=np.minimum(mask,skin);expected[peer>0]=0
    np.testing.assert_array_equal(cap,expected[y0:y1,x0:x1])
    assert result['source_size']==[500,500] and json.dumps(p)==before and list(tmp_path.iterdir())==[]
    for boxes in [[],[(150,150,130,130),(170,180,130,130)],[(350,150,130,130)]]:
        with pytest.raises(ValueError,match='впевнено'):rw.prepare(p,detector=lambda image:boxes)
    with pytest.raises(ValueError,match='синтез'):rw.prepare(dict(p,mode='soft_local'),detector=lambda image:[])


def test_checkpoint_config_no_installs_arbitrary_executable_or_mutation(tmp_path):
    config=tmp_path/'retouch_config.json';weights=tmp_path/'weights';weights.mkdir()
    file=weights/'resnet18.pt';file.write_bytes(b'not valid weights, path selection only')
    before=file.read_bytes()
    assert runtime.configure({'kind':'parser','path':str(file)},config)['ok']
    assert runtime.paths(config)['parser']==file and file.read_bytes()==before
    for payload in [dict(kind='python',path=sys.executable),dict(kind='parser',path='relative.pt'),dict(kind='parser',path=str(file),extra=1)]:
        with pytest.raises(ValueError):runtime.configure(payload,config)
    assert not Path(str(config)+'.tmp').exists()


def test_native_jobs_dont_require_cached_jpeg_and_real_child_waits(monkeypatch,tmp_path):
    # Actual executable child with early result; no model/CUDA claim.
    child=tmp_path/'retouch_worker.py'
    child.write_text("import sys,json,time\np=json.load(sys.stdin)\nassert 'jpeg' not in p\nprint('RS_WORKFLOW_RESULT:{}',flush=True)\ntime.sleep(.15)\n")
    import retouch_runtime
    monkeypatch.setattr(retouch_runtime,'resolve',lambda:({'python':Path(sys.executable)},{}))
    # The bridge keeps a fixed worker path. Intercept ONLY the executable script,
    # leaving real process launch/reap/lease mechanics in place.
    original=bridge.subprocess.Popen
    def popen(args,**kw):
        args=list(args);assert args[1].endswith('retouch_worker.py');args[1]=str(child)
        return original(args,**kw)
    monkeypatch.setattr(bridge.subprocess,'Popen',popen)
    began=time.monotonic()
    result=bridge.execute({'op':'retouch_finish'},timeout_seconds=5)
    assert result=={} and time.monotonic()-began>=.15
    jobs=bridge.Jobs(runner=lambda p,**kw: {})
    started=jobs.start({'op':'retouch_finish'})
    for _ in range(100):
        polled=jobs.poll(started['job_id'])
        if polled['state']!='running':break
        time.sleep(.01)
    assert polled['state']=='done'


@pytest.mark.parametrize('depth',[8,16])
def test_actual_cpu_stage_through_real_bridge_child(monkeypatch,depth):
    # Uses the real shipped worker, actual numpy/Pillow CPU computation and IPC.
    # No fake model execution; CUDA/parser remain separately untested.
    monkeypatch.setattr(runtime,'resolve',lambda:({'python':Path(sys.executable)},{}))
    p,source,_=payload(depth)
    result=bridge.execute(p,timeout_seconds=15)
    rendered=rw.unpack(result['rendered'],source.dtype,source.shape)
    expected=rw.unpack(rw.run(p)['rendered'],source.dtype,source.shape)
    np.testing.assert_array_equal(rendered,expected)
    assert result['changed']>0 and result['outside_unchanged']


def test_bridge_uses_cv_environment_only_for_geometry_no_skin_env_mutation(monkeypatch):
    calls=[]
    monkeypatch.setattr(bridge,'discover_python',lambda kind,**kw:(calls.append(kind),Path(sys.executable))[1])
    monkeypatch.setattr(runtime,'resolve',lambda:pytest.fail('geometry must not require OpenCV in the Skin Compare venv'))
    monkeypatch.setattr(runtime,'paths',lambda:{})
    # Observe routing without executing any neural model.
    class Observed(Exception):pass
    def spawn(args,**kw):
        assert args[1].endswith('retouch_worker.py')
        assert 'PYTHONPATH' not in kw['env']
        raise Observed
    monkeypatch.setattr(bridge.subprocess,'Popen',spawn)
    with pytest.raises(Observed):bridge.execute({'op':'retouch_prepare'},timeout_seconds=5)
    assert calls==['model']
