"""Experimental retouch contracts; synthetic arrays, NOT model/Photoshop QA."""
from dataclasses import replace
import hashlib
from pathlib import Path
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'Retouch_Studio/local_engine'))
import retouch_core as core
import retouch_candidate as candidate


def scene(dtype=np.uint16):
    rng = np.random.default_rng(45)
    rgb = rng.integers(0,np.iinfo(dtype).max+1,size=(25,40,3),dtype=dtype)
    person = np.zeros((25,40),np.uint8); person[3:22,2:24] = 255
    person[3:22,23] = 87
    skin = person.copy(); skin[4,5:10] = 0
    safe = np.zeros_like(person); safe[2:24,1:25] = 255; safe[5:8,7:15] = 0
    other = np.zeros_like(person); other[:,24:] = 255; other[10:12,23] = 1
    roi = (1,2,26,24)
    alpha = core.effect_alpha(person,skin,safe,roi,[other])
    b = core.Basis.capture('doc-1','native-snapshot-1',7,person,skin,safe,[other],roi,'abpn:sha256','sRGB')
    return rgb, person, skin, safe, other, roi, alpha, b


@pytest.mark.parametrize('dtype',[np.uint8,np.uint16])
@pytest.mark.parametrize('amount',[0,.01,.35,.7,1])
def test_native_depth_person_neighbour_and_feature_isolation(dtype,amount):
    rgb,person,skin,safe,other,roi,alpha,b = scene(dtype)
    copies = [x.copy() for x in (rgb,person,skin,safe,other)]
    corrected = np.iinfo(dtype).max-rgb
    out = core.composite(rgb,corrected,alpha,amount)
    assert out.dtype == dtype
    assert np.array_equal(out[alpha==0],rgb[alpha==0])
    assert np.array_equal(out[other>0],rgb[other>0])
    assert np.array_equal(out[safe==0],rgb[safe==0])
    if amount == 0: assert out.tobytes() == rgb.tobytes()
    else: assert np.any(out != rgb)
    for original,copy in zip((rgb,person,skin,safe,other),copies):
        assert original.tobytes() == copy.tobytes()


def test_soft_person_alpha_is_not_squared_or_expanded():
    _,person,_,_,other,_,alpha,_ = scene()
    assert alpha[9,23] == pytest.approx(87/255)
    assert not alpha[other>0].any()
    assert (alpha <= person.astype(np.float32)/255).all()


@pytest.mark.parametrize('dtype',[np.uint8,np.uint16])
def test_neutral_blend_is_exact_noop_at_native_depth(dtype):
    rgb,*_ = scene(dtype)
    neutral = np.full(rgb.shape,.5,np.float32)
    assert core.blend_rgb(rgb,neutral).tobytes() == rgb.tobytes()


def test_16bit_source_not_quantized_to_8bits_and_formula_known_value():
    rgb = np.array([[[10001,30003,60007]]],np.uint16)
    blend = core.blend_rgb(rgb,np.ones(rgb.shape,np.float32))
    expected = np.rint((2*(rgb.astype(float)/65535)-(rgb.astype(float)/65535)**2)*65535).astype(np.uint16)
    assert np.array_equal(blend,expected)
    assert (blend % 257 != 0).any()
    assert core.blend_rgb(np.array([[[0,65535,65535]]],np.uint16),np.zeros((1,1,3),np.float32)).tolist()==[[[0,65535,65535]]]


def test_cache_slider_uses_immutable_original_survives_model_absence():
    rgb,_,_,_,_,roi,alpha,b = scene()
    x0,y0,x1,y1 = roi
    target = (65535-rgb[y0:y1,x0:x1]).copy()
    cached = core.FaceResult(b,rgb,target,alpha)
    full = cached.render_roi(b,1)
    half = cached.render_roi(b,.5)
    assert np.array_equal(half,core.composite(rgb[y0:y1,x0:x1],target,alpha[y0:y1,x0:x1],.5))
    assert cached.render_roi(b,0).tobytes()==rgb[y0:y1,x0:x1].tobytes()
    assert np.array_equal(cached.render_roi(b,1),full)
    # Mutating callers' inputs/output cannot poison future strength changes.
    rgb[:]=0; target[:]=0; alpha[:]=0; half[:]=0
    assert np.array_equal(cached.render_roi(b,1),full)
    with pytest.raises(ValueError): cached._original.setflags(write=True)


@pytest.mark.parametrize('field,value',[
    ('document','doc-2'),('source_revision','new-source'),('person_id',8),('person_mask','changed'),
    ('skin_mask','new-skin'),('protection','new-face'),('neighbours',('new-owner',)),
    ('roi',(0,0,10,10)),('model','retouchformer'),('profile','ProPhoto'),('algorithm','v2')])
def test_every_relevant_basis_change_rejects_stale_results(field,value):
    rgb,_,_,_,_,roi,alpha,b = scene()
    x0,y0,x1,y1=roi
    result = core.FaceResult(b,rgb,rgb[y0:y1,x0:x1],alpha)
    with pytest.raises(ValueError,match='Застарілий'):
        result.render_roi(replace(b,**{field:value}),.4)


@pytest.mark.parametrize('amount',[-1,1.001,float('nan'),float('inf'),None,'0.5',True])
def test_invalid_strength_cannot_silently_become_full_strength(amount):
    rgb,*_,alpha,b=scene()
    with pytest.raises(ValueError):core.composite(rgb,rgb,alpha,amount)


@pytest.mark.parametrize('rgb',[
    np.zeros((2,3,4),np.uint8), np.zeros((2,3,3),np.float32),
    np.zeros((0,3,3),np.uint8), np.zeros((2,3),np.uint16)])
def test_rejects_unsupported_rgb_instead_of_lossy_conversion(rgb):
    with pytest.raises(ValueError):core.blend_rgb(rgb,np.zeros_like(rgb))


def test_invalid_masks_and_misaligned_geometry_fail_closed():
    rgb,person,skin,safe,other,roi,alpha,b = scene()
    with pytest.raises(ValueError): core.effect_alpha(person,skin[:-1],safe,roi)
    with pytest.raises(ValueError): core.effect_alpha(person,skin,safe,(-1,0,25,25))
    with pytest.raises(ValueError): core.effect_alpha(person,skin,safe,roi,[other.astype(np.int32)])
    alpha[0,0]=.1
    with pytest.raises(ValueError,match='виходить'):
        core.FaceResult(b,rgb,rgb[2:24,1:26],alpha)
    alpha[0,0]=np.nan
    with pytest.raises(ValueError):core.composite(rgb,rgb,alpha,.5)


def test_digests_include_dtype_geometry_and_content():
    values=np.arange(6,dtype=np.uint8)
    assert len({core.fingerprint(values),core.fingerprint(values.reshape(2,3)),
                core.fingerprint(values.astype(np.uint16)),core.fingerprint(values+1)})==4


def test_checkpoint_verification_rejects_lfs_pointer_corruption_and_links(tmp_path):
    f=tmp_path/'weights'; f.write_bytes(b'test-weights')
    spec={'size':12,'sha256':hashlib.sha256(f.read_bytes()).hexdigest()}
    assert candidate.verified_file(f,spec)==f
    f.write_bytes(b'bad!-weights')
    with pytest.raises(ValueError,match='SHA-256'):candidate.verified_file(f,spec)
    f.write_bytes(b'version https://git-lfs.github.com/spec/v1')
    with pytest.raises(ValueError,match='LFS'):candidate.verified_file(f,candidate.GENERATOR)
    link=tmp_path/'link';link.symlink_to(f)
    with pytest.raises(ValueError):candidate.verified_file(link,{'size':f.stat().st_size,'sha256':'x'})


def test_neural_candidate_is_not_enabled_and_no_filter_fallback(tmp_path):
    rgb=np.zeros((128,128,3),np.uint16)
    with pytest.raises(RuntimeError,match='Виробничий'):candidate.infer_blend_map(rgb,tmp_path/'none',color_profile=candidate.SRGB)
    with pytest.raises(ValueError,match='sRGB'):candidate.infer_blend_map(rgb,tmp_path/'none',color_profile='ProPhoto',explicit_research=True)
    with pytest.raises(ValueError,match='мале'):candidate.infer_blend_map(rgb[:127],tmp_path/'none',color_profile=candidate.SRGB,explicit_research=True)


def probabilities():
    p=np.zeros((19,512,512),np.float32); p[0]=1
    def region(label,ys,xs):
        p[:,ys,xs]=0;p[label,ys,xs]=1
    region(1,slice(40,470),slice(55,460))
    for label,y,x in [(2,150,130),(3,150,330),(4,190,130),(5,190,330),(10,230,230),(12,330,200),(13,350,200)]:
        region(label,slice(y,y+20),slice(x,x+35))
    return p


def test_face_protection_excludes_features_background_uncertainty_without_expansion():
    p=probabilities()
    # Low posterior skin is NOT accepted just because skin wins argmax.
    p[:,260:280,100:130]=0;p[1,260:280,100:130]=.45;p[0,260:280,100:130]=.3;p[17,260:280,100:130]=.25
    a,info=candidate.face_allowance(p,(512,512))
    assert info['status']=='candidate_only'
    assert info['beard_moles_freckles_tattoos_protected'] is False
    assert a.max()>0 and a.min()==0
    assert not a[p.argmax(axis=0)!=1].any()
    assert not a[260:280,100:130].any()
    assert not a[186:214,126:169].any() # eye + safety margin
    assert (a>0).sum() < ((p.argmax(axis=0)==1)&(p.max(axis=0)>=.95)).sum()


def test_unreliable_profile_face_is_explicit_skip_not_full_face_fallback():
    p=probabilities();p[0,p[4]>0]=1;p[4]=0
    a,info=candidate.face_allowance(p,(640,480))
    assert not a.any() and info['status']=='skipped' and 4 in info['missing_classes']


def test_parser_rejects_nan_non_probability_and_unsupported_shape():
    p=probabilities();p[0,0,0]=np.nan
    with pytest.raises(ValueError):candidate.face_allowance(p,(512,512))
    p=probabilities();p[:,0,0]=0
    with pytest.raises(ValueError):candidate.face_allowance(p,(512,512))
    with pytest.raises(ValueError):candidate.face_allowance(probabilities(),(50,50))


def test_vendor_has_notice_no_model_download_or_unsafe_pickle():
    engine=ROOT/'Retouch_Studio/local_engine'
    src=(engine/'retouch_candidate.py').read_text()
    vendor=(engine/'retouch_vendor/unet.py').read_text()
    assert 'weights_only=True' in src and 'strict=True' in src
    assert 'd5e038e15ac9166ba23091c07265b165b8b5543e' in vendor
    assert 'Apache License' in (engine/'retouch_vendor/LICENSE_ModelScope.txt').read_text()
    assert 'from .weights_init' not in vendor
    assert 'requests.' not in src and 'urllib' not in src


def test_weak_feature_posteriors_do_not_disable_protection_or_allow_low_confidence_skin():
    p=probabilities()
    for label in (2,3,5):
        mask=p[label]>0
        p[:,mask]=0;p[label,mask]=.6;p[0,mask]=.4
    # Weak skin wins argmax but must still receive no effect.
    p[:,260:280,100:130]=0;p[1,260:280,100:130]=.45;p[0,260:280,100:130]=.3;p[17,260:280,100:130]=.25
    a,info=candidate.face_allowance(p,(512,512))
    assert info['status']=='candidate_only' and a.any()
    assert info['skin_seed_confidence']==.95
    assert info['skin_zero_at_or_below']==.5
    assert info['feature_stats']['2']['pixels_at_090']==0
    assert info['feature_stats']['5']['component_pixels']>=8
    assert not a[260:280,100:130].any()
    for label in (2,3,4,5,10,12,13):
        assert not a[p.argmax(axis=0)==label].any()
    # Hard feature margins remain independent of the skin confidence weight.
    assert not a[144:176,124:171].any()


def test_impossible_two_eye_layout_is_explicit_skip():
    p=probabilities();old=p[5]>0;p[:,old]=0;p[1,old]=1
    p[:,190:210,148:161]=0;p[5,190:210,148:161]=1
    a,info=candidate.face_allowance(p,(512,512))
    assert info['status']=='skipped' and info['reason']=='implausible_feature_layout' and not a.any()


def test_mouth_above_eyes_is_explicit_skip():
    p=probabilities()
    for label,y in ((12,70),(13,95)):
        old=p[label]>0;p[:,old]=0;p[1,old]=1
        p[:,y:y+20,200:235]=0;p[label,y:y+20,200:235]=1
    a,info=candidate.face_allowance(p,(512,512))
    assert not a.any() and info['reason']=='implausible_feature_layout'


def test_disconnected_feature_speckles_are_not_treated_as_an_eye():
    p=probabilities();old=p[5]>0;p[:,old]=0;p[1,old]=1
    for x in range(330,354,3):
        p[:,195,x]=0;p[5,195,x]=1
    a,info=candidate.face_allowance(p,(512,512))
    assert not a.any() and 5 in info['missing_classes']
    assert info['feature_stats']['5']['argmax_pixels']==8
    assert info['feature_stats']['5']['component_pixels']==1


def test_whole_feature_box_excludes_confident_skin_holes_inside_an_eye():
    p=probabilities();old=p[4]>0;p[:,old]=0;p[1,old]=1
    p[:,170:230,110:180]=0;p[4,170:230,110:180]=1
    p[:,185:215,130:160]=0;p[1,185:215,130:160]=1
    a,info=candidate.face_allowance(p,(512,512))
    assert info['status']=='candidate_only'
    assert not a[185:215,130:160].any() # even though p(skin)==1 inside the hole


def test_native_projection_does_not_put_effect_into_semantic_features():
    from PIL import Image
    p=probabilities()
    for label in (2,3,5):
        mask=p[label]>0;p[:,mask]=0;p[label,mask]=.6;p[0,mask]=.4
    a,info=candidate.face_allowance(p,(740,620))
    native=np.asarray(Image.fromarray(p.argmax(axis=0).astype(np.uint8)).resize((620,740),Image.Resampling.NEAREST))
    assert info['status']=='candidate_only' and a.any()
    assert not a[native!=1].any()


@pytest.mark.parametrize('label',[2,3,4,5,10,12,13])
def test_every_required_feature_still_fails_closed_when_absent(label):
    p=probabilities();mask=p[label]>0;p[:,mask]=0;p[1,mask]=1
    a,info=candidate.face_allowance(p,(512,512))
    assert not a.any() and info['reason']=='missing_frontal_features'
    assert label in info['missing_classes']


def test_semantic_presence_does_not_replace_confident_skin_requirement():
    p=probabilities();mask=p[1]>0;p[:,mask]=0;p[1,mask]=.94;p[0,mask]=.06
    a,info=candidate.face_allowance(p,(512,512))
    assert not a.any() and info['reason']=='insufficient_confident_face_skin'


def test_sparse_strong_seeds_do_not_erase_coherent_face_skin():
    from PIL import Image,ImageFilter
    p=probabilities();skin=p[1]>0
    p[:,skin]=0;p[1,skin]=.8;p[0,skin]=.2
    # Sparse strong islands surrounded by moderately confident skin. The old
    # binary .95 threshold + 9x9 erosion becomes entirely empty here.
    yy,xx=np.indices((512,512));seeds=skin&(yy%8==0)&(xx%8==0)
    p[:,seeds]=0;p[1,seeds]=.98;p[0,seeds]=.02
    old=Image.fromarray(((p[1]>=.95)&skin).astype(np.uint8)*255).filter(ImageFilter.MinFilter(9))
    assert not np.asarray(old).any() and seeds.sum()>=512
    a,info=candidate.face_allowance(p,(512,512))
    assert info['status']=='candidate_only'
    assert np.count_nonzero(a)>.6*np.count_nonzero(skin)
    assert not a[~skin].any()
    assert 0<a[270,300]<1


def test_skin_confidence_weight_attenuates_without_opening_low_confidence_holes():
    p=probabilities()
    for value,y in ((.45,240),(.5,275),(.7,310),(.9,390)):
        p[:,y:y+20,70:100]=0;p[1,y:y+20,70:100]=value
        p[0,y:y+20,70:100]=(1-value)*.55;p[17,y:y+20,70:100]=(1-value)*.45
    a,info=candidate.face_allowance(p,(512,512))
    assert info['status']=='candidate_only'
    assert not a[240:260,70:100].any() and not a[275:295,70:100].any()
    assert 0<a[320,85]<a[400,85]<a[450,85]<=1
    assert a[320,85]==pytest.approx(((.7-.5)/.45)**2*(3-2*((.7-.5)/.45)),abs=1e-5)


def test_strong_seeds_on_disconnected_skin_cannot_authorize_main_face():
    p=probabilities();skin=p[1]>0;p[:,skin]=0;p[1,skin]=.8;p[0,skin]=.2
    p[:,0:25,0:25]=0;p[1,0:25,0:25]=1 # separate strong island outside face
    a,info=candidate.face_allowance(p,(512,512))
    assert not a.any() and info['reason']=='insufficient_confident_face_skin'
    assert info['confident_face_skin_pixels']==0


def test_disconnected_skin_island_remains_excluded_even_with_valid_face():
    p=probabilities();p[:,0:25,0:25]=0;p[1,0:25,0:25]=1
    a,info=candidate.face_allowance(p,(512,512))
    assert a.any() and not a[0:25,0:25].any()
    assert info['semantic_face_skin_pixels']>info['main_face_skin_pixels']


def test_resized_weight_keeps_low_confidence_hole_at_zero():
    from PIL import Image
    p=probabilities();p[:,260:280,100:130]=0
    p[1,260:280,100:130]=.45;p[0,260:280,100:130]=.3;p[17,260:280,100:130]=.25
    a,info=candidate.face_allowance(p,(740,620))
    low=np.asarray(Image.fromarray((p[1]<=.5).astype(np.uint8)).resize((620,740),Image.Resampling.NEAREST))>0
    assert info['status']=='candidate_only' and a.any()
    assert not a[low].any()


def test_contour_protection_keeps_cheek_skin_in_former_eye_box_corners():
    p=probabilities();old=p[4]>0;p[:,old]=0;p[1,old]=1
    y,x=np.indices((512,512));eye=((x-147)/50)**2+((y-200)/25)**2<=1
    p[:,eye]=0;p[4,eye]=1
    a,info=candidate.face_allowance(p,(512,512))
    assert info['status']=='candidate_only'
    assert info['protection_shape']=='hole_filled_semantic_contours_disk_margin'
    assert a[175,97]>.1 # inside old eye BOX, well outside actual eye + round margin
    assert not a[eye].any() and not a[200,94:202].any()
    assert 'protected_box_margin_512' not in info


def test_contour_hole_fill_protects_enclosed_holes_but_not_open_concavities():
    ring=np.zeros((25,25),bool);ring[5:20,5:20]=True;ring[8:17,8:17]=False
    filled=candidate.fill_mask_holes(ring)
    assert filled[12,12] and not filled[3,3]
    ring[5:9,11:14]=False # open channel to the background
    opened=candidate.fill_mask_holes(ring)
    assert not opened[12,12] and np.array_equal(opened,ring)


def test_disk_margin_is_round_not_an_axis_aligned_square():
    mask=np.zeros((15,15),bool);mask[7,7]=True
    grown=candidate.disk_dilate(mask,3)
    assert grown[7,10] and grown[9,9] and not grown[10,10]
    assert grown.sum()==29 and np.array_equal(candidate.disk_dilate(mask,0),mask)


def test_single_final_quantization_retains_real_correction_lost_by_early_uint8():
    original=np.full((8,9,3),100,np.uint8)
    target=np.full(original.shape,101.49/255,np.float64)
    alpha=np.full(original.shape[:2],.7,np.float32)
    early=np.rint(target*255).astype(np.uint8)
    assert np.array_equal(core.composite(original,early,alpha,.7),original)
    result=core.composite_unit(original,target,alpha,.7)
    assert (result==101).all()


@pytest.mark.parametrize('dtype',[np.uint8,np.uint16])
def test_float_composition_keeps_zero_strength_and_outside_alpha_bitwise(dtype):
    original=np.random.default_rng(6).integers(0,np.iinfo(dtype).max+1,(17,23,3),dtype=dtype)
    target=1-original.astype(np.float64)/np.iinfo(dtype).max
    alpha=np.ones(original.shape[:2],np.float32);alpha[:8]=0
    assert core.composite_unit(original,target,alpha,0).tobytes()==original.tobytes()
    result=core.composite_unit(original,target,alpha,.7)
    assert result.dtype==dtype and np.array_equal(result[:8],original[:8])
    assert (result[8:]!=original[8:]).any()


def test_float_blend_does_not_round_before_strength_or_alpha():
    source=np.full((8,9,3),100/255,np.float64)
    field=np.full(source.shape,.51225,np.float32)
    corrected=core.blend_unit(source,field)
    assert corrected.dtype==np.float64 and not np.array_equal(corrected*255,np.rint(corrected*255))
    neutral=core.blend_unit(source,np.full(source.shape,.5,np.float32))
    assert np.array_equal(source,neutral)


@pytest.mark.parametrize('bad',[float('nan'),-0.01,1.1])
def test_float_target_validation_never_leaks_invalid_pixels(bad):
    original=np.full((5,7,3),100,np.uint8);target=np.full(original.shape,.5,np.float32);target[0,0,0]=bad
    with pytest.raises(ValueError):core.composite_unit(original,target,np.ones((5,7),np.float32),.7)
    with pytest.raises(ValueError):core.blend_unit(target,np.full(target.shape,.5,np.float32))


def test_final_quantization_also_avoids_amplifying_early_roundup():
    original=np.full((8,9,3),100,np.uint8)
    target=np.full(original.shape,100.51/255,np.float64)
    alpha=np.full(original.shape[:2],.9,np.float32)
    early=np.rint(target*255).astype(np.uint8)
    assert (core.composite(original,early,alpha,.9)==101).all()
    assert np.array_equal(core.composite_unit(original,target,alpha,.9),original)


def test_explicit_skin_zone_mode_covers_nose_connected_neck_not_eyes_or_background():
    p=probabilities()
    p[:,470:512,150:350]=0;p[14,470:512,150:350]=1
    p[:,485:490,220:260]=0;p[15,485:490,220:260]=1 # necklace: not skin
    old,_=candidate.face_allowance(p,(512,512))
    a,info=candidate.face_allowance(p,(512,512),include_skin_zones=True)
    assert info['status']=='candidate_only' and info['skin_zone_classes']==[1,7,8,10,14]
    assert a[240,245]>0 and old[240,245]==0 # nose is skin in this explicit mode
    assert a[480,180]>0 and not old[470:].any()
    assert not a[np.isin(p.argmax(0),[2,3,4,5,6,9,11,12,13,15,17])].any()
    assert not a[485:490,220:260].any()


def test_skin_zone_mode_does_not_authorize_disconnected_neck_or_missing_features():
    p=probabilities();p[:,0:25,0:25]=0;p[14,0:25,0:25]=1
    a,info=candidate.face_allowance(p,(512,512),include_skin_zones=True)
    assert a.any() and not a[:25,:25].any()
    absent=p[4]>0;p[:,absent]=0;p[1,absent]=1
    a,info=candidate.face_allowance(p,(512,512),include_skin_zones=True)
    assert not a.any() and 4 in info['missing_classes']


def test_opt_in_eye_skin_refinement_recovers_only_high_confidence_under_eye_skin():
    p=probabilities()
    baseline,_=candidate.face_allowance(p,(512,512),include_skin_zones=True)
    refined,info=candidate.face_allowance(p,(512,512),include_skin_zones=True,refine_eye_skin=True)
    assert info['eye_refinement_experimental'] is True
    assert info['eye_core_margin_512']==6 and info['eye_extension_pixels_512']>0
    assert (refined>=baseline).all()
    labels=p.argmax(0)
    protected=candidate.disk_dilate(candidate.fill_mask_holes(np.isin(labels,[2,3,4,5,6,9,11,12,13,15])),6)
    assert not refined[protected].any()
    added=(refined>0)&(baseline==0)
    band=np.zeros((512,512),bool);yy=np.arange(512)[:,None]
    for cls in [4,5]:
        comp,eye=candidate.largest_component(labels==cls,return_mask=True)
        band|=candidate.disk_dilate(eye,18)&(yy>=comp['box'][3])
    assert added.any() and not added[~band].any()
    assert not refined[labels!=1][~np.isin(labels[labels!=1],[7,8,10,14])].any()
    assert np.array_equal(refined[:50],baseline[:50])


def test_eye_refinement_requires_explicit_skin_mode_and_still_fails_closed():
    p=probabilities()
    with pytest.raises(ValueError):candidate.face_allowance(p,(512,512),refine_eye_skin=True)
    p[:,p.argmax(0)==4]=0;p[0,p.sum(0)==0]=1
    a,info=candidate.face_allowance(p,(512,512),include_skin_zones=True,refine_eye_skin=True)
    assert info['status']=='skipped' and not a.any()


def test_eye_refinement_cannot_reopen_low_confidence_skin_or_outer_outline():
    p=probabilities();labels=p.argmax(0)
    for cls in [4,5]:
        comp,eye=candidate.largest_component(labels==cls,return_mask=True)
        region=candidate.disk_dilate(eye,18)&(np.arange(512)[:,None]>=comp['box'][3])&(labels==1)
        p[:,region]=0;p[1,region]=.7;p[0,region]=.3
    baseline,_=candidate.face_allowance(p,(512,512),include_skin_zones=True)
    a,info=candidate.face_allowance(p,(512,512),include_skin_zones=True,refine_eye_skin=True)
    assert info['eye_extension_pixels_512']==0 and np.array_equal(a,baseline)


def test_refining_cpu_eye_skin_does_not_expand_neural_model_allowance():
    p=probabilities()
    neural,_=candidate.face_allowance(p,(512,512))
    cpu_old,_=candidate.face_allowance(p,(512,512),include_skin_zones=True)
    cpu_new,_=candidate.face_allowance(p,(512,512),include_skin_zones=True,refine_eye_skin=True)
    assert np.array_equal(np.minimum(neural,cpu_old),np.minimum(neural,cpu_new))


def test_eye_brow_envelope_closes_shifted_brow_lid_skin_gap_not_whole_rectangle():
    from PIL import Image, ImageFilter
    p=probabilities()
    # Shift brows towards the nose/edge independently of the eye contour.
    for cls in (2,3):
        old=p.argmax(0)==cls;p[:,old]=0;p[1,old]=1
    for cls,x in [(2,95),(3,295)]:
        p[:,145:165,x:x+35]=0;p[cls,145:165,x:x+35]=1
    labels=p.argmax(0)
    upper,band,info=candidate.periocular_regions(labels)
    a,guard=candidate.face_allowance(p,(512,512),include_skin_zones=True)
    old_safe=(labels==1)&~candidate.disk_dilate(candidate.fill_mask_holes(np.isin(labels,[2,3,4,5,6,9,11,12,13,15])),6)
    old_eroded=np.asarray(Image.fromarray(old_safe.astype(np.uint8)*255).filter(ImageFilter.MinFilter(9)))>0
    dangerous_old_skin=old_eroded&upper
    assert dangerous_old_skin.any() and not a[dangerous_old_skin].any()
    assert guard['hard_features_zero_at_native'] is True
    # A slanted envelope does not remove the entire eye/brow bounding rectangle.
    assert upper[175,135] and not upper[145,160]
    assert info['upper_lid_protection']=='paired_eye_brow_convex_envelope'


def test_under_eye_band_tracks_curved_contour_instead_of_box_bottom():
    p=probabilities();labels=p.argmax(0)
    eye=labels==4;p[:,eye]=0;p[1,eye]=1
    yy,xx=np.indices((512,512))
    ellipse=((xx-148)/24)**2+((yy-200)/14)**2<=1
    p[:,ellipse]=0;p[4,ellipse]=1
    labels=p.argmax(0)
    upper,band,info=candidate.periocular_regions(labels)
    comp,eye=candidate.largest_component(labels==4,return_mask=True)
    curved_corners=band&(yy<comp['box'][3])&~candidate.disk_dilate(eye,6)
    assert curved_corners.any()
    old,_=candidate.face_allowance(p,(512,512),include_skin_zones=True)
    new,guard=candidate.face_allowance(p,(512,512),include_skin_zones=True,refine_eye_skin=True)
    assert (new[curved_corners]>old[curved_corners]).any()
    assert guard['hard_features_zero_at_native'] is True
    assert not new[candidate.disk_dilate(upper,6)].any()


@pytest.mark.parametrize('shape',[(512,512),(901,809),(128,256),(740,620)])
@pytest.mark.parametrize('refine',[False,True])
def test_native_projection_never_opens_eye_brow_envelope_or_other_hard_features(shape,refine):
    from PIL import Image
    p=probabilities();labels=p.argmax(0)
    upper,_,_=candidate.periocular_regions(labels)
    all_features=candidate.disk_dilate(candidate.fill_mask_holes(np.isin(labels,[2,3,4,5,6,9,11,12,13,15]))|upper,6)
    native=np.asarray(Image.fromarray(all_features.astype(np.uint8)).resize((shape[1],shape[0]),Image.Resampling.NEAREST))>0
    a,info=candidate.face_allowance(p,shape,include_skin_zones=True,refine_eye_skin=refine)
    assert info['status']=='candidate_only' and info['hard_features_zero_at_native'] is True
    assert not a[native].any()


@pytest.mark.parametrize('bad',[np.full((512,512),-1,np.int16),np.zeros((256,512),np.uint8),np.zeros((512,512),np.float32)])
def test_periocular_geometry_rejects_invalid_labels(bad):
    with pytest.raises(ValueError):candidate.periocular_regions(bad)


def test_degenerate_eye_brow_envelope_is_a_skip_not_an_unexpected_exception():
    p=probabilities()
    for cls in [2,3,4,5]:
        old=p.argmax(0)==cls;p[:,old]=0;p[1,old]=1
    for cls,x in [(2,110),(3,310),(4,140),(5,340)]:
        p[:,190,x:x+10]=0;p[cls,190,x:x+10]=1
    a,info=candidate.face_allowance(p,(512,512),include_skin_zones=True)
    assert not a.any() and info['status']=='skipped'
    assert info['reason']=='invalid_periocular_geometry'
