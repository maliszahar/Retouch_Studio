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


def largest_component(mask):
    """4-connected semantic component, no OpenCV/SciPy dependency."""
    remaining=np.array(mask,dtype=bool,copy=True)
    h,w=remaining.shape
    best={"pixels":0,"box":None,"center":None}
    for y,x in zip(*np.nonzero(remaining)):
        if not remaining[y,x]:continue
        todo=[(int(y),int(x))];remaining[y,x]=False
        count=sx=sy=0;x0=x1=int(x);y0=y1=int(y)
        while todo:
            yy,xx=todo.pop();count+=1;sx+=xx;sy+=yy
            x0=min(x0,xx);x1=max(x1,xx);y0=min(y0,yy);y1=max(y1,yy)
            for ny,nx in ((yy-1,xx),(yy+1,xx),(yy,xx-1),(yy,xx+1)):
                if 0<=ny<h and 0<=nx<w and remaining[ny,nx]:
                    remaining[ny,nx]=False;todo.append((ny,nx))
        if count>best["pixels"]:
            best={"pixels":count,"box":[x0,y0,x1+1,y1+1],"center":[sx/count,sy/count]}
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


def face_allowance(probabilities, output_shape):
    """Conservative *experimental* frontal-face guard from 19-way probabilities.

    Returns a soft allowance only INSIDE confidently parsed face skin (class 1).
    Features + uncertain pixels are eroded away, never expanded. Bilateral eyes,
    brows and lips must form plausible connected components or the face is skipped.
    Feature confidence does not authorize effects: entire feature boxes are
    protected even at low posterior; face skin still requires p >= .95.
    These are heuristics, not a calibrated confidence/pose/occlusion detector.
    Beard, moles, freckles and tattoos are NOT identified by these 19 classes.
    """
    from PIL import Image, ImageFilter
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
    # real-photo brows/eyes; face skin permission stays p>=.95 below.
    evidence={"guard_version":"semantic_geometry_v2","skin_min_confidence":.95,
              "feature_presence":"argmax_connected_components_not_posterior_090",
              "feature_stats":{},"protected_box_margin_512":6}
    for i in required:
        where=labels==i
        evidence["feature_stats"][str(i)]={
            "argmax_pixels":int(np.count_nonzero(where)),"component_pixels":components[i]["pixels"],
            "pixels_at_090":int(np.count_nonzero(where&(confidence>=.9))),
            "max_probability":float(p[i][where].max()) if where.any() else None}
    safe = (labels==1)&(confidence>=.95)
    evidence["confident_face_skin_pixels"]=int(np.count_nonzero(safe))
    missing = [i for i in required if components[i]["pixels"]<8]
    blank = np.zeros(output_shape, np.float32)
    if missing:
        return blank, {**evidence,"status":"skipped", "reason":"missing_frontal_features", "missing_classes":missing}
    bad_layout=feature_layout(components)
    if bad_layout:
        return blank,{**evidence,"status":"skipped","reason":"implausible_feature_layout","layout_error":bad_layout}
    if np.count_nonzero(safe) < 512:
        return blank, {**evidence,"status":"skipped", "reason":"insufficient_confident_face_skin"}
    # Extra hard protection around complete feature boxes (including spaces
    # between uncertain feature pixels), not only argmax feature pixels.
    for component in components.values():
        x0,y0,x1,y1=component["box"]
        safe[max(0,y0-6):min(512,y1+6),max(0,x0-6):min(512,x1+6)]=False
    safe[:4,:] = False; safe[-4:,:] = False
    safe[:,:4] = False; safe[:,-4:] = False
    image = Image.fromarray(safe.astype(np.uint8)*255)
    # erode allowance 4px in 512-space; feather INWARD, never open protected skin
    eroded = image.filter(ImageFilter.MinFilter(9))
    soft = np.minimum(np.asarray(eroded), np.asarray(eroded.filter(ImageFilter.GaussianBlur(2))))
    projected = Image.fromarray(soft).resize((output_shape[1],output_shape[0]),Image.Resampling.BILINEAR)
    support = Image.fromarray(np.asarray(eroded)).resize((output_shape[1],output_shape[0]),Image.Resampling.NEAREST)
    alpha = np.asarray(projected).astype(np.float32)/255
    alpha[np.asarray(support)==0] = 0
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
