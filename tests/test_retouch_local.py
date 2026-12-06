"""Local-stage contracts; no real checkpoint inference is implied."""
import hashlib
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import numpy as np
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'Retouch_Studio/local_engine'))
import retouch_local as local
from retouch_candidate import SRGB


def image():return np.random.default_rng(5).integers(0,256,(150,160,3),dtype=np.uint8)


def test_no_local_network_without_explicit_synthesis_consent(monkeypatch):
    monkeypatch.setattr(local,'_load',lambda *a:pytest.fail('no model without consent'))
    for infer in (lambda:local.detect_defects(image(),'none',color_profile=SRGB),
                  lambda:local.inpaint_defects(image(),np.zeros((150,160),np.float32),'none',color_profile=SRGB)):
        with pytest.raises(ValueError,match='згоди'):infer()


def test_local_gate_rejects_unknown_profile_small_and_huge_rois():
    with pytest.raises(ValueError):local.local_gate(image(),'ProPhoto',True)
    with pytest.raises(ValueError):local.local_gate(image()[:127],SRGB,True)
    with pytest.raises(ValueError):local.local_gate(np.zeros((2001,2000,3),np.uint8),SRGB,True)


def test_defect_thresholds_and_hard_allowance_are_separate_from_skin_alpha():
    p=np.array([[.1,.349,.35,.49,.5,.99]],np.float32)
    a=np.ones_like(p);a[0,5]=0;a[0,3]=.05
    h,info=local.defect_holes(p,a,max_fraction=1)
    assert np.allclose(h,[[0,0,.35,.49,1,0]])
    assert info['identity_marks_preserved'] is False
    assert info['detected_pixels']==3


def test_broad_defect_mask_fails_closed_instead_of_lowering_threshold():
    with pytest.raises(ValueError,match='надто велику'):
        local.defect_holes(np.ones((128,128),np.float32),np.ones((128,128),np.float32))
    with pytest.raises(ValueError):local.defect_holes(np.zeros((128,128),np.float32),np.zeros((128,128),np.float32))


@pytest.mark.parametrize('value',[float('nan'),float('inf'),-1,1.1])
def test_non_probability_or_invalid_allowance_never_reaches_inpainting(value):
    a=np.ones((20,20),np.float32);p=np.zeros_like(a);p[0,0]=value
    with pytest.raises(ValueError):local.defect_holes(p,a)
    with pytest.raises(ValueError):local.defect_holes(a,p)


def test_no_detected_defects_is_explicit_noop_without_loading_model(monkeypatch):
    monkeypatch.setattr(local,'_load',lambda *a:pytest.fail('no weights/model for empty holes'))
    src=image();result,info=local.inpaint_defects(src,np.zeros(src.shape[:2],np.float32),'none',color_profile=SRGB,consent=True)
    assert np.array_equal(result,src) and result is not src
    assert info['model_ran'] is False and info['reason']=='no_detected_defects'


def test_context_tiles_reassemble_native_geometry_and_only_detected_holes():
    src=np.random.default_rng(8).uniform(-1,1,(620,740,3)).astype(np.float32)
    holes=np.zeros(src.shape[:2],np.float32)
    holes[500:520,500:520]=1;holes[610:619,730:739]=.4
    result=np.empty_like(src);seen=np.zeros(holes.shape,np.uint8);positions=[]
    for y,x,tile,keep in local.tile_inputs(src,holes):
        positions.append((y,x));assert tile.shape==(576,576,3) and keep.shape==(576,576)
        # A deterministic stand-in checks partition/composition, NOT the net.
        prediction=np.full_like(tile,.25)
        comp=local.compose_local_tile(tile,keep,prediction)
        h,w=min(512,src.shape[0]-y),min(512,src.shape[1]-x)
        result[y:y+h,x:x+w]=comp[32:32+h,32:32+w]
        seen[y:y+h,x:x+w]+=1
        if y==x==0:assert not tile[:32].any() and not keep[:32].any()
    assert positions==[(0,0),(0,512),(512,0),(512,512)]
    assert (seen==1).all()
    expected=src*(1-holes[:,:,None])+holes[:,:,None]*.25
    assert np.allclose(result,expected) and np.array_equal(result[holes==0],src[holes==0])


def test_invalid_synthesized_tile_is_rejected():
    src=np.zeros((576,576,3),np.float32);keep=np.ones((576,576),np.float32)
    for pred in (src[:1],np.full_like(src,np.nan),np.full_like(src,2)):
        with pytest.raises(ValueError):local.compose_local_tile(src,keep,pred)


@pytest.mark.parametrize('kind',['detection_net','inpainting_net'])
def test_checkpoint_selects_one_network_strictly_and_handles_nonchainable_eval(tmp_path,monkeypatch,kind):
    ckpt=tmp_path/'joint.pth';ckpt.write_bytes(b'test checkpoint')
    monkeypatch.setattr(local,'LOCAL',{'size':ckpt.stat().st_size,'sha256':hashlib.sha256(ckpt.read_bytes()).hexdigest()})
    events=[];checkpoint={'detection_net':{'det':1},'inpainting_net':{'paint':2}}
    def load(path,*,map_location,weights_only):
        assert map_location=='cpu' and weights_only is True
        return checkpoint.copy()
    class Model:
        def __init__(self,**kwargs):events.append(('construct',kwargs))
        def load_state_dict(self,state,strict):
            assert strict is True and state==({'det':1} if kind=='detection_net' else {'paint':2})
            events.append(('strict',state))
        def to(self,device):assert device=='cuda';events.append(('to',device));return self
        def eval(self):events.append(('eval',));return None # actual upstream train override
    torch=NS(cuda=NS(is_available=lambda:True),load=load,set_num_threads=lambda n:None)
    monkeypatch.setitem(sys.modules,'torch',torch)
    monkeypatch.setitem(sys.modules,'retouch_vendor.detection_unet_in',NS(DetectionUNet=Model))
    monkeypatch.setitem(sys.modules,'retouch_vendor.inpainting_unet',NS(RetouchingNet=Model))
    _,model,tensors=local._load(ckpt,kind)
    assert isinstance(model,Model) and tensors==1
    assert [x[0] for x in events]==['construct','strict','to','eval']
    assert events[0][1]['init_weights'] is False


def test_empty_local_float_target_does_not_quantize_or_load_weights(monkeypatch):
    monkeypatch.setattr(local,'_load',lambda *a:pytest.fail('empty holes do not load a model'))
    src=image()
    result,info=local.inpaint_defects(src,np.zeros(src.shape[:2],np.float32),'none',color_profile=SRGB,consent=True,return_unit=True)
    assert result.dtype==np.float32 and np.array_equal(result,src.astype(np.float32)/255)
    assert info['model_ran'] is False
