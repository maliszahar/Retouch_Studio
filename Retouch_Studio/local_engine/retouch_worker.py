"""Experimental Photoshop face retouch: one stage/model per exited child.

JPEG is used ONLY to locate the face. All corrections use native RGB8/RGB16
from Photoshop, never a JPEG round-trip. No photo/model writes or downloads.
Body retouch and identity-mark preservation are not implemented/claimed.
"""
import base64
import json
import io
import os
import sys

import numpy as np
from retouch_core import _rgb, _unit, strength, blend_unit, composite_unit
from retouch_runtime import MODES, STAGES

MAX_ROI = 1_500_000
PARSER = {'size': 55361505, 'sha256': '18c44e06b77e47da86fe2b48fac78e0ccbd0b5241c829f9487ebf7fd4a6389e6'}


def pack(value):
    a = np.ascontiguousarray(value)
    return base64.b64encode(a.tobytes()).decode('ascii')


def unpack(text, dtype, shape):
    count = int(np.prod(shape))
    size = count * np.dtype(dtype).itemsize
    if not isinstance(text, str) or len(text) != 4*((size+2)//3):
        raise ValueError('Обрізаний native буфер ретуші')
    raw = base64.b64decode(text, validate=True)
    if len(raw) != size: raise ValueError('Інший розмір native буфера')
    return np.frombuffer(raw, dtype=dtype).reshape(shape).copy()


def geometry(p):
    w, h, depth = p.get('width'), p.get('height'), p.get('depth')
    if type(w) is not int or type(h) is not int or min(w,h) < 128 or w*h > MAX_ROI or type(depth) is not int or depth not in (8,16):
        raise ValueError('Потрібен native ROI RGB8/16 від 128 px, до 1.5 Мп')
    if p.get('profile') != 'sRGB IEC61966-2.1':
        raise ValueError('Тест моделей потребує sRGB IEC61966-2.1; профіль не конвертується автоматично. Працюйте на окремій sRGB копії фото.')
    return h, w, '<u2' if depth == 16 else 'u1'


def alpha_from(p, key, shape):
    return _unit(unpack(p[key], '<f4', shape), shape, key)


def image_png(text, shape=None):
    from PIL import Image
    raw = base64.b64decode(text, validate=True)
    with Image.open(io.BytesIO(raw)) as image:
        if image.format != 'PNG' or image.mode != 'L' or image.width*image.height > 40_000_000:
            raise ValueError('Потрібна PNG L маска до 40 Мп')
        if shape and (image.height,image.width) != shape: raise ValueError('Геометрія масок не збігається')
        return np.array(image, dtype=np.uint8)


def png(mask):
    from PIL import Image
    stream = io.BytesIO(); Image.fromarray(mask).save(stream, format='PNG')
    return base64.b64encode(stream.getvalue()).decode('ascii')


def prepare(p, detector=None):
    """Auto detection proposes geometry, NEVER authorizes skin pixels."""
    from people_worker import decode, png
    import cv2
    from retouch_candidate import GENERATOR, verified_file
    from retouch_local import LOCAL
    mode = p.get('mode')
    if mode not in MODES: raise ValueError('Невідомий режим ретуші')
    if mode == 'soft_local' and p.get('consent') is not True:
        raise ValueError('Для local моделі окремо дозвольте синтез дефектів і підтвердьте умови ваг')
    weights = json.loads(os.environ.get('RS_RETOUCH_WEIGHTS', '{}'))
    required = [('parser', PARSER)]
    if mode == 'abpn': required.append(('generator', GENERATOR))
    if mode == 'soft_local': required.append(('local', LOCAL))
    if detector is None:
        for key, spec in required:
            try: verified_file(weights.get(key, ''), spec)
            except (ValueError, OSError):
                raise ValueError('Немає перевірених ваг ' + key + '. У блоці ретуші натисніть кнопку вибору відповідних наявних ваг. Нічого не видаляйте.') from None
    rgb = decode(p['jpeg'], 'RGB'); shape = rgb.shape[:2]
    def mask_read(text):
        mask = decode(text, 'L')
        if mask.shape != shape: raise ValueError('Геометрія масок не збігається')
        return mask
    person = mask_read(p['mask']); skin = mask_read(p['skin'])
    peers = p.get('peers', [])
    if not isinstance(peers, list) or len(peers) > 16: raise ValueError('Некоректні сусідні маски')
    other = np.zeros(shape, np.uint8)
    for text in peers: other = np.maximum(other, mask_read(text))
    scale = min(1., 1600/max(shape))
    small = cv2.resize(rgb, (max(1,round(shape[1]*scale)), max(1,round(shape[0]*scale))))
    if detector is None:
        cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
        if cascade.empty(): raise ValueError('У runtime відсутній стандартний OpenCV frontal face detector')
        detector = lambda image: cascade.detectMultiScale(cv2.cvtColor(image, cv2.COLOR_RGB2GRAY), scaleFactor=1.1, minNeighbors=6, minSize=(64,64))
    boxes = detector(small); owned = []
    for x,y,w,h in boxes:
        x,y,w,h = (int(round(float(v)/scale)) for v in (x,y,w,h))
        cx,cy = min(shape[1]-1,x+w//2), min(shape[0]-1,y+h//2)
        if min(cx,cy) < 0 or person[cy,cx] == 0 or other[cy,cx] > 0: continue
        if np.count_nonzero(skin[max(0,y):min(shape[0],y+h), max(0,x):min(shape[1],x+w)]) < 128: continue
        owned.append((x,y,w,h))
    if len(owned) != 1:
        raise ValueError('Для вибраної людини потрібно одне впевнено знайдене фронтальне обличчя. Зараз: ' + str(len(owned)) + '. Ретуш не застосовано; маски збережено.')
    x,y,w,h = owned[0]
    roi = [max(0,x-round(w*.3)), max(0,y-round(h*.4)), min(shape[1],x+round(w*1.3)), min(shape[0],y+round(h*1.25))]
    x0,y0,x1,y1 = roi
    if min(x1-x0,y1-y0) < 128 or (x1-x0)*(y1-y0) > MAX_ROI:
        raise ValueError('Автоматична ROI має бути від 128 px, до 1.5 Мп; масштабування оригіналу вимкнено')
    sl = np.s_[y0:y1,x0:x1]
    ownership = np.minimum(person[sl], skin[sl]).copy(); ownership[other[sl]>0] = 0
    if not ownership.any(): raise ValueError('Порожня шкіра після виключення сусідніх людей')
    return {'roi':roi, 'ownership':png(ownership), 'source_size':[shape[1],shape[0]], 'detection':'OpenCV frontal face proposal; semantic guard follows'}


def parse(source, weights):
    from retouch_candidate import verified_file, face_allowance
    import torch
    from retouch_parsing_vendor.face_bisenet import BiSeNet
    file = verified_file(weights['parser'], PARSER)
    torch.set_num_threads(2)
    model = BiSeNet(19, backbone_name='resnet18')
    model.load_state_dict(torch.load(str(file), map_location='cpu', weights_only=True), strict=True)
    model = model.cpu().eval()
    tensor = torch.from_numpy(source.astype(np.float32).transpose(2,0,1).copy())[None]/np.iinfo(source.dtype).max
    tensor = torch.nn.functional.interpolate(tensor, (512,512), mode='bilinear', align_corners=False)
    mean = torch.tensor([.485,.456,.406])[None,:,None,None]
    std = torch.tensor([.229,.224,.225])[None,:,None,None]
    with torch.inference_mode(): logits = model((tensor-mean)/std)[0]
    if tuple(logits.shape) != (1,19,512,512) or not torch.isfinite(logits).all().item(): raise ValueError('Некоректний вихід face parser')
    prob = torch.softmax(logits.float(), dim=1)[0].numpy()
    alpha, guard = face_allowance(prob, source.shape[:2], include_skin_zones=True, refine_eye_skin=True)
    model_alpha, model_guard = face_allowance(prob, source.shape[:2])
    if guard['status'] != 'candidate_only' or model_guard['status'] != 'candidate_only':
        raise ValueError('Захист обличчя відхилив ретуш: ' + str(guard.get('reason')) + ' / ' + str(model_guard.get('reason')))
    return alpha, np.minimum(alpha, model_alpha), guard


def run(p):
    op = p.get('op')
    if op not in STAGES: raise ValueError('Невідомий етап ретуші')
    if p.get('mode') not in MODES: raise ValueError('Невідомий режим ретуші')
    if op == 'retouch_prepare': return prepare(p)
    h,w,dtype = geometry(p); shape = (h,w)
    source = _rgb(unpack(p['native'], dtype, (h,w,3)))
    weights = json.loads(os.environ.get('RS_RETOUCH_WEIGHTS', '{}'))
    if op == 'retouch_parse':
        alpha, model_alpha, guard = parse(source, weights)
        cap = image_png(p['ownership'], shape).astype(np.float32)/255
        alpha = np.minimum(alpha,cap); model_alpha = np.minimum(model_alpha,cap)
        if not alpha.any() or not model_alpha.any(): raise ValueError('Порожня захищена шкіра цієї людини')
        return {'alpha':pack(alpha.astype('<f4')), 'model_alpha':pack(model_alpha.astype('<f4')), 'guard':guard}
    alpha = alpha_from(p, 'alpha', shape)
    if op == 'retouch_detect':
        from retouch_local import detect_defects, defect_holes
        probability, _ = detect_defects(source, weights['local'], color_profile=p['profile'], consent=p.get('consent') is True)
        holes, _ = defect_holes(probability, alpha)
        return {'holes':pack(holes.astype('<f4'))}
    unit = source.astype(np.float32)/np.iinfo(source.dtype).max
    if op == 'retouch_inpaint':
        from retouch_local import inpaint_defects
        holes = alpha_from(p, 'holes', shape)
        if (holes[alpha==0] != 0).any() or np.count_nonzero(holes) > .2*np.count_nonzero(alpha): raise ValueError('Дефекти порушили захисну маску')
        target, _ = inpaint_defects(source, holes, weights['local'], color_profile=p['profile'], consent=p.get('consent') is True, return_unit=True)
        return {'target':pack(target.astype('<f4'))}
    if op == 'retouch_blend':
        from retouch_candidate import infer_blend_map
        target = blend_unit(unit, infer_blend_map(source, weights['generator'], color_profile=p['profile'], explicit_research=True))
        target[alpha==0] = unit[alpha==0]
        return {'target':pack(target.astype('<f4'))}
    from retouch_texture import soften_skin
    target = unpack(p['target'], '<f4', (h,w,3)) if p.get('target') else unit
    _unit(target, source.shape, 'model target')
    if not np.array_equal(target[alpha==0], unit[alpha==0]): raise ValueError('Модель змінила захищені пікселі')
    if p['mode'] != 'abpn':
        target, _ = soften_skin(source, alpha, texture=strength(p.get('texture',.9)), fine_lines=strength(p.get('lines',.75)), corrected_unit=target)
    rendered = composite_unit(source, target, alpha, strength(p['amount']))
    if not np.array_equal(rendered[alpha==0], source[alpha==0]): raise ValueError('Порушено ізоляцію ретуші')
    return {'rendered':pack(rendered), 'support':pack((alpha>0).astype('u1')*255),
            'changed':int(np.count_nonzero(np.any(rendered!=source,axis=2))), 'outside_unchanged':True}


def main():
    from sapiens_runtime import offline
    offline()
    payload = json.loads(sys.stdin.buffer.readline(64*1024*1024+1))
    result = run(payload)
    print('RS_WORKFLOW_RESULT:' + json.dumps(result, separators=(',',':')), flush=True)


if __name__ == '__main__':
    try: main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
