"""Retouch Studio 2.0.29: isolated same-image box-prompt experiment.

One positive normalized xywh box per baseline person, sequential fresh sessions
on the SAME predictor/checkpoint. No points, weights, anatomy guesses, production
patches or photo files. Prompt-local IDs never establish a person's identity.
All comparisons/counts here are on the original SAM output grid, not native RGB.
A complete trial can supply matched candidates for separately reviewed additions.
"""
import cv2
import numpy as np
from perf_trace import emit, span
from people_worker import png

MAX_BOX_PASSES = 4
REASON_UK = {'empty':'немає виявлень', 'anchors':'недостатньо опор',
             'mapping':'неоднозначне зіставлення', 'out_of_memory':'бракує пам’яті',
             'invalid_output':'некоректний вихід моделі', 'api_rejected':'API відхилив запит',
             'inference_failed':'збій обчислення', 'matched':'зіставлено'}


def grid_support(general, shape):
    return cv2.resize((general > 0).astype(np.float32), (shape[1], shape[0]),
                      interpolation=cv2.INTER_AREA) > 0


def plan_boxes(masks, general):
    if masks.ndim != 3 or masks.dtype != np.bool_ or len(masks) > MAX_BOX_PASSES:
        raise ValueError('Некоректні маски для експерименту рамок.')
    _,h,w = masks.shape
    support = grid_support(general,(h,w))
    plans=[]
    for owner,mask in enumerate(masks):
        ys,xs=np.nonzero(mask & support)
        if not len(xs):
            continue
        # Include surrounding context; do not crop/resize the image differently.
        dx=max(2,round(w*.06));dy=max(2,round(h*.06))
        x0=max(0,int(xs.min())-dx);x1=min(w,int(xs.max())+1+dx)
        y0=max(0,int(ys.min())-dy);y1=min(h,int(ys.max())+1+dy)
        plans.append({'owner':owner,'box':[x0/w,y0/h,(x1-x0)/w,(y1-y0)/h]})
    return plans


def match_box_target(baseline, local, scores, owner):
    """Diagnostic correspondence only; reject missing/crossed/duplicate anchors."""
    if local.ndim != 3 or local.dtype != np.bool_ or local.shape[1:] != baseline.shape[1:] or len(local)!=len(scores):
        raise ValueError('Розміри результату рамки не збігаються.')
    if not len(local):return None,'empty'
    occupancy=np.count_nonzero(baseline,axis=0)
    anchors=[cv2.erode((m & (occupancy==1)).astype(np.uint8),np.ones((3,3),np.uint8))>0 for m in baseline]
    minimum=max(32,round(baseline.shape[1]*baseline.shape[2]*.002))
    # Without another person's reference, leakage cannot be checked safely.
    if any(int(a.sum())<minimum for a in anchors):return None,'anchors'
    recall=np.array([[np.count_nonzero(m&a)/np.count_nonzero(a) for m in local] for a in anchors])
    choices=[]
    for j,score in enumerate(scores):
        others=[recall[i,j] for i in range(len(baseline)) if i!=owner]
        if score>=.65 and recall[owner,j]>=.65 and max(others,default=0)<=.10:
            choices.append((float(recall[owner,j]),j))
    choices.sort(reverse=True)
    if not choices or (len(choices)>1 and choices[0][0]-choices[1][0]<.15):return None,'mapping'
    return local[choices[0][1]].copy(),'matched'


def experiment_boxes(image, general, ids, masks, infer_box, diagnostics, on_candidates=None):
    """Observe only. Candidate callback is NOT a production ownership patch.

    Optional experiment errors are explicitly reported, not sold as success.
    Stop further trials on failure; retain the already-computed baseline arrays.
    """
    audit={'attempted':0,'matched':0,'rejected':0,'failed':0}
    if len(masks)<2:
        return dict(audit,status='skipped_single')
    plans=plan_boxes(masks,general)
    support=grid_support(general,masks.shape[1:])
    baseline=masks & support[None]
    candidates=np.zeros_like(masks)
    reasons=[]
    for plan in plans:
        owner=plan['owner']
        audit['attempted']+=1
        try:
            with span('sam31.box_inference',count=audit['attempted'],width=image.width,height=image.height):
                _,local,scores=infer_box(image,plan['box'])
            candidate,reason=match_box_target(baseline,local & support[None],scores,owner)
            if candidate is None:
                audit['rejected']+=1
                # No invented global ownership: show the union in neutral grey.
                raw=np.any(local,axis=0)&support
                preview=np.zeros((diagnostics.size[1],diagnostics.size[0],4),np.uint8)
                preview[diagnostics.small(raw)]=(160,160,160,170)
                diagnostics.stages.append({'key':f'box_rejected_{owner}',
                    'title':f'Рамка: без надійного зіставлення · спроба {owner+1}', 'overlay':png(preview),
                    'legend':'Сіре — об’єднання локальних виявлень, НЕ маска конкретної людини. Зіставлення відхилено: '+REASON_UK[reason]+'. Основні маски не змінено.'})
            else:
                audit['matched']+=1
                candidates[owner]=candidate
            reasons.append({'sam31_id':int(ids[owner]),'reason':reason,'box':list(plan['box'])})
        except Exception as error:
            # Including optional CUDA failure: never hide it as a successful pass.
            audit['failed']+=1
            kind = ('out_of_memory' if isinstance(error,MemoryError) or type(error).__name__=='OutOfMemoryError'
                    else 'invalid_output' if isinstance(error,ValueError)
                    else 'api_rejected' if isinstance(error,(TypeError,AssertionError)) else 'inference_failed')
            reasons.append({'sam31_id':int(ids[owner]),'reason':kind,'box':list(plan['box'])})
            emit('sam31.box_experiment_failed',0,count=1)
            break
    if audit['matched']:
        diagnostics.ownership('boxes','7 · Експеримент рамок — НЕ застосовано',candidates,ids)
        new=np.any(candidates,axis=0)&~np.any(baseline,axis=0)&support
        # Highlight count belongs to the SAM grid (possibly resized from RGB).
        preview=np.zeros((diagnostics.size[1],diagnostics.size[0],4),np.uint8)
        preview[diagnostics.small(new,True)]=(255,50,50,205)
        diagnostics.stages.append({'key':'boxes_new','title':'8 · Рамки: нове покриття — НЕ застосовано',
            'overlay':png(preview),'pixels_grid':int(new.sum()),
            'legend':f'Червоне — нове покриття раніше нерозподіленого SAM перед контактом. {int(new.sum())} пікс. робочої сітки {masks.shape[2]}×{masks.shape[1]}, не оригіналу. Це не доводить правильність руки. Експериментальні перетини не усуваються призначенням навмання.'})
    diagnostics.box_plans = reasons
    status='failed' if audit['failed'] else 'complete'
    if status=='complete' and audit['matched'] and on_candidates is not None:
        on_candidates(candidates)
    emit('sam31.box_experiment_attempted',0,count=audit['attempted'])
    emit('sam31.box_experiment_matched',0,count=audit['matched'])
    return dict(audit,status=status,results=reasons,grid_width=int(masks.shape[2]),grid_height=int(masks.shape[1]))
