"""Explicit NON-NEURAL, masked edge-preserving skin softening experiment.

Not a new AI model and never a fallback hidden behind ABPN. Native RGB remains
immutable. Small-scale texture attenuation and dark mid-scale relief are separate
controls; global strength is applied later against the original, once, in float.
No sharpening, whitening, face reshaping or automatic identity-mark removal.
"""
import math

import numpy as np
from retouch_core import _rgb, _unit, strength


def _bilateral(source, guide, support, sigma, range_sigma):
    """Spatial/range weighted RGB mean using ONLY authorized skin neighbors."""
    h,w=support.shape;radius=int(math.ceil(2*sigma))
    image=np.pad(source,((radius,radius),(radius,radius),(0,0)),mode='edge')
    gray=np.pad(guide, radius,mode='edge')
    mask=np.pad(support.astype(np.float32),radius)
    numerator=np.zeros_like(source,dtype=np.float32);denominator=np.zeros((h,w),np.float32)
    for dy in range(-radius,radius+1):
        for dx in range(-radius,radius+1):
            spatial=math.exp(-(dx*dx+dy*dy)/(2*sigma*sigma))
            if spatial<.02:continue
            ys=slice(radius+dy,radius+dy+h);xs=slice(radius+dx,radius+dx+w)
            delta=gray[ys,xs]-guide
            weight=np.exp(-(delta*delta)/(2*range_sigma*range_sigma))*spatial*mask[ys,xs]
            numerator+=(image[ys,xs]-source)*weight[:,:,None];denominator+=weight
    correction=np.zeros_like(source)
    np.divide(numerator,denominator[:,:,None],out=correction,where=denominator[:,:,None]>1e-8)
    result=source+correction
    result[~support]=source[~support]
    return result


def soften_skin(original, allowance, *, texture=.9, fine_lines=.75, corrected_unit=None):
    """Return float target + diagnostics; never applies final alpha/strength.

    `corrected_unit` may be the separately consented local-inpainting target.
    Alpha controls ONLY skin support here; its soft weight is applied once by
    composite_unit at output. No outside-mask samples enter either filter.
    """
    rgb=_rgb(original)
    if rgb.shape[0]*rgb.shape[1]>4_000_000:
        raise ValueError('Для цього CPU-досліду потрібна ROI до 4 Мп')
    a=_unit(allowance,rgb.shape[:2],'softening allowance')
    texture=strength(texture);fine_lines=strength(fine_lines)
    source=rgb.astype(np.float32)/np.iinfo(rgb.dtype).max
    target=source.copy() if corrected_unit is None else np.asarray(corrected_unit)
    if target.dtype.kind!='f':raise ValueError('Local corrected input must be normalized float RGB')
    _unit(target,source.shape,'local corrected RGB')
    if not np.array_equal(target[a==0],source[a==0]):
        raise ValueError('Local target changed protected pixels')
    target=target.astype(np.float32,copy=True)
    support=a>0
    if not support.any():raise ValueError('Порожня дозволена шкіра')
    if texture==fine_lines==0:
        return target,{"algorithm":"masked_bilateral_multiscale_v1","neural":False,
                       "texture":0.,"fine_lines":0.,"filter_ran":False}
    # Radii scale with native ROI, NOT by reducing the photo to 512 pixels.
    scale=float(np.clip(min(rgb.shape[:2])/512,.5,2))
    guide=source@np.array([.2126,.7152,.0722],np.float32)
    fine=_bilateral(target,guide,support,1.6*scale,.035)
    # Strong dark high-contrast details are not a blemish detector target.
    # Conservative contrast guard attenuates both operations there, not at every
    # grain/low-contrast fine crease. It cannot guarantee recognition of moles.
    fine_y=fine@np.array([.2126,.7152,.0722],np.float32)
    contrast=np.abs(guide-fine_y)
    detail_guard=np.clip((.055-contrast)/.035,0,1)
    result=target-texture*(target-fine)*detail_guard[:,:,None]
    if fine_lines:
        coarse=_bilateral(target,guide,support,4*scale,.065)
        coarse_y=coarse@np.array([.2126,.7152,.0722],np.float32)
        # Positive-only, capped dark mid-band relief: not global whitening and
        # not a trained wrinkle detector. Deep structural shadows are retained
        # by range weights/contrast guard, but still require visual evaluation.
        relief=np.clip(coarse_y-fine_y,0,.025)*.65*fine_lines*detail_guard
        result+=relief[:,:,None]
    result=np.clip(result,0,1).astype(np.float32)
    result[~support]=source[~support]
    delta=np.abs(result.astype(np.float64)-target)*np.iinfo(rgb.dtype).max
    return result,{"algorithm":"masked_bilateral_multiscale_v1","neural":False,
                   "texture":texture,"fine_lines":fine_lines,"filter_ran":True,
                   "native_radius_scale":scale,"range_sigmas":[.035,.065],
                   "high_contrast_guard":True,"identity_marks_guaranteed":False,
                   "raw_max_channel_delta_native":float(delta.max()),
                   "raw_pixels_over_half_lsb":int(np.count_nonzero(delta.max(2)>.5)),
                   "outside_support_exact":bool(np.array_equal(result[~support],source[~support]))}
