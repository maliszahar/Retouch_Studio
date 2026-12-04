"""Same-image box experiment contracts on synthetic masks, never GPU accuracy."""
from pathlib import Path
import contextlib
import sys
import types
import numpy as np
from PIL import Image
import pytest

ENGINE=Path(__file__).resolve().parents[1]/'Retouch_Studio/local_engine'
sys.path.insert(0,str(ENGINE))
import sam31_worker as sam
import sam31_boxes as boxes
from sam31_diagnostics import SeparationDiagnostics
import people_worker as worker
from test_contact_2019 import anchor_scene


def scene():
    base,_,_=anchor_scene()
    general=np.maximum.reduce(base).astype(np.uint8)*128
    # Foreground hand-like island absent from both SAM owners.
    general[70:80,182:190]=128
    return base,general


def test_boxes_are_normalized_clipped_and_include_context():
    base,g=scene();before=base.copy()
    plans=boxes.plan_boxes(base,g)
    assert len(plans)==2
    for p in plans:
        x,y,w,h=p['box']
        assert 0<=x<x+w<=1 and 0<=y<y+h<=1
        ys,xs=np.nonzero(base[p['owner']])
        assert x*200<=xs.min() and (x+w)*200>=xs.max()+1
    assert np.array_equal(base,before)
    assert len(boxes.plan_boxes(base,np.zeros_like(g)))==0
    with pytest.raises(ValueError):boxes.plan_boxes(np.zeros((5,20,20),bool),g)


def test_box_request_uses_public_api_xywh_and_closes_session():
    calls=[];image=Image.new('RGB',(40,60));box=[.1,.2,.6,.7]
    class Predictor:
        def handle_request(self,r):
            calls.append(r)
            if r['type']=='start_session':return {'session_id':'one'}
            if r['type']=='close_session':return {}
            return {'outputs':{'out_obj_ids':[77],'out_probs':[.9],'out_binary_masks':np.ones((1,60,40),bool)}}
    ids,_,_=sam.infer(Predictor(),image,box=box)
    assert ids==[77]
    assert calls[0]['resource_path'][0] is image
    assert calls[1]['bounding_boxes']==[box] and calls[1]['bounding_box_labels']==[1]
    assert calls[1]['text']=='person' and 'points' not in calls[1]
    assert calls[-1]['type']=='close_session'


@pytest.mark.parametrize('box',[[0,0,0,1],[0,0,1.1,.5],[-.1,0,.5,.5],[0,0,float('nan'),1],[.7,0,.5,.5],[0,0,1]])
def test_invalid_box_refused_before_opening_session(box):
    class Predictor:
        def handle_request(self,r):raise AssertionError('must not open session')
    with pytest.raises(ValueError):sam.infer(Predictor(),Image.new('RGB',(20,20)),box=box)


def test_failed_box_output_always_closes_session():
    calls=[]
    class Predictor:
        def handle_request(self,r):
            calls.append(r['type'])
            if r['type']=='start_session':return {'session_id':'one'}
            if r['type']=='close_session':return {}
            raise RuntimeError('synthetic model failure')
    with pytest.raises(RuntimeError):sam.infer(Predictor(),Image.new('RGB',(20,20)),box=[0,0,1,1])
    assert calls==['start_session','add_prompt','close_session']


def test_mapping_uses_body_anchors_not_local_object_order_or_id():
    base,g=scene();local=base.copy();local[0,70:80,182:190]=True
    candidate,reason=boxes.match_box_target(base,local[::-1],[.9,.9],0)
    assert reason=='matched' and np.array_equal(candidate,local[0])
    duplicate=np.stack([local[0],local[0],local[1]])
    assert boxes.match_box_target(base,duplicate,[.99]*3,0)[0] is None
    assert boxes.match_box_target(base,np.ones_like(base),[.99,.99],0)[0] is None
    assert boxes.match_box_target(base,local,[.1,.9],0)[0] is None
    assert boxes.match_box_target(base,local[:0],[],0)==(None,'empty')
    tiny=base.copy();tiny[1]=False
    assert boxes.match_box_target(tiny,local,[.9,.9],0)==(None,'anchors')


def test_experiment_observes_only_same_image_and_never_writes_files(tmp_path,monkeypatch):
    base,g=scene();original=base.copy();image=Image.new('RGB',(200,180));calls=[]
    local=base.copy();local[0,70:80,182:190]=True
    def infer(source,box):
        assert source is image
        calls.append(box)
        return [66,33],local[::-1],[.9,.9]
    d=SeparationDiagnostics(g.shape)
    monkeypatch.chdir(tmp_path)
    report=boxes.experiment_boxes(image,g,[8,9],base,infer,d)
    assert report['matched']==report['attempted']==2 and report['failed']==0
    assert np.array_equal(base,original) and not list(tmp_path.iterdir())
    views={v['key']:v for v in d.finish([{'sam31_id':8},{'sam31_id':9}])['views']}
    assert views['boxes_new']['pixels_grid']==80
    assert 'box_frames' in views and len(calls)==2
    assert report['results'][0]['sam31_id']==8


def test_optional_experiment_failure_is_reported_and_stops_further_trials():
    base,g=scene();before=base.copy();calls=[];d=SeparationDiagnostics(g.shape)
    def fail(image,box):calls.append(box);raise RuntimeError('PRIVATE FAILURE DETAILS')
    report=boxes.experiment_boxes(Image.new('RGB',(200,180)),g,[8,9],base,fail,d)
    assert report['status']=='failed' and report['failed']==1 and len(calls)==1
    assert np.array_equal(base,before) and 'PRIVATE' not in str(report)
    assert not any(isinstance(s,tuple) and s[0]=='boxes' for s in d.stages)


def test_single_detection_skips_experiment():
    base,g=scene()
    def fail(*a):raise AssertionError('must not run')
    report=boxes.experiment_boxes(Image.new('RGB',(200,180)),g,[8],base[:1],fail,SeparationDiagnostics(g.shape))
    assert report['status']=='skipped_single' and report['attempted']==0


def test_rejected_correspondence_is_not_painted_as_a_person():
    base,g=scene();d=SeparationDiagnostics(g.shape)
    report=boxes.experiment_boxes(Image.new('RGB',(200,180)),g,[8,9],base,
                                 lambda *a:([111],np.ones((1,180,200),bool),[.99]),d)
    assert report['rejected']==2 and report['matched']==0
    views=d.finish([{'sam31_id':8},{'sam31_id':9}])['views']
    assert all(v['key']!='boxes' for v in views)
    assert sum(v['key'].startswith('box_rejected_') for v in views)==2


@pytest.mark.parametrize('failing',[False,True])
def test_whole_worker_keeps_production_masks_and_one_predictor(monkeypatch,tmp_path,failing):
    base,g=scene();loads=[];calls=[];sentinel=object()
    monkeypatch.setattr(sam,'preflight',lambda c:None)
    monkeypatch.setattr(sam,'build_predictor',lambda c:(loads.append(c) or sentinel))
    import sam31_contact
    monkeypatch.setattr(sam31_contact,'plan_contacts',lambda m,g:[])
    local=base.copy();local[0,70:80,182:190]=True
    def infer(predictor,image,box=None):
        assert predictor is sentinel
        calls.append(box)
        if box is not None and failing:raise RuntimeError('test failure')
        return [8,9],(base.copy() if box is None else local.copy()),[.9,.9]
    monkeypatch.setattr(sam,'infer',infer)
    fake=types.SimpleNamespace(inference_mode=contextlib.nullcontext,autocast=lambda *a,**k:contextlib.nullcontext(),
        bfloat16='bf16',cuda=types.SimpleNamespace(reset_peak_memory_stats=lambda:None,
        synchronize=lambda:None,max_memory_allocated=lambda:42))
    monkeypatch.setitem(sys.modules,'torch',fake)
    monkeypatch.setenv('RS_SAM31_CHECKPOINT','fixture.pt');monkeypatch.chdir(tmp_path)
    result=sam.run({'op':'sam31','jpeg':worker.png(np.zeros((180,200,3),np.uint8)),
                    'mask':worker.png(g),'diagnostics':True,'box_experiment':True})
    plain=sam.export_people(np.zeros((180,200,3),np.uint8),g,[8,9],base,[.9,.9],[],
                           {'attempted':0,'accepted':0,'rejected':0})
    for key in ('people','review','contact','composition'):assert result[key]==plain[key]
    assert loads==['fixture.pt'] and len(calls)==(2 if failing else 3)
    assert result['box_experiment']['status']==('failed' if failing else 'complete')
    assert not list(tmp_path.iterdir())


def test_current_package_contains_experiment_source():
    import json,zipfile
    version=json.loads((ENGINE/'manifest.json').read_text())['version']
    with zipfile.ZipFile(ENGINE.parents[1]/f'Retouch_Studio_{version}_full.zip') as z:
        assert z.read('local_engine/sam31_boxes.py')==(ENGINE/'sam31_boxes.py').read_bytes()
