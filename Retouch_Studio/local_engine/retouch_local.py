"""Isolated ModelScope local-defect experiment, not a released Photoshop route.

Detector, inpainting and blend generator MUST run in separate short-lived
processes. Inpainting requires explicit consent: learned defect detection does
not distinguish a blemish from an identity mark. No whitening or filter fallback.
Source contract: ModelScope d5e038e15ac9166ba23091c07265b165b8b5543e,
skin_retouching_pipeline.py: retouch_local. Changes documented in README.
"""
import math

import numpy as np
from retouch_core import _rgb, _unit
from retouch_candidate import SRGB, verified_file

LOCAL = {"size":227618450,"sha256":"c9e1388b19d9334c90db08308c86de208f535920ee381ae8a9cb63484a78351a"}
PATCH=512
CONTEXT=32


def local_gate(source, profile, consent):
    if consent is not True:
        raise ValueError('Локальний синтез потребує окремої явної згоди; родимки не гарантовано захищені.')
    rgb=_rgb(source)
    if profile!=SRGB or min(rgb.shape[:2])<128:
        raise ValueError('Локальна модель потребує sRGB ROI не менше 128×128.')
    # The photo probe is deliberately bounded; a giant ROI is not a face test.
    if rgb.shape[0]*rgb.shape[1]>4_000_000:
        raise ValueError('Завелика face ROI для локального досліду (максимум 4 Мп).')
    return rgb


def defect_holes(probability, allowance, *, max_fraction=.2):
    """Upstream .35/.5 policy, confined to hard allowance BEFORE synthesis.

    At .35<=p<.5 the hole weight is p; at >=.5 it is 1. No automatic
    threshold reduction when nothing is detected. Broad masks fail closed.
    """
    a=np.asarray(allowance)
    if a.ndim!=2 or not a.size:raise ValueError('Некоректна форма allowance')
    a=_unit(a,a.shape,'local allowance')
    p=_unit(probability,a.shape,'defect probability')
    if not a.any():raise ValueError('Порожня дозволена шкіра')
    holes=np.where(p>=.5,1,np.where(p>=.35,p,0)).astype(np.float32)
    holes[a<=0]=0
    fraction=np.count_nonzero(holes)/np.count_nonzero(a)
    if fraction>max_fraction:
        raise ValueError('Детектор позначив надто велику частину шкіри; синтез заблоковано, без зміни порогів.')
    return holes,{"detected_pixels":int(np.count_nonzero(holes)),
                  "detected_fraction_of_allowed":float(fraction),"max_allowed_fraction":max_fraction,
                  "detector_low_threshold":.35,"detector_full_threshold":.5,
                  "identity_marks_preserved":False}


def tile_positions(shape):
    h,w=shape
    return [(y,x) for y in range(0,h,PATCH) for x in range(0,w,PATCH)]


def tile_inputs(normalized, holes):
    """Numpy equivalent of upstream zero pad + 32px context windows.

    Yields ONE tile at a time, never holds all CUDA windows simultaneously.
    RGB is [-1,1], keep mask is 1-hole. Upstream outside-image keep mask=0.
    """
    rgb=np.asarray(normalized,dtype=np.float32)
    h,w=holes.shape
    if rgb.shape!=(h,w,3):raise ValueError('Tile geometry')
    hh,ww=math.ceil(h/PATCH)*PATCH,math.ceil(w/PATCH)*PATCH
    image=np.pad(rgb,((CONTEXT,hh-h+CONTEXT),(CONTEXT,ww-w+CONTEXT),(0,0)))
    keep=np.pad(1-holes,((CONTEXT,hh-h+CONTEXT),(CONTEXT,ww-w+CONTEXT)))
    for y,x in tile_positions((h,w)):
        yield y,x,image[y:y+PATCH+2*CONTEXT,x:x+PATCH+2*CONTEXT],keep[y:y+PATCH+2*CONTEXT,x:x+PATCH+2*CONTEXT]


def compose_local_tile(image, keep, prediction):
    """Upstream masked input + (1-keep)*prediction, float32 [-1,1]."""
    if image.shape!=prediction.shape or keep.shape!=image.shape[:2]:raise ValueError('Local tile output shape')
    if not np.isfinite(prediction).all() or (prediction < -1.0001).any() or (prediction > 1.0001).any():
        raise ValueError('Local model output range')
    return image*keep[:,:,None]+(1-keep[:,:,None])*np.clip(prediction,-1,1)


def _load(checkpoint, kind):
    file=verified_file(checkpoint,LOCAL)
    import torch
    if not torch.cuda.is_available():raise RuntimeError('Локальний дослід потребує CUDA, CPU fallback вимкнений.')
    torch.set_num_threads(2)
    checkpoint=torch.load(str(file),map_location='cpu',weights_only=True)
    if not isinstance(checkpoint,dict) or not isinstance(checkpoint.get(kind),dict):
        raise ValueError('Невідомий local checkpoint contract: '+kind)
    state=checkpoint.pop(kind)
    del checkpoint # discard other network's CPU weights BEFORE instantiation
    if kind=='detection_net':
        from retouch_vendor.detection_unet_in import DetectionUNet
        model=DetectionUNet(n_channels=3,n_classes=1,init_weights=False)
    elif kind=='inpainting_net':
        from retouch_vendor.inpainting_unet import RetouchingNet
        model=RetouchingNet(in_channels=4,out_channels=3,init_weights=False)
    else:raise ValueError('Unknown local network')
    model.load_state_dict(state,strict=True)
    tensors=len(state);del state
    model=model.to('cuda')
    model.eval() # upstream RetouchingNet.train returns None; do NOT chain eval()
    return torch,model,tensors


def detect_defects(source,checkpoint,*,color_profile,consent=False):
    source=local_gate(source,color_profile,consent)
    torch,model,tensors=_load(checkpoint,'detection_net')
    with torch.inference_mode():
        # Same RGB [-1,1], 768x768 and align_corners=True as upstream detector.
        rgb=source.astype(np.float32)/np.iinfo(source.dtype).max*2-1
        tensor=torch.from_numpy(rgb.transpose(2,0,1).copy())[None].to('cuda')
        tensor=torch.nn.functional.interpolate(tensor,(768,768),mode='bilinear',align_corners=True)
        logits=model(tensor)
        if tuple(logits.shape)!=(1,1,768,768) or not torch.isfinite(logits).all().item():
            raise ValueError('Invalid defect detector output')
        probability=torch.sigmoid(logits)
        probability=torch.nn.functional.interpolate(probability,source.shape[:2],mode='nearest')
        probability=probability[0,0].cpu().numpy().copy()
    return probability,{"local_checkpoint_sha256":LOCAL['sha256'],"strict_state_tensors":tensors,
                        "network":"detection_net","detector_input":[768,768],"device":"cuda"}


def inpaint_defects(source,holes,checkpoint,*,color_profile,consent=False,return_unit=False):
    source=local_gate(source,color_profile,consent)
    holes=_unit(holes,source.shape[:2],'defect holes')
    if np.count_nonzero(holes)>source.shape[0]*source.shape[1]*.2:
        raise ValueError('Local hole support is too broad')
    if not holes.any():
        unchanged=source.astype(np.float32)/np.iinfo(source.dtype).max if return_unit else source.copy()
        return unchanged,{"network":"inpainting_net","model_ran":False,"reason":"no_detected_defects","tiles_run":0}
    torch,model,tensors=_load(checkpoint,'inpainting_net')
    rgb=source.astype(np.float32)/np.iinfo(source.dtype).max*2-1
    result=rgb.copy();h,w=holes.shape;tiles=0
    with torch.inference_mode():
        for y,x,image,keep in tile_inputs(rgb,holes):
            oh,ow=min(PATCH,h-y),min(PATCH,w-x)
            if not holes[y:y+oh,x:x+ow].any():continue
            input_tensor=torch.from_numpy((image*keep[:,:,None]).transpose(2,0,1).copy())[None].to('cuda')
            mask_tensor=torch.from_numpy(keep.copy())[None,None].to('cuda')
            output=model(input_tensor,mask_tensor)
            if tuple(output.shape)!=(1,3,PATCH+2*CONTEXT,PATCH+2*CONTEXT):
                raise ValueError('Invalid inpainting output shape')
            prediction=output[0].permute(1,2,0).cpu().numpy()
            comp=compose_local_tile(image,keep,prediction)
            result[y:y+oh,x:x+ow]=comp[CONTEXT:CONTEXT+oh,CONTEXT:CONTEXT+ow]
            tiles+=1
            del input_tensor,mask_tensor,output
    unit=np.clip((result+1)/2,0,1)
    original_unit=source.astype(np.float32)/np.iinfo(source.dtype).max
    unit[holes==0]=original_unit[holes==0]
    # Preserve sub-LSB corrections in the photo experiment; legacy uint output
    # remains available to callers explicitly requesting a native image.
    result=unit if return_unit else np.rint(unit*np.iinfo(source.dtype).max).astype(source.dtype)
    if not return_unit:result[holes==0]=source[holes==0]
    reference=original_unit if return_unit else source
    return result,{"network":"inpainting_net","model_ran":True,"tiles_run":tiles,
                   "strict_state_tensors":tensors,"local_checkpoint_sha256":LOCAL['sha256'],
                   "intermediate_dtype":str(result.dtype),"device":"cuda","context_pixels":CONTEXT,"native_patch_size":PATCH,
                   "outside_detected_holes_bitwise":bool(np.array_equal(result[holes==0],reference[holes==0]))}
