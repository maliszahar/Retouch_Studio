"""Retouch Studio 2.0.33: additive, human-reviewed box proposals in native pixels.

Never replace a person's mask with the box output. Keep every existing alpha
byte; propose only previously unowned BiRefNet pixels with ONE matched claimant.
No dilation, nearest-person guessing, photos, or automatic application.
"""
import cv2
import numpy as np
from people_worker import mask_reply, coverage_reply, png
from perf_trace import span, emit


def build_additions(general, ids, composed, candidates):
    if candidates.dtype != np.bool_ or candidates.ndim != 3 or len(candidates)>4 or len(candidates)!=len(ids) or len(composed)!=len(ids):
        raise ValueError('Некоректні кандидати доповнення.')
    h,w=general.shape
    if general.dtype!=np.uint8 or any(m.shape!=general.shape or m.dtype!=np.uint8 for m in composed):
        raise ValueError('Некоректні alpha-маски доповнення.')
    if len(set(ids))!=len(ids):raise ValueError('Повторні ID доповнення.')
    available=general>0
    for mask in composed:available &= mask==0
    # Count claimants after the SAME nearest transform used for actual proposals.
    # Never convert overlap between independently prompted people into ownership.
    claimants=np.zeros(general.shape,np.uint8)
    for mask in candidates:
        claimants += cv2.resize(mask.astype(np.uint8),(w,h),interpolation=cv2.INTER_NEAREST)
    available &= claimants==1
    del claimants
    proposals=[]
    size=(max(1,round(w*min(1.,1024/max(h,w)))),max(1,round(h*min(1.,1024/max(h,w)))))
    for i,(obj_id,mask) in enumerate(zip(ids,composed)):
        if not mask.any():continue  # No new people, only additions to existing IDs.
        extra=(cv2.resize(candidates[i].astype(np.uint8),(w,h),interpolation=cv2.INTER_NEAREST)>0)&available
        count=int(extra.sum())
        if not count:continue
        merged=mask.copy()
        merged[extra]=general[extra]  # Preserve soft alpha, never binary 255 union.
        preview=np.zeros((size[1],size[0],4),np.uint8)
        small=cv2.resize(extra.astype(np.float32),size,interpolation=cv2.INTER_AREA)>0
        preview[small]=(255,50,50,205)
        with span('sam31.addition_export',count=count):
            replacement=mask_reply(merged)
            review=coverage_reply(general,[merged if k==i else m for k,m in enumerate(composed)],include_overlay=True)
        proposals.append({'sam31_id':int(obj_id),'added_pixels':count,'overlay':png(preview),
                          'person':replacement,'review':review})
    emit('sam31.addition_proposals',0,count=len(proposals))
    return proposals
