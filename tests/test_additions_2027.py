"""Additive proposals preserve all existing bytes; synthetic tests, no model accuracy."""
import base64
from io import BytesIO
from pathlib import Path
import sys
import contextlib
import types
import numpy as np
from PIL import Image
import pytest

ENGINE=Path(__file__).resolve().parents[1]/'Retouch_Studio/local_engine'
sys.path.insert(0,str(ENGINE))
from sam31_additions import build_additions
from sam31_diagnostics import SeparationDiagnostics
import sam31_worker as sam
import sam31_boxes as boxes
import people_worker as worker
from test_contact_2019 import anchor_scene


def scene():
    base=np.zeros((2,60,80),np.uint8)
    base[0,5:55,5:30]=128;base[1,10:55,35:65]=200
    general=np.maximum.reduce(base)
    general[20:25,67:72]=97
    candidates=base>0;candidates[0,20:25,67:72]=True
    return base,general,candidates


def test_additions_only_fill_unowned_pixels_with_original_soft_alpha(tmp_path,monkeypatch):
    base,g,candidates=scene();old=base.copy();original=g.copy()
    monkeypatch.chdir(tmp_path)
    result=build_additions(g,[90,12],base,candidates)
    assert len(result)==1 and result[0]['sam31_id']==90 and result[0]['added_pixels']==25
    new=worker.decode(result[0]['person']['mask'],'L')
    assert (new[20:25,67:72]==97).all()
    assert np.array_equal(new[base[0]>0],base[0][base[0]>0])
    assert not np.any((new>0)&(base[1]>0))
    assert np.array_equal(base,old) and np.array_equal(g,original)
    assert result[0]['review']['unassigned_pixels']==0 and result[0]['review']['overlap_pixels']==0
    overlay=np.asarray(Image.open(BytesIO(base64.b64decode(result[0]['overlay']))))
    assert np.count_nonzero(overlay[:,:,3])==25
    assert not list(tmp_path.iterdir())


def test_never_claim_existing_ownership_background_or_candidate_conflicts():
    base,g,candidates=scene()
    candidates[0,10:55,35:65]=True  # Would steal the other person if unioned blindly.
    candidates[0,0:3,0:3]=True  # Outside confirmed foreground.
    candidates[1,20:25,67:72]=True  # Two matched claimants: remain unresolved.
    assert build_additions(g,[90,12],base,candidates)==[]
    candidates[1,20:25,67:72]=False
    p=build_additions(g,[90,12],base,candidates)[0]
    new=worker.decode(p['person']['mask'],'L')
    assert not new[:3,:3].any() and not new[10:55,35:65].any()
    assert p['added_pixels']==25


def test_final_postcontact_postfringe_masks_not_raw_global_define_availability():
    base,g,candidates=scene()
    final=base.copy();final[1,20,67]=g[20,67]
    p=build_additions(g,[90,12],final,candidates)[0]
    new=worker.decode(p['person']['mask'],'L')
    assert p['added_pixels']==24 and new[20,67]==0
    assert np.array_equal(final[1],worker.decode(worker.png(final[1]),'L'))


def test_native_transform_and_subpixel_alpha_preserved():
    base,g,candidates=scene()
    native=np.repeat(np.repeat(base,2,axis=1),3,axis=2)
    general=np.repeat(np.repeat(g,2,axis=0),3,axis=1)
    p=build_additions(general,[90,12],native,candidates)[0]
    assert p['added_pixels']==150
    assert (worker.decode(p['person']['mask'],'L')[40:50,201:216]==97).all()


def test_invalid_candidates_or_duplicate_ids_are_refused():
    base,g,c=scene()
    with pytest.raises(ValueError):build_additions(g,[90,90],base,c)
    with pytest.raises(ValueError):build_additions(g,[90,12],base,c.astype(np.uint8))
    with pytest.raises(ValueError):build_additions(g,[90],base,c)
    c[:]=False
    assert build_additions(g,[90,12],base,c)==[]


def test_callback_only_receives_completed_matched_candidates():
    base,_,_=anchor_scene();g=np.any(base,axis=0).astype(np.uint8)*128
    received=[]
    image=Image.new('RGB',(200,180))
    audit=boxes.experiment_boxes(image,g,[8,9],base,lambda *a:([77,33],base[::-1],[.9,.9]),
                                 SeparationDiagnostics(g.shape),on_candidates=received.append)
    assert audit['matched']==2 and len(received)==1
    assert np.array_equal(received[0],base)
    received.clear();calls=[]
    def fail_second(*a):
        calls.append(1)
        if len(calls)==2:raise RuntimeError('failure')
        return [8,9],base,[.9,.9]
    audit=boxes.experiment_boxes(image,g,[8,9],base,fail_second,
                                 SeparationDiagnostics(g.shape),on_candidates=received.append)
    assert audit['status']=='failed' and not received


def test_export_proposes_but_never_applies_and_uses_stable_ids_after_sort():
    base,g,candidates=scene();rgb=np.zeros((60,80,3),np.uint8)
    ids=[90,12]
    baseline=sam.export_people(rgb,g,ids,base>0,[.9,.9])
    result=sam.export_people(rgb,g,ids,base>0,[.9,.9],candidates=candidates)
    assert result['people']==baseline['people'] and result['review']==baseline['review']
    assert result['additions'][0]['sam31_id']==90
    assert result['additions'][0]['added_pixels']>0
    # Pure proposals contain PNG masks/overlays only, never RGB/photo fields.
    assert not any(k in result['additions'][0] for k in ('rgb','jpeg','photo'))


def test_full_worker_addition_request_keeps_production_result(monkeypatch,tmp_path):
    base,_,_=anchor_scene();general=np.any(base,axis=0).astype(np.uint8)*128
    general[70:80,182:190]=97
    local=base.copy();local[0,70:80,182:190]=True
    import sam31_contact
    monkeypatch.setattr(sam31_contact,'plan_contacts',lambda *a:[])
    monkeypatch.setattr(sam,'preflight',lambda c:None)
    sentinel=object();monkeypatch.setattr(sam,'build_predictor',lambda c:sentinel)
    def infer(predictor,image,box=None):
        assert predictor is sentinel
        return [8,9],base.copy() if box is None else local.copy(),[.9,.9]
    monkeypatch.setattr(sam,'infer',infer)
    fake=types.SimpleNamespace(inference_mode=contextlib.nullcontext,autocast=lambda *a,**k:contextlib.nullcontext(),
        bfloat16='bf16',cuda=types.SimpleNamespace(reset_peak_memory_stats=lambda:None,
        synchronize=lambda:None,max_memory_allocated=lambda:42))
    monkeypatch.setitem(sys.modules,'torch',fake);monkeypatch.setenv('RS_SAM31_CHECKPOINT','fixture.pt')
    monkeypatch.chdir(tmp_path)
    payload={'op':'sam31','jpeg':worker.png(np.zeros((180,200,3),np.uint8)),'mask':worker.png(general),
             'diagnostics':True,'box_experiment':True,'addition_proposals':True}
    proposed=sam.run(payload)
    del payload['addition_proposals'];plain=sam.run(payload)
    assert proposed['people']==plain['people'] and proposed['review']==plain['review']
    assert proposed['additions'] and proposed['additions'][0]['sam31_id']==8
    assert 'additions' not in plain and not list(tmp_path.iterdir())


def test_package_contains_additive_module():
    import json,zipfile
    version=json.loads((ENGINE/'manifest.json').read_text())['version']
    with zipfile.ZipFile(ENGINE.parents[1]/f'Retouch_Studio_{version}_full.zip') as z:
        assert z.read('local_engine/sam31_additions.py')==(ENGINE/'sam31_additions.py').read_bytes()


def test_addition_controls_are_outside_collapsed_fallback_and_not_hidden_hints():
    from test_compact_ui_2011 import Structure
    ui=Structure((ENGINE/'index.html').read_text())
    for name in ('workflowAdditionInfo','workflowPreviewAddition','workflowApplyAddition','workflowUndoAddition'):
        item=ui.ids[name]
        assert 'peopleWorkflow' in item['ancestors']
        assert 'collapseBody1' not in item['ancestors']
        assert 'hint' not in item['attrs'].get('class','').split()


def test_randomized_byte_preservation_and_no_new_ownership_conflicts():
    for seed in range(20):
        rng=np.random.default_rng(seed)
        general=np.where(rng.random((23,31))<.8,rng.integers(1,256,(23,31)),0).astype(np.uint8)
        base=[np.where(rng.random(general.shape)<.12,general,0).astype(np.uint8) for _ in range(3)]
        candidates=rng.random((3,11,15))<.3
        proposals=build_additions(general,[4,9,16],base,candidates)
        for p in proposals:
            i=[4,9,16].index(p['sam31_id'])
            new=worker.decode(p['person']['mask'],'L');changed=new!=base[i]
            assert int(changed.sum())==p['added_pixels']
            assert np.array_equal(new[~changed],base[i][~changed])
            assert np.array_equal(new[changed],general[changed])
            assert all(not np.any(changed&(m>0)) for m in base)
            assert np.all(general[changed]>0)
            assert p['review']['overlap_pixels']==worker.coverage_reply(general,base)['overlap_pixels']


def test_no_proposal_can_create_an_unseeded_new_person():
    general=np.full((20,30),128,np.uint8)
    assert build_additions(general,[10],[np.zeros_like(general)],np.ones((1,20,30),bool))==[]


def test_optional_addition_export_failure_keeps_finished_baseline(monkeypatch):
    import sam31_additions
    base,g,c=scene();rgb=np.zeros((60,80,3),np.uint8)
    plain=sam.export_people(rgb,g,[90,12],base>0,[.9,.9])
    def fail(*a):raise MemoryError('PRIVATE ERROR DETAIL')
    monkeypatch.setattr(sam31_additions,'build_additions',fail)
    result=sam.export_people(rgb,g,[90,12],base>0,[.9,.9],candidates=c)
    assert result['people']==plain['people'] and result['review']==plain['review']
    assert result['additions']==[] and result['additions_error']=='export_failed'
    assert 'PRIVATE' not in str(result)
