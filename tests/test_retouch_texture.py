"""Deterministic skin-softening invariants; NOT neural/Photoshop validation."""
from pathlib import Path
import sys

import numpy as np
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'Retouch_Studio/local_engine'))
from retouch_texture import soften_skin
from retouch_core import composite_unit


def scene(dtype=np.uint8):
    rng=np.random.default_rng(37);y,x=np.indices((128,128))
    gray=.6+.025*np.sin(x*1.8)+rng.normal(0,.012,(128,128))
    gray-=.045*np.exp(-((y-63)/1.6)**2)
    rgb=np.clip(np.stack([gray+.08,gray,gray-.06],2),0,1)
    rgb=np.rint(rgb*np.iinfo(dtype).max).astype(dtype)
    a=np.zeros((128,128),np.float32);a[15:113,15:113]=.8;a[30:40,40:60]=0
    return rgb,a


@pytest.mark.parametrize('dtype',[np.uint8,np.uint16])
def test_native_depth_zero_strength_outside_support_and_source_immutability(dtype):
    rgb,a=scene(dtype);before=rgb.copy();mask=a.copy()
    target,info=soften_skin(rgb,a)
    assert target.dtype==np.float32 and info['neural'] is False
    out=composite_unit(rgb,target,a,.7)
    assert out.dtype==dtype and np.array_equal(out[a==0],rgb[a==0])
    assert np.array_equal(composite_unit(rgb,target,a,0),rgb)
    assert np.array_equal(rgb,before) and np.array_equal(a,mask)
    assert (out[a>0]!=rgb[a>0]).any()


def test_texture_and_lines_are_separate_recalculated_operators_not_opacity_aliases():
    rgb,a=scene();src=rgb.astype(np.float32)/255
    tex,_=soften_skin(rgb,a,texture=1,fine_lines=0)
    lines,_=soften_skin(rgb,a,texture=0,fine_lines=1)
    td=tex-src;ld=lines-src
    assert td.min()<-.001 and td.max()>.001
    assert ld.min()>=-1e-6 and ld.max()>.001
    assert np.std(tex[45:55,45:85,0])<np.std(src[45:55,45:85,0])
    assert np.mean(lines[62:65,30:95,0])>np.mean(src[62:65,30:95,0])


def test_both_zero_preserves_float_local_defects_without_filtering():
    rgb,a=scene();local=rgb.astype(np.float32)/255;local[50:53,50:53]+=.03
    target,info=soften_skin(rgb,a,texture=0,fine_lines=0,corrected_unit=local)
    assert np.array_equal(target,local) and info['filter_ran'] is False


def test_protected_pixels_do_not_contribute_to_neighbor_skin_samples():
    rgb,a=scene();other=rgb.copy();other[a==0]=255-rgb[a==0]
    first,_=soften_skin(rgb,a);second,_=soften_skin(other,a)
    assert np.array_equal(first[a>0],second[a>0])


@pytest.mark.parametrize('dtype',[np.uint8,np.uint16])
def test_constant_color_is_not_whitened_or_changed_by_accumulation(dtype):
    rgb=np.full((64,64,3),np.iinfo(dtype).max//2,dtype=dtype);a=np.ones((64,64),np.float32)
    target,_=soften_skin(rgb,a)
    assert np.array_equal(composite_unit(rgb,target,a,1),rgb)


def test_strong_contrast_mark_is_not_erased():
    rgb=np.full((128,128,3),180,np.uint8);rgb[60:68,60:68]=40
    a=np.ones((128,128),np.float32)
    target,_=soften_skin(rgb,a,texture=1,fine_lines=1)
    out=composite_unit(rgb,target,a,1)
    assert np.max(np.abs(out[61:67,61:67].astype(int)-rgb[61:67,61:67].astype(int)))<=1


@pytest.mark.parametrize('bad',[float('nan'),-1,1.1,True,'high'])
def test_invalid_controls_rejected(bad):
    rgb,a=scene()
    with pytest.raises(ValueError):soften_skin(rgb,a,texture=bad)
    with pytest.raises(ValueError):soften_skin(rgb,a,fine_lines=bad)


def test_missing_mask_and_local_changes_outside_mask_fail_closed():
    rgb,a=scene()
    with pytest.raises(ValueError):soften_skin(rgb,np.zeros_like(a))
    local=rgb.astype(np.float32)/255;local[0,0]=0
    with pytest.raises(ValueError):soften_skin(rgb,a,corrected_unit=local)
