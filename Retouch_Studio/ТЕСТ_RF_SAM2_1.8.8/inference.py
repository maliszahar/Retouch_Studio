"""CPU-only, independent experiments; no image edits or full multi-person pipeline."""
import numpy as np
import onnxruntime as ort
from PIL import Image
from models import verify

MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


def session(name):
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = min(4, __import__('os').cpu_count() or 1)
    return ort.InferenceSession(str(verify(name)), sess_options=opts, providers=['CPUExecutionProvider'])


def tensor(image, size):
    x = np.asarray(image.resize((size, size), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0
    return ((x - MEAN) / STD).transpose(2, 0, 1)[None].astype(np.float32)


def upsample_logits(logits, wh):
    return np.asarray(Image.fromarray(np.asarray(logits, dtype=np.float32)).resize(wh, Image.Resampling.BILINEAR)) > 0


def intersection_over_union(a, b):
    return np.logical_and(a,b).sum() / max(1, np.logical_or(a,b).sum())


def select_rf(sess, img, point):
    w,h = img.size
    inp = {sess.get_inputs()[0].name: tensor(img, 432)}
    dets, labels, masks = sess.run(['dets','labels','masks'], inp)
    dets, labels, masks = dets[0], labels[0], masks[0]
    if dets.ndim != 2 or dets.shape[1] != 4 or labels.ndim != 2 or labels.shape[1] <= 1 or masks.ndim != 3 or not (len(dets)==len(labels)==len(masks)):
        raise ValueError(f'Unexpected RF-DETR shapes: {dets.shape} {labels.shape} {masks.shape}')
    x,y = point
    candidates=[]
    for i in range(len(dets)):
        logit = float(labels[i,1])
        if not np.isfinite(logit): continue
        score = float(1/(1+np.exp(-np.clip(logit,-80,80))))
        if score < 0.30: continue
        mask = upsample_logits(masks[i], (w,h))
        if mask[y,x]:
            cx,cy,bw,bh = dets[i]
            box=(float((cx-bw/2)*w),float((cy-bh/2)*h),float((cx+bw/2)*w),float((cy+bh/2)*h))
            candidates.append((score,mask,box))
    if not candidates: raise ValueError('RF-DETR: no person mask contains the clicked point')
    candidates.sort(key=lambda c:-c[0])
    for candidate in candidates[1:]:
        if intersection_over_union(candidates[0][1], candidate[1]) < 0.85:
            raise ValueError('RF-DETR: multiple different person masks contain the clicked point')
    return candidates[0], len(candidates)


class SAM2:
    def __init__(self, img):
        self.encoder=session('sam2.1_hiera_tiny_encoder.onnx')
        self.decoder=session('sam2.1_hiera_tiny_decoder.onnx')
        self.w,self.h=img.size
        names=['high_res_feats_0','high_res_feats_1','image_embed']
        values=self.encoder.run(names, {'image':tensor(img,1024)})
        self.feats=dict(zip(names,values))

    def predict(self, point, box=None):
        coords=[]; labels=[]
        if box is not None:
            x1,y1,x2,y2=box
            x1=max(0,min(self.w,x1));x2=max(0,min(self.w,x2))
            y1=max(0,min(self.h,y1));y2=max(0,min(self.h,y2))
            if x2<=x1 or y2<=y1: raise ValueError('Invalid RF-DETR box')
            coords.extend([(x1,y1),(x2,y2)]);labels.extend([2,3])
        coords.append(point);labels.append(1)
        pc=np.asarray(coords,dtype=np.float32) * np.array([1024/self.w, 1024/self.h],dtype=np.float32)
        inputs={**self.feats,'point_coords':pc[None], 'point_labels':np.asarray([labels],dtype=np.float32),
                'mask_input':np.zeros((1,1,256,256),dtype=np.float32), 'has_mask_input':np.zeros((1,),dtype=np.float32)}
        masks, scores = self.decoder.run(['masks','iou_predictions'],inputs)
        if masks.ndim!=4 or scores.ndim!=2 or masks.shape[0]!=1 or scores.shape[0]!=1 or masks.shape[1]!=scores.shape[1] or not np.isfinite(scores).all() or not np.isfinite(masks).all():
            raise ValueError(f'Unexpected SAM2 shapes: {masks.shape}, {scores.shape}')
        k=int(np.argmax(scores[0]));mask=upsample_logits(masks[0,k],(self.w,self.h))
        return mask,float(scores[0,k])
