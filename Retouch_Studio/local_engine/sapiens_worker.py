"""2.0.35: one offline Sapiens2 request, then exit (all CPU/CUDA allocations).

Runs in the EXISTING Skin Compare venv, not the engine/SAM venv. Full-frame RGB
matches the user's comparison; native skin mask is clipped to selected alpha.
No OpenCV dependency, photo files, retouch, downloads or persistent GPU session.
"""
import base64
import io
import json
import os
from pathlib import Path
import sys
import time
from sapiens_runtime import BUNDLES, DEFAULT_MODEL, check_labels, offline, select_model, verify_bundle

MAX_PIXELS = 40_000_000


def progress(value): print('RS_WORKFLOW_PROGRESS:'+str(value), flush=True)


def decode(encoded, mode):
    from PIL import Image
    if not isinstance(encoded, str) or not encoded: raise ValueError('Порожнє RGB-фото або маска людини')
    with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True))) as image:
        if image.width*image.height > MAX_PIXELS: raise ValueError('Ліміт Sapiens2 — 40 Мп')
        return image.convert(mode)


def encode(image):
    stream = io.BytesIO(); image.save(stream, format='PNG')
    return base64.b64encode(stream.getvalue()).decode('ascii')


def project(probability, person):
    import numpy as np
    from PIL import Image
    probability = np.asarray(probability)
    if (probability.ndim != 2 or not np.isfinite(probability).all() or
            probability.min() < 0 or probability.max() > 1.000001):
        raise ValueError('Некоректні ймовірності Sapiens2')
    confidence = Image.fromarray(probability.astype(np.float32)).resize(person.size, Image.Resampling.BILINEAR)
    # Preserve even soft alpha: never enlarge an accepted person's ownership.
    return Image.fromarray(np.where(np.asarray(confidence) > .5, np.asarray(person), 0).astype(np.uint8))


def reply(mask, info):
    import numpy as np
    from PIL import Image
    width, height = mask.size
    scale = min(1, 1600/max(width, height))
    small = mask.resize((max(1,round(width*scale)), max(1,round(height*scale))), Image.Resampling.BOX)
    overlay = Image.new('RGBA', small.size, (0,200,255,0))
    overlay.putalpha(small.point(lambda v:int(v*.35)))
    arr = np.asarray(mask)
    cols, rows = min(96,width), min(96,height)
    ys, xs = np.arange(rows)*height//rows, np.arange(cols)*width//cols
    grid = np.logical_or.reduceat(np.logical_or.reduceat(arr>0,ys,axis=0),xs,axis=1)
    return {'kind':'skin', 'mask':encode(mask), 'overlay':encode(overlay),
        'width':width, 'height':height, 'empty':not bool(arr.any()),
        'maskCoverage':{'cols':cols,'rows':rows,'width':width,'height':height,
            'cells':[''.join('1' if value else '0' for value in row) for row in grid]},
        'skin_info':info}


def infer(rgb, person, key, model_root):
    # Only called in the short-lived child. No torch state in server/GUI.
    offline()
    import numpy as np
    from PIL import Image
    if rgb.mode != 'RGB' or person.mode != 'L' or rgb.size != person.size or not person.getbbox():
        raise ValueError('Потрібні оригінальне RGB й непорожня alpha людини того самого розміру')
    key = select_model(key)
    began = time.perf_counter()
    progress(5)
    folder, manifest = verify_bundle(model_root, key)
    verify_ms = (time.perf_counter()-began)*1000
    import torch
    from importlib.metadata import version
    if (torch.__version__ != '2.10.0+cu128' or version('torchvision') != '0.25.0+cu128'
            or version('transformers') != '5.26.0'):
        raise RuntimeError('Потрібне те саме середовище Skin Compare: torch 2.10.0+cu128, torchvision 0.25.0+cu128, transformers 5.26.0. SAM не змінюйте.')
    if not torch.cuda.is_available(): raise RuntimeError('CUDA недоступна. Прихованого CPU fallback немає.')
    torch.set_num_threads(2)
    torch.cuda.reset_peak_memory_stats()
    progress(20)
    started = time.perf_counter()
    from transformers import AutoImageProcessor, Sapiens2ForSemanticSegmentation
    model, loading = Sapiens2ForSemanticSegmentation.from_pretrained(str(folder), local_files_only=True,
        trust_remote_code=False, use_safetensors=True, dtype=torch.float16,
        attn_implementation='sdpa', output_loading_info=True)
    if any(loading.get(k) for k in ('missing_keys','unexpected_keys','mismatched_keys','error_msgs')):
        raise ValueError('Ключі checkpoint Sapiens2 не збігаються. Частково ініціалізована модель не використовується.')
    channels = check_labels(model.config)
    processor = AutoImageProcessor.from_pretrained(str(folder), local_files_only=True, trust_remote_code=False)
    if not np.allclose(processor.image_mean,[.485,.456,.406]) or not np.allclose(processor.image_std,[.229,.224,.225]):
        raise ValueError('Unexpected Sapiens2 normalization')
    # Same FULL FRAME preprocessing as successful comparison, not RGB cutout.
    inputs = processor(images=rgb, return_tensors='pt', size={'height':1024,'width':768},
        do_resize=True, do_pad=False, do_center_crop=False)
    tensor = inputs['pixel_values'].to(device='cuda')
    if tuple(tensor.shape) != (1,3,1024,768): raise ValueError('Unexpected Sapiens2 input shape')
    model = model.to(device='cuda',dtype=torch.float16).eval()
    torch.cuda.synchronize()
    load_ms = (time.perf_counter()-started)*1000
    progress(50)
    started = time.perf_counter()
    with torch.inference_mode(), torch.autocast('cuda',dtype=torch.float16):
        logits = model(tensor).logits
    if logits.ndim != 4 or logits.shape[0] != 1 or logits.shape[1] != 29 or not torch.isfinite(logits).all().item():
        raise ValueError('Invalid Sapiens2 logits')
    probability = torch.softmax(logits.float(), dim=1)[0,channels].sum(dim=0).clamp(0,1).cpu().numpy()
    torch.cuda.synchronize()
    inference_ms = (time.perf_counter()-started)*1000
    allocated, reserved = torch.cuda.max_memory_allocated(), torch.cuda.max_memory_reserved()
    progress(80)
    mask = project(probability, person)
    info = {'model':key, 'model_name':BUNDLES[key]['name'], 'repo':manifest['repo'],
        'revision':manifest['revision'], 'device':torch.cuda.get_device_name(), 'edited':False,
        'method':'sapiens2_fullframe_v1', 'threshold':.5, 'skin_channels':channels,
        'input_size':[768,1024], 'context':'original_full_frame', 'person_alpha_clipped':True,
        'skin_pixels':int(np.count_nonzero(np.asarray(mask))),
        'verify_ms':round(verify_ms,1), 'load_prepare_ms':round(load_ms,1), 'inference_ms':round(inference_ms,1),
        'peak_allocated_mib':round(allocated/1048576,1), 'peak_reserved_mib':round(reserved/1048576,1),
        'unload_policy':'process_exit_before_next_job', 'idle_unload_seconds':60,
        'protection':'Eyes/brows/beard not protected; no retouching'}
    # CUDA references are not reused: parent waits for this PROCESS to exit.
    progress(95)
    return reply(mask, info)


def main():
    runtime = os.environ.get('RS_SAPIENS_RUNTIME','')
    if (sys.version_info[:2] != (3,12) or not runtime or
            Path(sys.prefix).resolve() != (Path(runtime)/'venv').resolve()):
        raise RuntimeError('Запустіть Sapiens2 через плагін у вже перевіреному Skin Compare venv, не SAM Python.')
    offline()
    payload = json.loads(sys.stdin.buffer.read(256*1024*1024+1))
    if payload.get('op') != 'skin': raise ValueError('Sapiens2 worker accepts skin only')
    key = select_model(payload.get('skin_model',DEFAULT_MODEL))
    rgb, person = decode(payload.get('jpeg'),'RGB'), decode(payload.get('mask'),'L')
    result = infer(rgb,person,key,os.environ['RS_SAPIENS_MODELS'])
    print('RS_WORKFLOW_RESULT:'+json.dumps(result,ensure_ascii=True,allow_nan=False),flush=True)


if __name__ == '__main__':
    try: main()
    except Exception as error:
        # No traceback, request, source RGB, tokens or photo paths in logs.
        message = str(error) if isinstance(error,(ValueError,RuntimeError,FileNotFoundError)) else type(error).__name__
        if 'out of memory' in message.lower(): message = 'CUDA out of memory. Закрийте інші GPU-програми або явно оберіть Sapiens2 0.4B. Автозаміни немає.'
        if any(x in message for x in ('http', ':\\', ':/', '/home/', '/tmp/')): message = type(error).__name__+': Sapiens2 load/inference failed'
        print('Sapiens2: '+message[:700], file=sys.stderr,flush=True)
        sys.exit(1)
