"""OFFLINE RESEARCH ADAPTERS, not a released retouch operation.

No download, fallback filter, automatic face detection, whitening or inpainting.
Call only in an isolated SHORT-LIVED process under the shared model lease; these
functions do not implement process lifetime themselves. Parsing and generator
must run in separate children. Real weights/inference/quality remain unvalidated.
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


def face_allowance(probabilities, output_shape):
    """Conservative *experimental* frontal-face guard from 19-way probabilities.

    Returns a soft allowance only INSIDE confidently parsed face skin (class 1).
    Features + uncertain pixels are eroded away, never expanded. Bilateral eyes,
    brows and lips must be present or the whole face is explicitly skipped.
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
    missing = [i for i in required if np.count_nonzero((labels==i)&(confidence>=.9)) < 8]
    blank = np.zeros(output_shape, np.float32)
    if missing:
        return blank, {"status":"skipped", "reason":"missing_frontal_features", "missing_classes":missing}
    safe = (labels==1)&(confidence>=.95)
    if np.count_nonzero(safe) < 512:
        return blank, {"status":"skipped", "reason":"insufficient_confident_face_skin"}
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
        return blank, {"status":"skipped", "reason":"empty_protected_face_skin"}
    return alpha, {"status":"candidate_only", "reason":"heuristic_frontal_face_guard",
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
