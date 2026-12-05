"""Skin Compare 1.0.0: one model per offline subprocess; never saves source RGB."""
import json
from pathlib import Path
import sys
import time

from core import HERE, MODEL_ROOT, MODELS, VERSION, check_sapiens_labels, crop_bounds, offline, verify_bundle, read_person_alpha


CURRENT_STAGE = 'startup'

def stage(value):
    global CURRENT_STAGE
    CURRENT_STAGE = value
    print('RS_SKIN_STAGE:' + value, flush=True)


def prepare_pyrafuse(image):
    import numpy as np
    from PIL import Image
    array = np.asarray(image.resize((448, 448), Image.Resampling.BILINEAR), dtype=np.float32) / 255
    array = (array - np.array([.485, .456, .406], np.float32)) / np.array([.229, .224, .225], np.float32)
    return np.ascontiguousarray(array.transpose(2, 0, 1)[None])


def project_mask(probability, alpha, box):
    import numpy as np
    from PIL import Image
    if probability.ndim != 2 or not np.isfinite(probability).all() or probability.min() < 0 or probability.max() > 1.000001:
        raise ValueError('Invalid probabilities')
    left, top, right, bottom = box
    resized = Image.fromarray(probability.astype(np.float32)).resize((right-left, bottom-top), Image.Resampling.BILINEAR)
    original_alpha = np.array(alpha)
    result = np.zeros(original_alpha.shape, np.uint8)
    result[top:bottom, left:right] = np.where(np.asarray(resized) > .5, original_alpha[top:bottom, left:right], 0)
    return Image.fromarray(result)


def run(request):
    import os
    if sys.version_info[:2] != (3, 12) or Path(sys.prefix).resolve() != (HERE / 'runtime/venv').resolve():
        raise RuntimeError('Use this test runtime/venv Python 3.12, not SAM or plugin Python')
    key = request['model']
    if key not in MODELS: raise ValueError('Unknown model')
    result_dir = Path(request['result_dir']).resolve()
    if result_dir.parent != (HERE / 'results').resolve() or not result_dir.is_dir():
        raise ValueError('Invalid result folder')
    if result_dir.is_symlink() or (hasattr(result_dir, 'is_junction') and result_dir.is_junction()):
        raise ValueError('Result folder cannot be a link')
    stage('verify')
    started = time.perf_counter()
    if not (MODEL_ROOT / key / 'verified.json').is_file():
        raise ValueError('Model not downloaded/verified. Run 2_DOWNLOAD_MODELS.bat first.')
    folder, manifest = verify_bundle(MODEL_ROOT, key)
    verify_ms = (time.perf_counter()-started)*1000
    # Network is disabled before importing inference libraries or deserializing.
    offline()
    import numpy as np
    from PIL import Image, ImageOps
    import torch
    import torchvision
    if torch.__version__ != '2.10.0+cu128' or torchvision.__version__ != '0.25.0+cu128':
        raise RuntimeError('Wrong Torch/CUDA pair: reinstall this isolated test, not SAM')
    if not torch.cuda.is_available(): raise RuntimeError('CUDA unavailable; CPU fallback is not used')
    torch.set_num_threads(2)
    free_before, total = torch.cuda.mem_get_info()
    torch.cuda.reset_peak_memory_stats()
    with Image.open(request['photo']) as source:
        if source.width * source.height > 40_000_000: raise ValueError('Photo exceeds 40 MP')
        rgb = ImageOps.exif_transpose(source).convert('RGB')
    if request.get('alpha'):
        alpha = read_person_alpha(request['alpha'], rgb.size)
        box = crop_bounds(alpha)
    else:
        alpha = Image.new('L', rgb.size, 255)
        box = (0, 0, rgb.width, rgb.height)
    image = rgb.crop(box)
    stage('load')
    start = time.perf_counter()
    if key == 'pyrafuse_base':
        from pyrafuse import load_pretrained
        checkpoint = folder / 'base'
        cfg = json.loads((checkpoint / 'config.json').read_text())
        if cfg.get('encoder_type') != 'dinov3' or cfg.get('num_classes') != 3 or cfg.get('image_size') != 448:
            raise ValueError('Unexpected PyraFuse Base architecture/input contract')
        if not (checkpoint / 'ema.pt').is_file(): raise ValueError('EMA required for this comparison')
        model = load_pretrained(checkpoint, device='cpu', use_ema=True, local_files_only=True, token=False)
        model = model.to(device='cuda', dtype=torch.float16).eval()
        tensor = torch.from_numpy(prepare_pyrafuse(image)).to(device='cuda')
        skin_ids, classes = [2], 3
        preprocessing = 'RGB 448x448 bilinear /255 ImageNet; EMA'
    else:
        from transformers import AutoImageProcessor, Sapiens2ForSemanticSegmentation
        model, loading = Sapiens2ForSemanticSegmentation.from_pretrained(str(folder), local_files_only=True,
            trust_remote_code=False, use_safetensors=True, dtype=torch.float16,
            attn_implementation='sdpa', output_loading_info=True)
        if any(loading.get(k) for k in ('missing_keys', 'unexpected_keys', 'mismatched_keys', 'error_msgs')):
            raise ValueError('Sapiens2 checkpoint keys mismatch; refusing partially initialized model')
        skin_ids, classes = check_sapiens_labels(model.config), 29
        processor = AutoImageProcessor.from_pretrained(str(folder), local_files_only=True, trust_remote_code=False)
        if not np.allclose(processor.image_mean, [.485, .456, .406]) or not np.allclose(processor.image_std, [.229, .224, .225]):
            raise ValueError('Unexpected Sapiens2 RGB normalization')
        inputs = processor(images=image, return_tensors='pt', size={'height': 1024, 'width': 768},
            do_resize=True, do_pad=False, do_center_crop=False)
        tensor = inputs['pixel_values'].to(device='cuda')
        if tuple(tensor.shape) != (1, 3, 1024, 768): raise ValueError('Unexpected Sapiens2 input shape')
        model = model.to(device='cuda', dtype=torch.float16).eval()
        preprocessing = 'Official Transformers processor RGB/ImageNet 1024x768 stretch; no padding/crop'
    torch.cuda.synchronize()
    load_prepare_ms = (time.perf_counter()-start)*1000
    stage('inference')
    start = time.perf_counter()
    with torch.inference_mode(), torch.autocast('cuda', dtype=torch.float16):
        output = model(tensor)
        logits = output if key == 'pyrafuse_base' else output.logits
    if logits.ndim != 4 or logits.shape[0] != 1 or logits.shape[1] != classes or not torch.isfinite(logits).all().item():
        raise ValueError('Invalid model logits')
    probability = torch.softmax(logits.float(), dim=1)[0, skin_ids].sum(dim=0).clamp(0, 1).cpu().numpy()
    torch.cuda.synchronize()
    inference_ms = (time.perf_counter()-start)*1000
    allocated, reserved = torch.cuda.max_memory_allocated(), torch.cuda.max_memory_reserved()
    stage('export_mask')
    mask = project_mask(probability, alpha, box)
    filename = key + '.png'
    with (result_dir / filename).open('xb') as stream: mask.save(stream, format='PNG')
    from importlib.metadata import version
    packages = {name: version(name) for name in ['transformers', 'pyrafuse', 'huggingface-hub', 'timm', 'safetensors']}
    return {'ok': True, 'packages': packages, 'version': VERSION, 'model': key, 'repo': manifest['repo'], 'revision': manifest['revision'],
        'mask': filename, 'width': rgb.width, 'height': rgb.height, 'crop': list(box),
        'threshold': .5, 'skin_channels': skin_ids, 'precision': 'FP16 weights / autocast, FP32 softmax',
        'preprocessing': preprocessing, 'gpu': torch.cuda.get_device_name(),
        'torch': torch.__version__, 'verify_ms': round(verify_ms, 1),
        'load_prepare_ms': round(load_prepare_ms, 1), 'inference_ms': round(inference_ms, 1),
        'peak_allocated_mib': round(allocated / 1048576, 1), 'peak_reserved_mib': round(reserved / 1048576, 1),
        'free_before_mib': round(free_before / 1048576, 1), 'total_vram_mib': round(total / 1048576, 1),
        'scope': 'local experimental single run, no ground truth, not an accuracy score; eyes/brows/beard not protected'}


if __name__ == '__main__':
    try:
        payload = json.loads(sys.stdin.buffer.read(32769))
        result = run(payload)
    except Exception as error:
        # No traceback/request/photo paths/tokens in the report.
        name = type(error).__name__
        message = str(error) if isinstance(error, (ValueError, RuntimeError)) and not isinstance(error, OSError) else name
        if 'out of memory' in message.lower(): message = 'CUDA out of memory. Close other GPU programs; no fallback or model downgrade used.'
        # Avoid serializing library messages that might contain local paths or URLs.
        if any(x in message for x in ('http', ':\\', ':/', '/home/', '/tmp/')): message = name + ': model load/inference failed; no photo or token logged.'
        result = {'ok': False, 'version': VERSION, 'error_type': name, 'stage': CURRENT_STAGE, 'error': message[:500]}
    print('RS_SKIN_RESULT:' + json.dumps(result, ensure_ascii=True, allow_nan=False), flush=True)
    sys.exit(0 if result['ok'] else 1)
