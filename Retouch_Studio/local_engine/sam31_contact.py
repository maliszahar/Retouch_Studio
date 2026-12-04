"""Retouch Studio 2.0.27: automatic higher-detail SAM passes at person contacts.

Same already-loaded predictor; fresh RAM-only image sessions, no points, new
models, downloads, photo files or anatomical/skin-colour heuristics. Crop IDs
are LOCAL: correspondence must be established from two independent body anchors
before any existing ownership can change. Ambiguous passes leave baseline intact.
"""
import itertools
import cv2
import numpy as np
from PIL import Image
from perf_trace import emit, span

MAX_PASSES = 2
CROP_SIDE = 1536


def plan_contacts(masks, general):
    """Find at most two zoomable pair-contact crops on the initial SAM grid."""
    if masks.ndim != 3 or masks.dtype != np.bool_ or len(masks) > 4:
        raise ValueError('Некоректні маски планування контактів SAM.')
    n,h,w = masks.shape
    if n < 2:
        return []
    support=cv2.resize((general>0).astype(np.float32),(w,h),interpolation=cv2.INTER_AREA)>0
    seeds=masks & support[None]
    radius=max(3,round(max(h,w)*.025))
    distances=[cv2.distanceTransform((~seed).astype(np.uint8),cv2.DIST_L2,5) if seed.any() else None
               for seed in seeds]
    plans=[]
    for i,j in itertools.combinations(range(n),2):
        if distances[i] is None or distances[j] is None:
            continue
        band=(distances[i]<=radius)&(distances[j]<=radius)&support
        # Never plan refinement of a third person's baseline pixels.
        for k in range(n):
            if k not in (i,j):band &= ~seeds[k]
        ys,xs=np.nonzero(band)
        if len(xs)<64:
            continue
        pad=max(12,round(max(h,w)*.06))
        x0=max(0,int(xs.min())-pad);x1=min(w,int(xs.max())+pad+1)
        y0=max(0,int(ys.min())-pad);y1=min(h,int(ys.max())+pad+1)
        # No second near-identical whole-photo pass masquerading as a zoom.
        if max(x1-x0,y1-y0)>.85*max(h,w):
            continue
        plans.append({'pair':(i,j),'grid_box':(x0,y0,x1,y1),
                      'band':band[y0:y1,x0:x1].copy(),'priority':len(xs)})
    plans.sort(key=lambda p:(-p['priority'],p['pair']))
    return plans[:MAX_PASSES]


def match_and_propose(baseline, band, local_masks, local_scores, on_reject=None, on_diagnostic=None):
    """Match local objects by exclusive anchors outside the contact band.

    Return only an exclusive local prediction. Existing overlap/background/unknown
    predictions are NOT converted into arbitrary ownership. Scores alone never
    identify mother/child; gender, age and input/crop ID order are irrelevant.
    """
    trace = {"anchors":[], "domain":None}
    def observe(reason):
        if on_diagnostic is not None:
            on_diagnostic(dict(trace, reason=reason))
    def reject(reason):
        observe(reason)
        if on_reject is not None:
            on_reject(reason)  # fixed enum only; no photos/IDs/paths in telemetry
        return None
    if baseline.shape[0]!=2 or baseline.dtype!=np.bool_ or local_masks.dtype!=np.bool_:
        raise ValueError('Некоректні маски зіставлення контактів.')
    _,h,w=baseline.shape
    if band.shape!=(h,w) or local_masks.ndim!=3 or local_masks.shape[1:]!=(h,w) or len(local_masks)!=len(local_scores):
        raise ValueError('Розміри масок контакту не збігаються.')
    if len(local_masks)<2 or len(local_masks)>4:
        return reject('object_count')
    # A frame-edge exclusion prevents truncated crop outputs from defining a seam.
    domain=band.copy()
    border=max(2,round(min(h,w)*.025))
    domain[:border]=False;domain[-border:]=False
    domain[:,:border]=False;domain[:,-border:]=False
    trace["domain"] = domain
    anchors=[]
    trace["anchors"] = anchors
    for i in range(2):
        anchor=baseline[i]&~baseline[1-i]&~band
        anchor=cv2.erode(anchor.astype(np.uint8),np.ones((3,3),np.uint8)).astype(bool)
        if int(anchor.sum())<max(32,round(h*w*.002)):
            return reject('anchors')
        anchors.append(anchor)
    recall=np.array([[np.count_nonzero(mask&anchor)/np.count_nonzero(anchor)
                      for mask in local_masks] for anchor in anchors])
    candidates=[]
    for a,b in itertools.permutations(range(len(local_masks)),2):
        if (min(local_scores[a],local_scores[b])>=.65 and recall[0,a]>=.65 and recall[1,b]>=.65
                and recall[1,a]<=.10 and recall[0,b]<=.10):
            candidates.append((float(recall[0,a]+recall[1,b]),a,b))
    candidates.sort(reverse=True)
    if not candidates or (len(candidates)>1 and candidates[0][0]-candidates[1][0]<.15):
        return reject('mapping')
    _,a,b=candidates[0]
    proposed=local_masks[[a,b]].copy()
    # A third local detection over either prediction is also a conflict, not an ID
    # to quietly discard. Leave all such pixels at their original assignment.
    occupancy=np.count_nonzero(local_masks,axis=0)
    domain &= occupancy==1
    changed=domain&np.any(proposed!=baseline,axis=0)
    if not changed.any():
        return reject('unchanged')
    # Refuse a large redraw: contact passes are bounded corrections, not a new
    # whole-person segmentation replacing the confirmed general contour.
    if np.count_nonzero(changed)>max(16,.40*np.count_nonzero(band)):
        return reject('large_redraw')
    observe('accepted')
    return {'masks':proposed,'domain':changed}


def refine_contacts(rgb, general, masks, infer_image, diagnostics=None):
    """Run fresh sessions via infer_image(PIL), returning compact RAM patches.

    Callback uses the SAME loaded predictor and the normal validated output API.
    Failure of inference is propagated (not hidden as a successful refinement).
    Planning/matching rejection is safe and counted, with no baseline mutation.
    """
    plans=plan_contacts(masks,general)
    patches=[]
    audit={'attempted':0,'accepted':0,'rejected':0}
    height,width=rgb.shape[:2]
    _,gh,gw=masks.shape
    for plan in plans:
        i,j=plan['pair'];gx0,gy0,gx1,gy1=plan['grid_box']
        x0=max(0,int(np.floor(gx0*width/gw)));x1=min(width,int(np.ceil(gx1*width/gw)))
        y0=max(0,int(np.floor(gy0*height/gh)));y1=min(height,int(np.ceil(gy1*height/gh)))
        image=Image.fromarray(rgb[y0:y1,x0:x1])
        image.thumbnail((CROP_SIDE,CROP_SIDE),Image.Resampling.LANCZOS)
        # No magnification by interpolation presented as new model detail.
        if max(image.size)/max(x1-x0,y1-y0)>1:
            raise ValueError('Некоректне збільшення контактного кадру.')
        audit['attempted']+=1
        with span('sam31.contact_inference',width=image.width,height=image.height,count=audit['attempted']):
            _,local,scores=infer_image(image)
        size=image.size
        # Match in the exact rounded native crop coordinates, not an approximate
        # grid crop. Thus anchors/proposals/export share the same pixel transform.
        xcoords=np.minimum(gw-1,np.arange(x0,x1)*gw//width)
        ycoords=np.minimum(gh-1,np.arange(y0,y1)*gh//height)
        baseline=np.stack([cv2.resize(masks[k][np.ix_(ycoords,xcoords)].astype(np.uint8),size,
                                      interpolation=cv2.INTER_NEAREST)>0 for k in (i,j)])
        # Correspondence anchors must belong to the confirmed foreground too;
        # spurious SAM pixels outside BiRefNet cannot establish a person's ID.
        in_general=cv2.resize((general[y0:y1,x0:x1]>0).astype(np.float32),size,
                              interpolation=cv2.INTER_AREA)>=.5
        baseline &= in_general[None]
        full_band=np.zeros((gh,gw),np.uint8)
        full_band[gy0:gy1,gx0:gx1]=plan['band']
        band=cv2.resize(full_band[np.ix_(ycoords,xcoords)],size,interpolation=cv2.INTER_NEAREST)>0
        proposal=match_and_propose(baseline,band,local,scores,
                                   on_reject=lambda reason:emit('sam31.contact_rejected.'+reason,0,count=1),
                                   on_diagnostic=(lambda trace:diagnostics.contact((x0,y0,x1,y1),band,trace)) if diagnostics else None)
        if proposal is None:
            audit['rejected']+=1
            continue
        patches.append({**proposal,'pair':(i,j),'box':(x0,y0,x1,y1)})
        audit['accepted']+=1
    emit('sam31.contact_attempted',0,count=audit['attempted'])
    emit('sam31.contact_accepted',0,count=audit['accepted'])
    return patches,audit


def apply_contact_patches(native_masks, general, patches):
    """Apply local exclusive decisions only inside the planned native contact ROI.

    Never remove original union pixels, change alpha, extend outside BiRefNet,
    alter a third person, mutate caller input, or overwrite a previous patch twice.
    Cropped masks carry no global ID; pair indices come from original anchors.
    """
    result=[mask.copy() for mask in native_masks]
    height,width=general.shape
    if not patches:
        return result,0
    touched=np.zeros(general.shape,bool)
    changed_count=0
    for patch in patches:
        i,j=patch['pair'];x0,y0,x1,y1=patch['box']
        if not (0<=i<len(result) and 0<=j<len(result) and i!=j and 0<=x0<x1<=width and 0<=y0<y1<=height):
            raise ValueError('Некоректні координати контактної правки.')
        size=(x1-x0,y1-y0)
        domain=cv2.resize(patch['domain'].astype(np.uint8),size,interpolation=cv2.INTER_NEAREST)>0
        proposed=[cv2.resize(m.astype(np.uint8),size,interpolation=cv2.INTER_NEAREST)>0 for m in patch['masks']]
        domain &= (general[y0:y1,x0:x1]>0)&~touched[y0:y1,x0:x1]
        domain &= proposed[0]^proposed[1]
        for k,mask in enumerate(result):
            if k not in (i,j):domain &= ~mask[y0:y1,x0:x1]
        first=result[i][y0:y1,x0:x1];second=result[j][y0:y1,x0:x1]
        changed=domain&((first!=proposed[0])|(second!=proposed[1]))
        first[changed]=proposed[0][changed];second[changed]=proposed[1][changed]
        touched[y0:y1,x0:x1] |= changed
        changed_count+=int(changed.sum())
    return result,changed_count
