"""Reproducible synthetic CPU preview benchmark; not Photoshop/input latency."""
from pathlib import Path
import sys
import time
import statistics
import json
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'Retouch_Studio/local_engine'),str(ROOT/'Retouch_Studio/Retouch_Lasso')]
from lasso_core import Viewport, RenderOptions, LassoSession, MaskDoc, Settings, build_pyramid, render
from livewire import EdgeField
from lasso_preview import PreviewCache
rng=np.random.default_rng(2029)
rgb=rng.integers(0,256,(1600,2400,3),dtype=np.uint8)
mask=np.zeros(rgb.shape[:2],np.uint8);mask[:,600:1800]=180
sess=LassoSession(EdgeField(rgb),MaskDoc(mask),Settings())
vp=Viewport(2400,1600,1200,800);opt=RenderOptions()
photo,masks=build_pyramid(rgb),build_pyramid(mask)
cache=PreviewCache()
for _ in range(3):cache.render(vp,photo,masks,sess,opt,0)
old=[];new=[]
for i in range(30):
    sess.cursor=(1000+i*2,700)
    start=time.perf_counter();a=render(vp,photo,masks,sess,opt);old.append((time.perf_counter()-start)*1000)
    start=time.perf_counter();b=cache.render(vp,photo,masks,sess,opt,0);new.append((time.perf_counter()-start)*1000)
    assert np.array_equal(a,b)
print(json.dumps({'frames':30,'viewport':[1200,800],'original_median_ms':round(statistics.median(old),3),
    'cached_median_ms':round(statistics.median(new),3),'cache_builds':cache.builds,
    'pixel_identical':True,'scope':'Linux CPU static preview composition; not Windows/Tk/Photoshop latency'},indent=2))
