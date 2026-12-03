"""Retouch Studio 2.0.0: CPU comparison of existing RTMDet and BiRefNet ONNX files."""
import sys, json
from pathlib import Path
import cv2
import numpy as np
import onnxruntime as ort


def load_bgr(path):
    img = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError('Could not read working photo')
    return img


def session(path):
    return ort.InferenceSession(str(path), providers=['CPUExecutionProvider'])


def rtm(sess, image, on_instance=None):
    h, w = image.shape[:2]
    scale = min(640 / w, 640 / h)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    canvas = np.full((640, 640, 3), 114, np.uint8)
    canvas[:nh, :nw] = cv2.resize(image, (nw, nh), interpolation=cv2.INTER_LINEAR)
    data = (canvas.astype(np.float32) - np.array([103.53, 116.28, 123.675], np.float32)) / np.array([57.375, 57.12, 58.395], np.float32)
    dets, labels, masks = sess.run(None, {sess.get_inputs()[0].name: np.ascontiguousarray(data.transpose(2, 0, 1)[None])})
    dets, labels = np.asarray(dets)[0], np.asarray(labels)[0]
    masks = np.asarray(masks)
    if masks.ndim == 4: masks = masks[0]
    if dets.ndim != 2 or dets.shape[1] < 5 or labels.ndim != 1 or masks.ndim != 3 or not (len(dets)==len(labels)==len(masks)):
        raise ValueError(f'Unexpected RTM outputs: {dets.shape}, {labels.shape}, {masks.shape}')
    union = np.zeros((h, w), dtype=bool)
    count = 0
    for det, label, mask in zip(dets, labels, masks):
        if int(label) != 0 or not np.isfinite(det[4]) or float(det[4]) < .30: continue
        if mask.shape != (640, 640) or not np.isfinite(mask).all():
            raise ValueError('Unexpected or non-finite RTM mask')
        instance = cv2.resize(mask[:nh, :nw], (w, h), interpolation=cv2.INTER_LINEAR) > .5
        union |= instance
        count += 1
        if on_instance is not None: on_instance(count, float(det[4]), instance)
    return union, f'person instances >=0.30: {count}; mask threshold >0.5; simple union'


def biref(sess, image, raw_path=None):
    h, w = image.shape[:2]
    rgb = cv2.cvtColor(cv2.resize(image, (1024,1024)), cv2.COLOR_BGR2RGB).astype(np.float32)/255
    rgb = (rgb - np.array([.485,.456,.406], np.float32)) / np.array([.229,.224,.225], np.float32)
    arr = np.asarray(sess.run(None, {sess.get_inputs()[0].name: np.ascontiguousarray(rgb.transpose(2,0,1)[None])})[0])
    if arr.shape != (1,1,1024,1024) or not np.isfinite(arr).all():
        raise ValueError(f'Unexpected BiRefNet output: {arr.shape}')
    arr = arr[0,0]
    if raw_path is not None: np.save(raw_path, arr.astype(np.float32), allow_pickle=False)
    lo, hi = float(arr.min()), float(arr.max())
    if lo < 0 or hi > 1: arr = 1 / (1 + np.exp(-np.clip(arr, -80, 80)))
    return cv2.resize(arr, (w,h), interpolation=cv2.INTER_LINEAR) >= .5, f'foreground (not people-only), threshold 0.5; raw range {lo:.3f}..{hi:.3f}'


def main():
    kind, path, image_path, output = sys.argv[1:]
    if not Path(path).is_file(): raise FileNotFoundError('Model missing: ' + path)
    image=load_bgr(image_path); sess=session(path)
    instances=[]
    instance_dir=Path(output+'.instances')
    if kind == 'BiRefNet':
        mask,note = biref(sess,image,output+'.raw.npy')
    else:
        instance_dir.mkdir()
        def save_instance(n,score,instance):
            if n > 20: return  # union still includes all; only first 20 saved
            ok, data=cv2.imencode('.png',instance.astype(np.uint8)*255)
            if not ok: raise ValueError('Instance PNG encode failed')
            with (instance_dir/f'{n:03d}.png').open('xb') as f:f.write(data.tobytes())
            instances.append({'id':n,'score':score,'file':f'{n:03d}.png'})
        mask,note=rtm(sess,image,save_instance)
        (instance_dir/'instances.json').write_text(json.dumps(instances,ensure_ascii=False,indent=2),encoding='utf-8')
    ok, enc=cv2.imencode('.png', mask.astype(np.uint8)*255)
    if not ok: raise ValueError('PNG encode failed')
    with open(output,'xb') as f: f.write(enc.tobytes())
    print(note, flush=True)

if __name__=='__main__': main()
