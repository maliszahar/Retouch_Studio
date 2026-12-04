"""2.0.18 synthetic contour composition regressions; no real SAM inference."""
from pathlib import Path
import sys
import cv2
import numpy as np
import pytest

ENGINE=Path(__file__).resolve().parents[1]/'Retouch_Studio/local_engine'
sys.path.insert(0,str(ENGINE))
from mask_composition import recover_outer_fringe
import people_worker as worker
import sam31_worker as sam


def scene():
    # Long side 300 => repair radius 4, contact guard 12 grid pixels.
    general=np.zeros((240,300),np.uint8)
    general[20:220,20:125]=255
    general[80:220,125:220]=255
    general[20:220,20]=96  # BiRefNet's soft, externally visible contour.
    mother=np.zeros_like(general,bool);mother[20:220,23:125]=True
    child=np.zeros_like(general,bool);child[80:220,125:220]=True
    return general,[mother,child]


def test_restore_shoulder_fringe_from_biref_alpha_not_sam_binary():
    general,masks=scene();before=[m.copy() for m in masks];original=general.copy()
    result,audit=recover_outer_fringe(general,masks)
    assert audit['restored_pixels']==200*3
    assert np.array_equal(result[0][20:220,20:23],general[20:220,20:23])
    assert (result[0][20:220,20]==96).all()
    assert np.array_equal(general,original)
    assert all(np.array_equal(a,b) for a,b in zip(masks,before))
    assert not np.any((result[0]>0)&(result[1]>0))
    assert np.array_equal(np.maximum.reduce(result),general)


def test_contact_hand_gap_not_given_to_nearest_person():
    general,masks=scene()
    masks[0][80:220,122:125]=False  # Contact seam, including the exterior bottom.
    result,audit=recover_outer_fringe(general,masks)
    assert not result[0][80:220,122:125].any()
    assert not result[1][80:220,122:125].any()
    assert result[0][25,20]>0  # Distant shoulder restored in the same operation.
    assert worker.coverage_reply(general,result)['unassigned_pixels']>=140*3


def test_internal_missing_patch_not_filled_and_no_foreground_hallucination():
    general,masks=scene()
    masks[0][55:62,55:62]=False
    result,_=recover_outer_fringe(general,masks)
    assert not result[0][55:62,55:62].any()
    for mask in result:
        assert not mask[general==0].any()
        assert np.all(mask<=general)


def test_disconnected_unseeded_hand_is_not_attached_across_background():
    general,masks=scene()
    # Within the radius of mother's mask, but a full column of white separates it.
    general[50:65,15:19]=255
    result,_=recover_outer_fringe(general,masks)
    assert not any(mask[50:65,15:19].any() for mask in result)


def test_already_seeded_disconnected_hand_stays_with_its_owner():
    general,masks=scene()
    general[45:65,225:238]=170
    masks[0][45:65,225:238]=True
    result,_=recover_outer_fringe(general,masks)
    assert (result[0][45:65,225:238]==170).all()
    assert not result[1][45:65,225:238].any()


def test_large_missing_region_is_not_filled_wholesale():
    general,masks=scene();masks[0][20:220,23:45]=False
    result,_=recover_outer_fringe(general,masks)
    assert not result[0][30,20:35].any()
    assert worker.coverage_reply(general,result)['unassigned_pixels']>0


def test_single_detection_or_zero_does_not_claim_general_mask():
    general,masks=scene()
    for subset in ([],masks[:1]):
        result,audit=recover_outer_fringe(general,subset)
        assert audit['restored_pixels']==0
        for actual,seed in zip(result,subset):
            assert np.array_equal(actual,np.where(seed,general,0))
    # An extra detection entirely outside the general mask is not another seed.
    outside=np.zeros_like(general,bool);outside[:10,:10]=True
    result,audit=recover_outer_fringe(general,[masks[0],outside])
    assert audit['restored_pixels']==0


def test_existing_overlap_not_arbitrarily_resolved_by_order_or_score():
    general,masks=scene();masks[0][100:180,125:130]=True
    result,_=recover_outer_fringe(general,masks)
    assert all(mask[100:180,125:130].all() for mask in result)
    assert worker.coverage_reply(general,result)['overlap_pixels']==80*5
    reversed_result,_=recover_outer_fringe(general,masks[::-1])
    assert all(np.array_equal(a,b) for a,b in zip(result,reversed_result[::-1]))


def test_native_resolution_connectivity_when_analysis_erases_thin_white_gap():
    # Native long side >2048 exercises the analysis and native validation paths.
    general=np.zeros((80,4200),np.uint8)
    general[10:70,10:1000]=255;general[10:70,3000:4000]=255
    general[20:60,7:9]=255  # one-pixel background separation from main body
    masks=[np.zeros_like(general,bool),np.zeros_like(general,bool)]
    masks[0][10:70,12:1000]=True;masks[1][10:70,3000:4000]=True
    result,audit=recover_outer_fringe(general,masks)
    assert audit['analysis_side']==2048
    assert result[0][25,10]>0
    assert not result[0][20:60,7:9].any()


def test_frame_edge_foreground_and_empty_seed_no_distance_sentinel_bug():
    general=np.full((80,300),255,np.uint8)
    masks=[np.zeros_like(general,bool) for _ in range(3)]
    masks[0][:,3:90]=True;masks[1][:,210:]=True
    result,_=recover_outer_fringe(general,masks)
    assert result[0][:,:3].all() and not result[2].any()
    assert not any(m[:,120:180].any() for m in result)


@pytest.mark.parametrize('general,masks',[
    (np.zeros((8,8),float),[]),
    (np.zeros((8,8),np.uint8),[np.zeros((7,8),bool)]),
    (np.zeros((8,8),np.uint8),[np.zeros((8,8),np.uint8)]),
    (np.zeros((8,8),np.uint8),[np.zeros((8,8),bool)]*5),
])
def test_invalid_inputs_refused(general,masks):
    with pytest.raises(ValueError):recover_outer_fringe(general,masks)


def test_review_overlay_missing_red_conflict_yellow_without_photo():
    general=np.full((8,12),128,np.uint8)
    first=np.zeros_like(general);first[:,:5]=128
    other=np.zeros_like(general);other[:,4:9]=128
    review=worker.coverage_reply(general,[first,other],include_overlay=True)
    assert review['unassigned_pixels']==24 and review['overlap_pixels']==8
    overlay=worker.decode(review['overlay'],'RGBA')
    assert tuple(overlay[2,10])==(255,60,90,200)
    assert tuple(overlay[2,4])==(255,190,30,200)
    assert not overlay[2,2].any()
    assert 'mask' not in review  # Diagnostic visualization must never be a cutout.


def test_export_integration_retains_ids_scores_native_alpha_and_review():
    general,masks=scene();rgb=np.zeros((*general.shape,3),np.uint8)
    result=sam.export_people(rgb,general,[22,7],np.stack(masks),[.8,.9])
    assert result['composition']['restored_pixels']==600
    assert result['review']['restored_pixels']==600
    assert 'overlay' in result['review']
    assert {p['sam31_id'] for p in result['people']}=={22,7}
    assert all(not p['confirmed'] for p in result['people'])
    decoded=[worker.decode(p['mask'],'L') for p in result['people']]
    assert np.array_equal(np.maximum.reduce(decoded),general)


def test_randomized_invariants_native_ownership_never_changes():
    rng=np.random.default_rng(2018)
    for _ in range(8):
        general=rng.integers(0,256,(50,90),dtype=np.uint8)
        masks=[rng.random(general.shape)>.78 for _ in range(3)]
        original=[m.copy() for m in masks]
        result,_=recover_outer_fringe(general,masks)
        counts=sum(m.astype(np.uint8) for m in masks)
        for i,actual in enumerate(result):
            assert np.array_equal(actual[masks[i]],general[masks[i]])
            assert not actual[(counts>0)&~masks[i]].any()
            assert (actual<=general).all()
            assert np.array_equal(masks[i],original[i])
        assert np.array_equal(sum((r>0).astype(np.uint8) for r in result)[counts>0],
                              (counts*(general>0))[counts>0])


def test_lasso_review_update_does_not_reapply_contour_recovery(monkeypatch):
    general,masks=scene()
    # User deliberately removed a short fringe: the post-lasso path must retain it.
    deliberate=np.where(masks[0],general,0).astype(np.uint8)
    other=np.where(masks[1],general,0).astype(np.uint8)
    monkeypatch.setattr(worker,'edit',lambda rgb,mask,**kw:{**worker.mask_reply(deliberate),'cancelled':False})
    payload={'op':'edit','jpeg':worker.png(np.zeros((*general.shape,3),np.uint8)),
             'mask':worker.png(deliberate),'limit':worker.png(general),
             'other_masks':[worker.png(other)],'review_overlay':True}
    result=worker.run(payload)
    assert np.array_equal(worker.decode(result['mask'],'L'),deliberate)
    assert result['review']['unassigned_pixels']==600
    assert 'overlay' in result['review']
