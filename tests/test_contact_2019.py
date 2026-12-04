"""2.0.19 synthetic SAM contact re-inference, not model accuracy or Photoshop."""
from pathlib import Path
import sys
import numpy as np
import pytest

ENGINE=Path(__file__).resolve().parents[1]/'Retouch_Studio/local_engine'
sys.path.insert(0,str(ENGINE))
import sam31_contact as contact
import sam31_worker as sam
import people_worker as worker


def anchor_scene():
    base=np.zeros((2,180,200),bool)
    base[0,20:160,20:100]=True;base[1,20:160,100:180]=True
    band=np.zeros((180,200),bool);band[20:160,85:115]=True
    # Local crop recovers a small maternal hand incorrectly assigned to child.
    proposed=base.copy();proposed[0,80:86,104:110]=True;proposed[1,80:86,104:110]=False
    return base,band,proposed


def test_reassign_contact_from_new_sam_prediction_not_nearest_colour_or_id():
    base,band,local=anchor_scene();original=base.copy()
    # Local SAM order is reversed: no mother=0/child=1 assumption allowed.
    proposal=contact.match_and_propose(base,band,local[::-1],[.95,.9])
    assert proposal is not None
    assert proposal['domain'].sum()==36
    assert proposal['masks'][0,80:86,104:110].all()
    assert not proposal['masks'][1,80:86,104:110].any()
    assert np.array_equal(base,original)


def test_ambiguous_crossed_or_absent_anchors_are_rejected():
    base,band,local=anchor_scene()
    assert contact.match_and_propose(base,band,np.ones_like(local),[.9,.9]) is None
    assert contact.match_and_propose(base,band,local,[.2,.9]) is None
    base[0]=False
    assert contact.match_and_propose(base,band,local,[.9,.9]) is None


def test_one_local_person_does_not_replace_two_people():
    base,band,local=anchor_scene()
    assert contact.match_and_propose(base,band,local[:1],[.99]) is None


def test_inference_id_ambiguity_is_rejected_even_with_high_object_scores():
    base,band,local=anchor_scene()
    local=np.stack([local[0],local[0],local[1]])
    assert contact.match_and_propose(base,band,local,[.99,.99,.99]) is None


def test_crop_cannot_redraw_entire_contact_or_external_body():
    base,band,local=anchor_scene()
    local[0][band]=base[1][band];local[1][band]=base[0][band]
    assert contact.match_and_propose(base,band,local,[.9,.9]) is None
    base,band,local=anchor_scene()
    local[0,30:40,25:30]=False  # outside the contact domain
    proposal=contact.match_and_propose(base,band,local,[.9,.9])
    assert proposal is not None and proposal['domain'].sum()==36
    assert not proposal['domain'][30:40,25:30].any()


def test_new_overlap_and_unknown_pixels_preserve_the_baseline():
    base,band,local=anchor_scene()
    local[:,80:86,104:110]=True
    assert contact.match_and_propose(base,band,local,[.9,.9]) is None
    local[:,80:86,104:110]=False
    assert contact.match_and_propose(base,band,local,[.9,.9]) is None
    base,band,local=anchor_scene()
    third=np.zeros_like(local[0]);third[80:86,104:110]=True
    assert contact.match_and_propose(base,band,np.concatenate([local,third[None]]),[.9,.9,.9]) is None


def test_crop_edge_never_defines_contact_seam():
    base,band,local=anchor_scene()
    band[:]=True
    assert contact.match_and_propose(base,band,local,[.9,.9]) is None  # no anchors left


def test_plan_requires_two_seeded_nearby_people_and_biref_support():
    masks=np.zeros((2,240,300),bool)
    masks[0,20:220,20:125]=True;masks[1,80:220,125:220]=True
    general=np.maximum.reduce(masks).astype(np.uint8)*255
    plans=contact.plan_contacts(masks,general)
    assert len(plans)==1 and plans[0]['pair']==(0,1)
    x0,y0,x1,y1=plans[0]['grid_box']
    assert x1-x0<300 and y1-y0<240 and plans[0]['band'].any()
    assert not contact.plan_contacts(masks[:1],general)
    assert not contact.plan_contacts(masks,np.zeros_like(general))
    masks[1]=False
    assert not contact.plan_contacts(masks,general)


def test_planner_has_two_pass_limit_and_does_not_touch_third_owner():
    masks=np.zeros((4,200,400),bool)
    for i in range(4):masks[i,20:180,i*100:(i+1)*100]=True
    plans=contact.plan_contacts(masks,np.full((200,400),255,np.uint8))
    assert len(plans)==2
    for p in plans:
        x0,y0,x1,y1=p['grid_box']
        for i in range(4):
            if i not in p['pair']:
                assert not np.any(p['band'] & masks[i,y0:y1,x0:x1])


def test_native_patch_changes_only_contact_and_preserves_union_and_third_person():
    base,band,local=anchor_scene()
    proposal=contact.match_and_propose(base,band,local[::-1],[.9,.9])
    general=np.maximum.reduce(base).astype(np.uint8)*128
    third=np.zeros_like(general,bool);third[80,104]=True
    original=base.copy()
    result,changed=contact.apply_contact_patches([*base,third],general,[{**proposal,'pair':(0,1),'box':(0,0,200,180)}])
    assert changed==35
    assert result[0][81:86,104:110].all()
    assert result[1][80,104] and not result[0][80,104]  # third ownership preserved
    assert np.array_equal(np.maximum.reduce(result),np.maximum.reduce([*base,third]))
    assert np.array_equal(base,original)
    outside=~proposal['domain']
    assert all(np.array_equal(m[outside],old[outside]) for m,old in zip(result,base))


def test_patch_respects_general_background_and_overlapping_pass_priority():
    base,band,local=anchor_scene()
    p=contact.match_and_propose(base,band,local,[.9,.9])
    general=np.full((180,200),255,np.uint8);general[80,104]=0
    first={**p,'pair':(0,1),'box':(0,0,200,180)}
    opposite={**p,'masks':base,'pair':(0,1),'box':(0,0,200,180)}
    result,count=contact.apply_contact_patches(list(base),general,[first,opposite])
    assert count==35 and result[0][81,105] and not result[1][81,105]
    assert result[1][80,104] and not result[0][80,104]  # no modification outside general


def test_ram_crop_inference_callback_only_no_photo_files(tmp_path,monkeypatch):
    masks=np.zeros((2,240,300),bool)
    masks[0,20:220,20:125]=True;masks[1,80:220,125:220]=True
    general=np.maximum.reduce(masks).astype(np.uint8)*255
    rgb=np.zeros((480,600,3),np.uint8)
    calls=[]
    def infer(image):
        calls.append(image.size)
        # One ambiguous object: safe rejection without touching baseline.
        return [9],np.ones((1,image.height,image.width),bool),[.99]
    monkeypatch.chdir(tmp_path)
    before=masks.copy()
    patches,audit=contact.refine_contacts(rgb,np.repeat(np.repeat(general,2,axis=0),2,axis=1),masks,infer)
    assert not patches and audit=={'attempted':1,'accepted':0,'rejected':1}
    assert len(calls)==1 and max(calls[0])<=1536
    assert np.array_equal(masks,before) and not list(tmp_path.iterdir())


def test_contact_inference_failure_not_silently_reported_as_success():
    masks=np.zeros((2,240,300),bool)
    masks[0,20:220,20:125]=True;masks[1,80:220,125:220]=True
    general=np.maximum.reduce(masks).astype(np.uint8)*255
    def fail(image):raise RuntimeError('synthetic CUDA failure')
    with pytest.raises(RuntimeError,match='CUDA'):
        contact.refine_contacts(np.zeros((240,300,3),np.uint8),general,masks,fail)


def test_export_applies_patch_before_composition_and_keeps_native_alpha():
    base,band,local=anchor_scene()
    p=contact.match_and_propose(base,band,local[::-1],[.9,.9])
    general=np.maximum.reduce(base).astype(np.uint8)*128
    exported=sam.export_people(np.zeros((180,200,3),np.uint8),general,[5,11],base,[.9,.9],
                               [{**p,'pair':(0,1),'box':(0,0,200,180)}],
                               {'attempted':1,'accepted':1,'rejected':0})
    people={p['sam31_id']:worker.decode(p['mask'],'L') for p in exported['people']}
    assert (people[5][80:86,104:110]==128).all()
    assert not people[11][80:86,104:110].any()
    assert exported['review']['contact_changed_pixels']==36
    assert exported['review']['contact_attempted']==exported['review']['contact_accepted']==1
    assert np.array_equal(np.maximum.reduce(list(people.values())),general)


def test_invalid_patch_coordinates_refused():
    general=np.ones((8,8),np.uint8)
    with pytest.raises(ValueError):
        contact.apply_contact_patches([general>0,general>0],general,[{'pair':(0,3),'box':(0,0,8,8)}])


def test_full_accepted_crop_pipeline_maps_native_coordinates_and_local_ids(monkeypatch,tmp_path):
    base,band,local=anchor_scene()
    general=np.repeat(np.repeat(np.maximum.reduce(base).astype(np.uint8)*160,2,axis=0),2,axis=1)
    rgb=np.zeros((360,400,3),np.uint8)
    monkeypatch.setattr(contact,'plan_contacts',lambda masks,g:[{'pair':(0,1),'grid_box':(0,0,200,180),'band':band}])
    def infer(image):
        assert image.size==(400,360)
        # Deliberately unrelated and reversed local IDs, like fresh SAM sessions.
        return [990,4],np.repeat(np.repeat(local[::-1],2,axis=1),2,axis=2),[.99,.9]
    monkeypatch.chdir(tmp_path)
    patches,audit=contact.refine_contacts(rgb,general,base,infer)
    assert audit=={'attempted':1,'accepted':1,'rejected':0}
    assert patches[0]['box']==(0,0,400,360)
    exported=sam.export_people(rgb,general,[10,20],base,[.9,.9],patches,audit)
    p={p['sam31_id']:worker.decode(p['mask'],'L') for p in exported['people']}
    assert (p[10][160:172,208:220]==160).all()
    assert not p[20][160:172,208:220].any()
    assert exported['contact']['changed_pixels']==144
    assert not list(tmp_path.iterdir())


def test_missing_detached_visible_fragment_can_be_recovered_by_local_sam_not_dilation():
    base,band,local=anchor_scene()
    # A local prediction belonging to mother is spatially separate from her
    # main baseline, but anchor matching (not connectivity) supplies the ID.
    base[:,80:86,104:110]=False
    proposal=contact.match_and_propose(base,band,local,[.9,.9])
    assert proposal is not None
    general=np.maximum.reduce(base).astype(np.uint8)*255
    general[80:86,104:110]=100
    result,n=contact.apply_contact_patches(list(base),general,[{**proposal,'pair':(0,1),'box':(0,0,200,180)}])
    assert n==36 and result[0][80:86,104:110].all() and not result[1][80:86,104:110].any()


@pytest.mark.parametrize('diagnostics',[False,True])
def test_worker_reuses_one_predictor_for_global_and_contact_pass(monkeypatch,tmp_path,diagnostics):
    import types
    import contextlib
    base,band,local=anchor_scene()
    general=np.maximum.reduce(base).astype(np.uint8)*128
    sentinel=object();loads=[];calls=[]
    monkeypatch.setattr(contact,'plan_contacts',lambda masks,g:[{'pair':(0,1),'grid_box':(0,0,200,180),'band':band}])
    monkeypatch.setattr(sam,'preflight',lambda checkpoint:None)
    monkeypatch.setattr(sam,'build_predictor',lambda checkpoint:(loads.append(checkpoint) or sentinel))
    def infer(predictor,image):
        assert predictor is sentinel
        calls.append(image.size)
        return ([3,6],base.copy(),[.9,.9]) if len(calls)==1 else ([66,33],local[::-1].copy(),[.9,.9])
    monkeypatch.setattr(sam,'infer',infer)
    monkeypatch.setenv('RS_SAM31_CHECKPOINT','fixture.pt')
    fake=types.SimpleNamespace(inference_mode=contextlib.nullcontext,autocast=lambda *a,**k:contextlib.nullcontext(),
        bfloat16='bf16',cuda=types.SimpleNamespace(reset_peak_memory_stats=lambda:None,
        synchronize=lambda:None,max_memory_allocated=lambda:42))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(sys.modules,'torch',fake)
    result=sam.run({'op':'sam31','jpeg':worker.png(np.zeros((180,200,3),np.uint8)), 'mask':worker.png(general), 'diagnostics':diagnostics})
    assert ('diagnostics' in result) == diagnostics
    if diagnostics:
        views={v['key']:v for v in result['diagnostics']['views']}
        assert views['changed']['pixels']==36
        assert views['contact_1']['reason']=='accepted'
    assert loads==['fixture.pt'] and len(calls)==2
    assert result['contact']=={'attempted':1,'accepted':1,'rejected':0,'changed_pixels':36}
    assert {p['sam31_id'] for p in result['people']}=={3,6}
    assert not list(tmp_path.iterdir())


def test_rejection_reason_is_fixed_private_safe_enum():
    base,band,local=anchor_scene();reasons=[]
    assert contact.match_and_propose(base,band,local[:1],[.9],on_reject=reasons.append) is None
    assert reasons==['object_count']
    reasons.clear()
    assert contact.match_and_propose(base,band,np.ones_like(local),[.9,.9],on_reject=reasons.append) is None
    assert reasons==['mapping']


def test_sam_pixels_outside_confirmed_general_cannot_establish_identity(monkeypatch):
    base,band,local=anchor_scene()
    monkeypatch.setattr(contact,'plan_contacts',lambda masks,g:[{'pair':(0,1),'grid_box':(0,0,200,180),'band':band}])
    # Only contact is in BiRefNet: no confirmed body anchors. Raw SAM outside it
    # must not manufacture two anchors and allow an otherwise plausible mapping.
    general=band.astype(np.uint8)*255
    patches,audit=contact.refine_contacts(np.zeros((180,200,3),np.uint8),general,base,
                                         lambda image:([0,1],local,[.9,.9]))
    assert patches==[] and audit['accepted']==0 and audit['rejected']==1
