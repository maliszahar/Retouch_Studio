"""Retouch Studio 2.0.28: bounded, connected colour selection for explicit clicks.

No AI/skin/anatomy guesses, lasso changes, RGB writes or model loads. The user
chooses ownership; '+' transfers selected pixels, '-' clears only that person.
Tolerance is fixed-range Lab per channel (0..60), NOT an anatomical confidence.
"""
import math
import cv2
import numpy as np
from perf_trace import span


def edit_click(rgb, general, masks, selected, point, tolerance, mode):
    if rgb.ndim!=3 or rgb.shape[2]!=3 or rgb.dtype!=np.uint8 or general.shape!=rgb.shape[:2] or general.dtype!=np.uint8:
        raise ValueError('Розміри фото й загальної маски не збігаються.')
    if not isinstance(masks,list) or not 1<=len(masks)<=4 or any(m.shape!=general.shape or m.dtype!=np.uint8 for m in masks):
        raise ValueError('Потрібні маски від 1 до 4 людей.')
    if type(selected)!=int or not 0<=selected<len(masks) or mode not in ('add','erase'):
        raise ValueError('Невірна людина або режим кліку.')
    if type(tolerance) not in (int,float) or not math.isfinite(tolerance) or not 0<=tolerance<=60:
        raise ValueError('Допуск має бути від 0 до 60.')
    if not isinstance(point,list) or len(point)!=2 or any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in point):
        raise ValueError('Клік має бути всередині фото.')
    h,w=general.shape
    x=min(w-1,int(point[0]*w));y=min(h-1,int(point[1]*h))
    if not general[y,x]:raise ValueError('Ця точка поза загальною маскою. Спершу виправте її наявним ласо.')
    if mode=='erase' and not masks[selected][y,x]:
        raise ValueError('У цій точці немає маски вибраної людини. Оберіть її цифру або режим «+».')
    radius=max(8,min(800,round(max(h,w)*.08)))
    x0=max(0,x-radius);x1=min(w,x+radius+1);y0=max(0,y-radius);y1=min(h,y+radius+1)
    with span('click.connected_region',width=x1-x0,height=y1-y0,cpu=True):
        lab=cv2.cvtColor(np.ascontiguousarray(rgb[y0:y1,x0:x1]),cv2.COLOR_RGB2LAB)
        yy,xx=np.ogrid[y0:y1,x0:x1]
        allowed=(general[y0:y1,x0:x1]>0)&((xx-x)**2+(yy-y)**2<=radius**2)
        if mode=='erase':allowed &= masks[selected][y0:y1,x0:x1]>0
        barrier=np.full((y1-y0+2,x1-x0+2),255,np.uint8)
        barrier[1:-1,1:-1]=np.where(allowed,0,255).astype(np.uint8)
        delta=float(tolerance)
        cv2.floodFill(lab,barrier,(x-x0,y-y0),(0,0,0),(delta,)*3,(delta,)*3,
                      4|cv2.FLOODFILL_FIXED_RANGE|cv2.FLOODFILL_MASK_ONLY|(1<<8))
        region=barrier[1:-1,1:-1]==1
    result=[m.copy() for m in masks]
    before=[m[y0:y1,x0:x1] for m in masks]
    target=result[selected][y0:y1,x0:x1]
    if mode=='add':
        target[region]=np.maximum(target[region],general[y0:y1,x0:x1][region])
        for i,m in enumerate(result):
            if i!=selected:m[y0:y1,x0:x1][region]=0
    else:target[region]=0
    changed=np.zeros(region.shape,bool);affected=[]
    for i,m in enumerate(result):
        diff=m[y0:y1,x0:x1]!=before[i]
        affected.append(bool(diff.any()));changed |= diff
    return result,{'changed_pixels':int(changed.sum()),'region_pixels':int(region.sum()),
                   'radius':radius,'affected':affected,'mode':mode,'tolerance':float(tolerance)}
