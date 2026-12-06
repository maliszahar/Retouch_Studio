"""Explicit NON-NEURAL, masked edge-preserving skin softening experiment.

Not a new AI model and never a fallback hidden behind ABPN. Native RGB remains
immutable. Small-scale texture attenuation and dark-line relief are separate
controls; global strength is applied later against the original, once, in float.
No sharpening, global whitening or face reshaping. Local line relief can lift
dark marks: identity-mark preservation is NOT guaranteed.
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


def _bilateral_axis(source, guide, support, sigma, range_sigma, axis):
    """One normalized range/spatial pass; protected neighbors have zero weight.

    Accumulate differences from center, not absolute color, to preserve DC.
    Original luminance remains the guide in BOTH passes. This is an explicit
    separable approximation, not a claim of equality to the 2-D bilateral.
    """
    radius=int(math.ceil(2*sigma));h,w=support.shape
    pads=[(0,0),(0,0)];pads[axis]=(radius,radius)
    image=np.pad(source,pads+[(0,0)],mode='edge')
    gray=np.pad(guide,pads,mode='edge')
    mask=np.pad(support.astype(np.float32),pads)
    numerator=np.zeros_like(source);denominator=np.zeros((h,w),np.float32)
    for offset in range(-radius,radius+1):
        spatial=math.exp(-offset*offset/(2*sigma*sigma))
        if spatial<.02:continue
        slices=[slice(None),slice(None)]
        slices[axis]=slice(radius+offset,radius+offset+(h if axis==0 else w))
        key=tuple(slices)
        delta=gray[key]-guide
        weight=np.exp(-(delta*delta)/(2*range_sigma*range_sigma))*spatial*mask[key]
        numerator+=(image[key]-source)*weight[:,:,None]
        denominator+=weight
    correction=np.zeros_like(source)
    np.divide(numerator,denominator[:,:,None],out=correction,where=denominator[:,:,None]>1e-8)
    result=source+correction
    result[~support]=source[~support]
    return result


def _separable_bilateral(source, guide, support, sigma, range_sigma):
    # Average both axis orders: avoid favoring horizontal or vertical creases.
    hv=_bilateral_axis(_bilateral_axis(source,guide,support,sigma,range_sigma,1),
                       guide,support,sigma,range_sigma,0)
    vh=_bilateral_axis(_bilateral_axis(source,guide,support,sigma,range_sigma,0),
                       guide,support,sigma,range_sigma,1)
    return (hv+vh)*np.float32(.5)


def _dark_ridges(luminance, support, scale):
    """Symmetric dark-line response, NOT a learned wrinkle/identity detector.

    A crease must have brighter authorized samples on BOTH sides and persist
    along its tangent. A simple lighting edge fails the two-sided test. All
    samples, including continuity samples, must remain inside skin support.
    """
    h,w=support.shape
    distances=sorted({max(1,int(round(n*scale))) for n in (1,2,3)})
    tangent=max(1,int(round(2*scale)))
    pad=max(distances)+tangent
    gray=np.pad(luminance,pad,mode='edge');mask=np.pad(support,pad)
    def shift(array,dy,dx):
        return array[pad+dy:pad+dy+h,pad+dx:pad+dx+w]
    response=np.zeros_like(luminance)
    for dy,dx in ((0,1),(1,0),(1,1),(1,-1)):
        for distance in distances:
            oy,ox=dy*distance,dx*distance
            valid=support&shift(mask,oy,ox)&shift(mask,-oy,-ox)
            ridge=np.maximum(0,np.minimum(shift(gray,oy,ox),shift(gray,-oy,-ox))-luminance)
            ridge*=valid
            extended=np.pad(ridge,pad)
            # Require continuity perpendicular to the sampling normal; this
            # suppresses isolated noise/pores but cannot recognize all moles.
            ty,tx=-dx*tangent,dy*tangent
            coherent=np.minimum(ridge,np.minimum(shift(extended,ty,tx),shift(extended,-ty,-tx)))
            coherent=np.maximum(coherent-.006,0)*np.clip((.12-coherent)/.04,0,1)
            response=np.maximum(response,coherent)
    return response


def soften_skin(original, allowance, *, texture=.9, fine_lines=.75, corrected_unit=None, algorithm="separable_v2"):
    """Return float target + diagnostics; never applies final alpha/strength.

    `corrected_unit` may be the separately consented local-inpainting target.
    Alpha controls ONLY skin support here; its soft weight is applied once by
    composite_unit at output. No outside-mask samples enter either filter.
    """
    if algorithm not in ('separable_v2','bilateral_v1'):
        raise ValueError('Unknown skin softening algorithm')
    algorithm_name=('masked_separable_bilateral_v2' if algorithm=='separable_v2'
                    else 'masked_bilateral_multiscale_v1')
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
        return target,{"algorithm":algorithm_name,"neural":False,
                       "texture":0.,"fine_lines":0.,"filter_ran":False}
    # Radii scale with native ROI, NOT by reducing the photo to 512 pixels.
    scale=float(np.clip(min(rgb.shape[:2])/512,.5,2))
    # Authorized bounding box only. Outside-support pixels never contribute,
    # so cropping does not discard any permitted sample or reduce resolution.
    full_source=source;full_target=target
    ys,xs=np.nonzero(support)
    box=(slice(int(ys.min()),int(ys.max())+1),slice(int(xs.min()),int(xs.max())+1))
    source=source[box];target=target[box];support=support[box]
    bilateral=_separable_bilateral if algorithm=='separable_v2' else _bilateral
    guide=source@np.array([.2126,.7152,.0722],np.float32)
    fine=bilateral(target,guide,support,1.6*scale,.035)
    # Strong dark high-contrast details are not a blemish detector target.
    # Conservative texture contrast guard attenuates the broad operations, not every
    # grain/low-contrast fine crease. It cannot guarantee recognition of moles.
    fine_y=fine@np.array([.2126,.7152,.0722],np.float32)
    contrast=np.abs(guide-fine_y)
    detail_guard=np.clip((.055-contrast)/.035,0,1)
    result=target-texture*(target-fine)*detail_guard[:,:,None]
    if fine_lines:
        coarse=bilateral(target,guide,support,4*scale,.065)
        coarse_y=coarse@np.array([.2126,.7152,.0722],np.float32)
        # Positive-only, capped dark mid-band relief: not global whitening and
        # not a trained wrinkle detector. Deep structural shadows are retained
        # by range weights/contrast guard, but still require visual evaluation.
        if algorithm=='separable_v2':
            # v1 used only coarse-minus-fine and missed narrow dark creases.
            # Include their fine residual too, capped independently of texture.
            target_y=target@np.array([.2126,.7152,.0722],np.float32)
            dark_band=np.maximum(coarse_y-fine_y,0)+.7*np.maximum(fine_y-target_y,0)
            ridge=_dark_ridges(target_y,support,scale)
            band_relief=np.clip(dark_band,0,.04)*.9*detail_guard
            # Ridge evidence is two-sided and coherent, unlike the generic
            # texture residual. Use its own bounded contrast guard so genuine
            # dark fine creases are not all rejected by the texture guard.
            ridge_guard=np.clip((.11-contrast)/.055,0,1)
            ridge_relief=np.clip(.85*ridge,0,.055)*ridge_guard
            relief=np.maximum(band_relief,ridge_relief)*fine_lines
        else:
            relief=np.clip(coarse_y-fine_y,0,.025)*.65*fine_lines*detail_guard
        result+=relief[:,:,None]
    result=np.clip(result,0,1).astype(np.float32)
    result[~support]=source[~support]
    full_result=full_target.copy();full_result[box]=result
    source=full_source;target=full_target;result=full_result;support=a>0
    delta=np.abs(result.astype(np.float64)-target)*np.iinfo(rgb.dtype).max
    return result,{"algorithm":algorithm_name,"neural":False,
                   "texture":texture,"fine_lines":fine_lines,"filter_ran":True,
                   "native_radius_scale":scale,
                   "filter_backend":"symmetric_separable" if algorithm=='separable_v2' else "full_2d",
                   "processing_shape":list(full_result[box].shape[:2]),"range_sigmas":[.035,.065],
                   "line_operator":"two_sided_coherent_dark_ridge" if algorithm=='separable_v2' else "positive_midband",
                   "high_contrast_guard":True,"identity_marks_guaranteed":False,
                   "raw_max_channel_delta_native":float(delta.max()),
                   "raw_pixels_over_half_lsb":int(np.count_nonzero(delta.max(2)>.5)),
                   "outside_support_exact":bool(np.array_equal(result[~support],source[~support]))}
