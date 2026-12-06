"""OFFLINE RESEARCH ADAPTERS, not a released retouch operation.

No download, fallback filter, automatic face detection, whitening or inpainting.
Call only in an isolated SHORT-LIVED process under the shared model lease; these
functions do not implement process lifetime themselves. Parsing and generator
must run in separate children. User checkpoint smoke tests are recorded in
research/retouch; real-photo correction quality/Photoshop remain unvalidated.
"""
import hashlib
from pathlib import Path

import numpy as np
from retouch_core import _rgb, _unit

# Metadata from the inspected mirror LFS pointer / face-parsing release API.
# A matching digest proves identity to that candidate, NOT upstream equivalence,
# permission to use/distribute, model quality, or protection of beard/moles.
GENERATOR = {"size":53646276, "sha256":"760d0c0b95c4e0a692165677fe2b82dbdf8fbbd4a3780ca966599c627b082993"}
PARSING = {"size":53205364, "sha256":"0d9bd318e46987c3bdbfacae9e2c0f461cae1c6ac6ea6d43bbe541a91727e33f"}
MIN_FACE_SIDE = 128
SRGB = "sRGB IEC61966-2.1"


def verified_file(path, spec):
    file = Path(path)
    if file.is_symlink() or not file.is_file() or file.stat().st_size != spec["size"]:
        raise ValueError("Немає повного checkpoint потрібного розміру (LFS pointer не є вагами)")
    digest = hashlib.sha256()
    with file.open("rb") as stream:
        for block in iter(lambda:stream.read(1024*1024), b""):
            digest.update(block)
    if digest.hexdigest() != spec["sha256"]:
        raise ValueError("SHA-256 checkpoint не збігається з дослідженим кандидатом")
    return file


def _research_gate(explicit_research, color_profile, rgb):
    if explicit_research is not True:
        raise RuntimeError("Кандидат ще не валідовано. Виробничий запуск заблоковано; дозволено лише явний ізольований дослід після перевірки умов ваг")
    if color_profile != SRGB:
        raise ValueError("Моделі очікують sRGB; не можна вважати Adobe RGB/ProPhoto числами sRGB. Потрібен окремий перевірений color-management шлях")
    source = _rgb(rgb)
    if min(source.shape[:2]) < MIN_FACE_SIDE:
        raise ValueError("Занадто мале обличчя: пропущено, без прихованого fallback")
    return source


def _resized_tensor(source, torch, device):
    # Preserve 16-bit until normalization; never round-trip through PIL RGB8.
    tensor = torch.from_numpy(np.array(source, copy=True).astype(np.float32))
    tensor = tensor.permute(2,0,1).unsqueeze(0)/np.iinfo(source.dtype).max
    tensor = torch.nn.functional.interpolate(tensor, (512,512), mode="bilinear", align_corners=False)
    return tensor.to(device)


def infer_blend_map(rgb_roi, checkpoint, *, color_profile, explicit_research=False):
    """ModelScope UNet blend-only candidate; returns native-ROI RGB field 0..1.

    This is NOT the full ModelScope pipeline: local defect inpainting and default
    whitening intentionally excluded. CUDA is mandatory; no silent CPU mode.
    The caller must supply a validated face ROI, not the mask's heuristic head.
    """
    source = _research_gate(explicit_research, color_profile, rgb_roi)
    file = verified_file(checkpoint, GENERATOR)
    import torch
    from retouch_vendor.unet import UNet
    if not torch.cuda.is_available():
        raise RuntimeError("Для цього досліду потрібна CUDA; CPU fallback вимкнений")
    torch.set_num_threads(2)
    model = UNet(3,3,init_weights=False)
    state = torch.load(str(file), map_location="cpu", weights_only=True)
    if not isinstance(state, dict) or "generator" not in state:
        raise ValueError("Checkpoint не містить generator")
    model.load_state_dict(state["generator"], strict=True)
    model = model.to("cuda").eval()
    with torch.inference_mode():
        inputs = _resized_tensor(source,torch,"cuda")*2-1
        field = model(inputs)
        if tuple(field.shape) != (1,3,512,512) or not torch.isfinite(field).all().item():
            raise ValueError("Некоректний вихід UNet")
        if (field < 0).any().item() or (field > 1).any().item():
            raise ValueError("Blend-map виходить за 0..1")
        field = torch.nn.functional.interpolate(field, source.shape[:2], mode="bilinear", align_corners=False)
        out = field[0].permute(1,2,0).cpu().numpy().copy()
    return out


def largest_component(mask, *, return_mask=False):
    """Largest 4-connected semantic component, optionally including its support."""
    remaining=np.array(mask,dtype=bool,copy=True)
    h,w=remaining.shape
    best={"pixels":0,"box":None,"center":None}
    best_points=[]
    for y,x in zip(*np.nonzero(remaining)):
        if not remaining[y,x]:continue
        todo=[(int(y),int(x))];remaining[y,x]=False
        count=sx=sy=0;x0=x1=int(x);y0=y1=int(y);points=[]
        while todo:
            yy,xx=todo.pop();count+=1;sx+=xx;sy+=yy
            if return_mask:points.append((yy,xx))
            x0=min(x0,xx);x1=max(x1,xx);y0=min(y0,yy);y1=max(y1,yy)
            for ny,nx in ((yy-1,xx),(yy+1,xx),(yy,xx-1),(yy,xx+1)):
                if 0<=ny<h and 0<=nx<w and remaining[ny,nx]:
                    remaining[ny,nx]=False;todo.append((ny,nx))
        if count>best["pixels"]:
            best={"pixels":count,"box":[x0,y0,x1+1,y1+1],"center":[sx/count,sy/count]}
            if return_mask:best_points=points
    if return_mask:
        support=np.zeros_like(remaining)
        if best_points:
            yy,xx=zip(*best_points);support[yy,xx]=True
        return best,support
    return best


def feature_layout(components):
    """Conservative geometry sanity check, NOT a calibrated pose detector."""
    eyes=sorted([components[i]["center"] for i in (4,5)])
    brows=sorted([components[i]["center"] for i in (2,3)])
    left,right=eyes;dx=right[0]-left[0]
    if not 16<=dx<=410 or abs(right[1]-left[1])>max(12,.65*dx):return 'eye_layout'
    for brow,eye in zip(brows,eyes):
        if abs(brow[0]-eye[0])>max(16,.65*dx) or not eye[1]-dx<=brow[1]<=eye[1]+6:
            return 'brow_layout'
    nose=components[10]["center"]
    upper,lower=(components[i]["center"] for i in (12,13))
    mouth=[(upper[0]+lower[0])/2,(upper[1]+lower[1])/2]
    if not left[0]-.25*dx<=nose[0]<=right[0]+.25*dx or not min(left[1],right[1])-8<=nose[1]<mouth[1]:
        return 'nose_layout'
    if not left[0]-.5*dx<=mouth[0]<=right[0]+.5*dx or mouth[1]<=max(left[1],right[1])+8 or upper[1]>lower[1]+4:
        return 'mouth_layout'
    return None


def fill_mask_holes(mask):
    """Fill only enclosed holes, never the rectangle around a facial feature."""
    mask=np.asarray(mask,dtype=bool)
    if not mask.any():return mask.copy()
    yy,xx=np.nonzero(mask)
    y0,y1=max(0,int(yy.min())-1),min(mask.shape[0],int(yy.max())+2)
    x0,x1=max(0,int(xx.min())-1),min(mask.shape[1],int(xx.max())+2)
    patch=mask[y0:y1,x0:x1];h,w=patch.shape
    outside=np.zeros_like(patch);todo=[]
    for y,x in ([(0,x) for x in range(w)]+[(h-1,x) for x in range(w)]+
                [(y,0) for y in range(h)]+[(y,w-1) for y in range(h)]):
        if not patch[y,x] and not outside[y,x]:outside[y,x]=True;todo.append((y,x))
    while todo:
        y,x=todo.pop()
        for ny,nx in ((y-1,x),(y+1,x),(y,x-1),(y,x+1)):
            if 0<=ny<h and 0<=nx<w and not patch[ny,nx] and not outside[ny,nx]:
                outside[ny,nx]=True;todo.append((ny,nx))
    filled=mask.copy();filled[y0:y1,x0:x1]=~outside
    return filled


def disk_dilate(mask,radius):
    """Euclidean disk, not axis-aligned boxes; numpy/Pillow-only runtime."""
    mask=np.asarray(mask,dtype=bool);h,w=mask.shape
    if type(radius) is not int or not 0<=radius<=32:raise ValueError('Invalid disk radius')
    padded=np.pad(mask,radius);out=np.zeros_like(mask)
    for dy in range(-radius,radius+1):
        for dx in range(-radius,radius+1):
            if dx*dx+dy*dy<=radius*radius:
                out|=padded[radius+dy:radius+dy+h,radius+dx:radius+dx+w]
    return out


def _convex_envelope(mask):
    """Raster hull of semantic components, never a whole feature rectangle."""
    from PIL import Image, ImageDraw
    yy,xx=np.nonzero(mask)
    points=sorted(set(zip(xx.tolist(),yy.tolist())))
    if len(points)<3:raise ValueError('Insufficient envelope points')
    def cross(o,a,b):
        return (a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0])
    lower=[];upper=[]
    for point in points:
        while len(lower)>=2 and cross(lower[-2],lower[-1],point)<=0:lower.pop()
        lower.append(point)
    for point in reversed(points):
        while len(upper)>=2 and cross(upper[-2],upper[-1],point)<=0:upper.pop()
        upper.append(point)
    polygon=lower[:-1]+upper[:-1]
    if len(polygon)<3:raise ValueError('Degenerate eye/brow envelope')
    image=Image.new('L',(mask.shape[1],mask.shape[0]))
    ImageDraw.Draw(image).polygon(polygon,fill=1)
    return np.asarray(image,dtype=bool)


def periocular_regions(labels):
    """Semantic eye/brow protection + BELOW-contour skin band at parser scale.

    An eyeball class alone does not protect the upper eyelid/makeup between eye
    and brow. Bridge those paired components with a convex envelope. Keep the
    six-pixel hard margin downstream; NEVER replace a feature with skin here.
    This is a conservative geometry heuristic, not a learned lash detector.
    """
    labels=np.asarray(labels)
    if labels.shape!=(512,512) or labels.dtype.kind not in 'ui' or labels.min()<0 or labels.max()>18:
        raise ValueError('Expected 512x512 semantic labels 0..18')
    groups={}
    for kind,classes in [('eyes',(4,5)),('brows',(2,3))]:
        members=[]
        for cls in classes:
            comp,mask=largest_component(labels==cls,return_mask=True)
            if comp['pixels']<8:raise ValueError('Missing semantic eye/brow component')
            members.append((comp,mask))
        groups[kind]=sorted(members,key=lambda item:item[0]['center'][0])
    upper_lids=np.zeros((512,512),bool);under_eye=np.zeros_like(upper_lids)
    yy=np.arange(512)[:,None]
    pairs=[]
    for (eye,eye_mask),(brow,brow_mask) in zip(groups['eyes'],groups['brows']):
        upper_lids|=_convex_envelope(eye_mask|brow_mask)
        # Follow the lower semantic eye contour column by column, rather than
        # the lowest point of its bounding box (which misses curved corners).
        bottom=np.full(512,eye['box'][3]-1,dtype=np.int32)
        present=eye_mask.any(0)
        bottom[present]=511-np.argmax(eye_mask[::-1,present],axis=0)
        under_eye|=disk_dilate(eye_mask,18)&(yy>bottom[None,:])
        pairs.append({'eye_box_512':eye['box'],'brow_box_512':brow['box']})
    return upper_lids,under_eye,{'upper_lid_protection':'paired_eye_brow_convex_envelope',
                                'under_eye_boundary':'per_column_lower_semantic_eye_contour',
                                'eye_core_margin_512':6,'eye_band_radius_512':18,
                                'eye_brow_pairs':pairs}


def _skin_structure(labels, skin_support, skin_probability, *, include_skin_zones, refine_eye_skin):
    """Geometry only, NOT authorization; caller must pass the full face gates.

    Uses only semantic labels, connected support and class1 probability. This
    makes diagnostic PNG geometry replay possible without inventing the other
    eighteen probabilities or pretending a replay is a new model inference.
    """
    from PIL import Image, ImageFilter
    safe=skin_support.copy();skin_outline=safe.copy();evidence={}
    features=np.isin(labels,(2,3,4,5,6,9,11,12,13,15) if include_skin_zones else (2,3,4,5,10,11,12,13))
    upper_lids,under_eye,eye_info=periocular_regions(labels)
    protected=disk_dilate(fill_mask_holes(features)|upper_lids,6)
    evidence.update(eye_info)
    evidence['upper_lid_envelope_pixels_512']=int(np.count_nonzero(upper_lids))
    if include_skin_zones:evidence['guard_version']='semantic_contours_v7_eye_brow_envelope'
    else:evidence['guard_version']='semantic_contours_v4_weighted_skin_upper_lid_guard'
    safe&=~protected
    evidence["protected_contour_pixels_512"]=int(np.count_nonzero(protected))
    safe[:4,:] = False; safe[-4:,:] = False
    safe[:,:4] = False; safe[:,-4:] = False
    evidence["structural_skin_after_feature_contours"]=int(np.count_nonzero(safe))
    image = Image.fromarray(safe.astype(np.uint8)*255)
    # Erode SEMANTIC support, not sparse p>=.95 islands. Confidence is a
    # separately attenuating weight; it cannot open a protected feature.
    eroded = image.filter(ImageFilter.MinFilter(9))
    if refine_eye_skin:
        # Do NOT reduce the existing 6-pixel semantic feature margin. Only
        # recover skin removed by the *additional* global four-pixel erosion
        # below each eye. Never reopen semantic feature masks, weak
        # parser skin, disconnected skin, or the outer face boundary.
        outline=skin_outline.copy()
        outline[:4,:]=False;outline[-4:,:]=False
        outline[:,:4]=False;outline[:,-4:]=False
        outline_eroded=np.asarray(Image.fromarray(outline.astype(np.uint8)*255).filter(ImageFilter.MinFilter(9)))>0
        extension=outline_eroded&safe&under_eye&(labels==1)&(skin_probability>=.8)
        before=np.asarray(eroded)>0
        eroded=Image.fromarray((before|extension).astype(np.uint8)*255)
        evidence.update(guard_version='semantic_contours_v7_eye_brow_envelope_under_eye_skin',
                        eye_refinement_experimental=True,
                        eye_skin_min_probability=.8,
                        eye_core_margin_512=6,
                        eye_band_radius_512=18,
                        eye_extension_pixels_512=int(np.count_nonzero(extension&~before)),
                        eye_protection_limit='eye_brow_envelope_plus_margin_not_a_trained_lash_detector')
    soft = np.minimum(np.asarray(eroded), np.asarray(eroded.filter(ImageFilter.GaussianBlur(2))))
    semantic_alpha=soft.astype(np.float32)/255
    return semantic_alpha,protected,evidence


def face_allowance(probabilities, output_shape, *, include_skin_zones=False, refine_eye_skin=False):
    """Conservative *experimental* frontal-face guard from 19-way probabilities.

    Returns an inward-feathered allowance inside the main semantic face-skin
    component. Geometry/protected features are hard exclusions; posterior is a
    separate continuous weight, NOT a noisy binary mask eroded into nothing.
    Skin p<=.5 gets zero; .5<p<.95 gets attenuated alpha, p>=.95 full weight.
    At least 512 strong (.95) skin seeds must still exist in that component.
    Bilateral eyes/brows/nose/lips must form plausible components or we skip.
    include_skin_zones explicitly adds connected nose/ears/neck for the CPU
    softening experiment; the default model scope stays face-only, with the
    additional upper-lid protection applied to both modes.
    Paired eye/brow envelopes also protect upper lids/makeup. refine_eye_skin
    recovers only the extra erosion band below the lower eye contour, keeping
    the six-pixel hard margin. The caller must explicitly enable recovery.
    It is not a lash/eyelid detector and needs actual-mask visual validation.
    These are heuristics, not a calibrated confidence/pose/occlusion detector.
    Beard, moles, freckles and tattoos are NOT identified by these 19 classes.
    """
    from PIL import Image
    if type(refine_eye_skin) is not bool or (refine_eye_skin and not include_skin_zones):
        raise ValueError('Eye-skin refinement requires explicit extended skin mode')
    p = _unit(probabilities, (19,512,512), "face probabilities")
    if not np.allclose(p.sum(axis=0),1,atol=2e-4):
        raise ValueError("Face probabilities не утворюють розподіл")
    if (not isinstance(output_shape, (list,tuple)) or len(output_shape) != 2
            or any(type(x) is not int or x < MIN_FACE_SIDE for x in output_shape)
            or output_shape[0]*output_shape[1] > 40_000_000):
        raise ValueError("Некоректний розмір face ROI")
    labels, confidence = p.argmax(axis=0), p.max(axis=0)
    required = (2,3,4,5,10,12,13) # both brows/eyes, nose, both lips
    components={i:largest_component(labels==i) for i in required}
    # Presence is NOT a permission to retouch a feature. Even a weak argmax
    # feature must be protected. Requiring p>=.9 here wrongly rejected genuine
    # real-photo brows/eyes. Structural support and confidence are separate.
    evidence={"guard_version":"semantic_contours_v4_weighted_skin",
              "skin_zero_at_or_below":.5,"skin_full_weight_at":.95,
              "skin_seed_confidence":.95,"skin_min_seed_pixels":512,
              "skin_confidence_mode":"smoothstep_050_095_clipped_inward",
              "feature_presence":"argmax_connected_components_not_posterior_090",
              "feature_stats":{},"protection_shape":"hole_filled_semantic_contours_disk_margin",
              "protected_contour_margin_512":6}
    for i in required:
        where=labels==i
        evidence["feature_stats"][str(i)]={
            "argmax_pixels":int(np.count_nonzero(where)),"component_pixels":components[i]["pixels"],
            "component_box_512":components[i]["box"],"component_center_512":components[i]["center"],
            "pixels_at_090":int(np.count_nonzero(where&(confidence>=.9))),
            "max_probability":float(p[i][where].max()) if where.any() else None}
    zone_classes=(1,7,8,10,14) if include_skin_zones else (1,)
    skin_component,safe=largest_component(np.isin(labels,zone_classes),return_mask=True)
    strong_skin=safe&(labels==1)&(p[1]>=.95)
    zone_probability=p[list(zone_classes)].sum(axis=0) if include_skin_zones else p[1]
    if include_skin_zones:
        evidence.update(guard_version='semantic_contours_v5_face_nose_neck',skin_zone_classes=list(zone_classes),
                        scope='connected_skin_in_user_approved_ROI_not_full_body',
                        per_zone_semantic_pixels={str(i):int(np.count_nonzero(safe&(labels==i))) for i in zone_classes})
    evidence["semantic_face_skin_pixels"]=int(np.count_nonzero(labels==1))
    evidence["main_face_skin_pixels"]=int(np.count_nonzero(safe&(labels==1)))
    evidence["main_connected_skin_pixels"]=skin_component["pixels"]
    evidence["confident_face_skin_pixels"]=int(np.count_nonzero(strong_skin))
    evidence["main_skin_probability_quantiles"]=(
        [float(v) for v in np.quantile(zone_probability[safe],[0,.1,.5,.9,1])] if safe.any() else [])
    missing = [i for i in required if components[i]["pixels"]<8]
    blank = np.zeros(output_shape, np.float32)
    if missing:
        return blank, {**evidence,"status":"skipped", "reason":"missing_frontal_features", "missing_classes":missing}
    bad_layout=feature_layout(components)
    if bad_layout:
        return blank,{**evidence,"status":"skipped","reason":"implausible_feature_layout","layout_error":bad_layout}
    if np.count_nonzero(strong_skin) < 512:
        return blank, {**evidence,"status":"skipped", "reason":"insufficient_confident_face_skin"}
    # Protect actual semantic contours + enclosed skin holes, with a ROUND
    # margin. The former bounding boxes removed valid cheek skin in rectangles.
    try:
        semantic_alpha,protected,structure_info=_skin_structure(labels,safe,p[1],
            include_skin_zones=include_skin_zones,refine_eye_skin=refine_eye_skin)
    except ValueError:
        return blank,{**evidence,'status':'skipped','reason':'invalid_periocular_geometry'}
    evidence.update(structure_info)
    weight=np.clip((zone_probability-.5)/.45,0,1)
    weight=weight*weight*(3-2*weight) # continuous smoothstep, NOT calibration
    # Smoothing may attenuate but cannot increase weight/open hard boundaries.
    # Pillow GaussianBlur does not accept float F-mode images; use a
    # float-preserving 5-tap separable kernel, clipped by the original weight.
    padded=np.pad(weight,((0,0),(2,2)),mode='edge')
    horizontal=sum(c*padded[:,i:i+512] for i,c in enumerate((1,4,6,4,1)))/16
    padded=np.pad(horizontal,((2,2),(0,0)),mode='edge')
    smoothed=sum(c*padded[i:i+512,:] for i,c in enumerate((1,4,6,4,1)))/16
    weight=np.minimum(weight,smoothed)
    weighted=semantic_alpha*weight
    evidence["structural_skin_after_erosion"]=int(np.count_nonzero(semantic_alpha))
    evidence["weighted_skin_pixels_512"]=int(np.count_nonzero(weighted))
    evidence["weighted_skin_alpha_sum_512"]=float(weighted.sum())
    native=(output_shape[1],output_shape[0])
    projected=Image.fromarray(weighted).resize(native,Image.Resampling.BILINEAR)
    # Nearest projection of HARD exclusions also rejects low-confidence holes.
    support=Image.fromarray(((semantic_alpha>0)&(weight>0)).astype(np.uint8)).resize(native,Image.Resampling.NEAREST)
    cap=Image.fromarray(weight).resize(native,Image.Resampling.NEAREST)
    alpha=np.minimum(np.asarray(projected),np.asarray(cap)).copy()
    alpha[np.asarray(support)==0]=0
    hard_exclusion=Image.fromarray(protected.astype(np.uint8)).resize(native,Image.Resampling.NEAREST)
    evidence['hard_features_zero_at_native']=bool(not alpha[np.asarray(hard_exclusion)>0].any())
    if not evidence['hard_features_zero_at_native']:
        return blank,{**evidence,'status':'skipped','reason':'hard_feature_projection_leak'}
    if not alpha.any():
        return blank, {**evidence,"status":"skipped", "reason":"empty_protected_face_skin"}
    return alpha, {**evidence,"status":"candidate_only", "reason":"heuristic_frontal_face_guard",
                   "beard_moles_freckles_tattoos_protected":False}


def infer_face_allowance(rgb_roi, checkpoint, *, color_profile, explicit_research=False):
    """Separate CPU-only ONNX child, exits BEFORE loading the retouch generator.

    CPU parsing here is explicit, not an unannounced GPU fallback. The worker
    launcher/UI is deliberately not enabled before inference validation.
    """
    source = _research_gate(explicit_research,color_profile,rgb_roi)
    file = verified_file(checkpoint,PARSING)
    import onnxruntime as ort
    from PIL import Image
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(file),sess_options=options,providers=["CPUExecutionProvider"])
    inputs, outputs = session.get_inputs(), session.get_outputs()
    if len(inputs)!=1 or inputs[0].type!="tensor(float)" or inputs[0].shape!=[1,3,512,512] or not outputs:
        raise ValueError("Невідомий ONNX face-parsing контракт")
    # Native16 -> float -> per-channel bilinear resize; no uint8 quantization.
    rgb = source.astype(np.float32)/np.iinfo(source.dtype).max
    resized = np.stack([np.asarray(Image.fromarray(rgb[:,:,c]).resize((512,512),Image.Resampling.BILINEAR)) for c in range(3)],axis=0)
    tensor = (resized-np.array([.485,.456,.406],np.float32)[:,None,None])/np.array([.229,.224,.225],np.float32)[:,None,None]
    logits = session.run([outputs[0].name],{inputs[0].name:tensor[None].astype(np.float32)})[0]
    if logits.shape!=(1,19,512,512) or not np.isfinite(logits).all():
        raise ValueError("Некоректний вихід face parsing")
    scores = logits[0]-logits[0].max(axis=0,keepdims=True)
    exp = np.exp(scores)
    return face_allowance(exp/exp.sum(axis=0,keepdims=True),source.shape[:2])
