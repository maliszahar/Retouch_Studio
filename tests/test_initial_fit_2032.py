"""Delayed Windows-like layout race, deterministic event queue (not real Tk)."""
import ast
import heapq
from pathlib import Path
import sys
import time
from types import SimpleNamespace as NS
import numpy as np
import pytest

ROOT=Path(__file__).resolve().parents[1]
ENGINE=ROOT/'Retouch_Studio/local_engine'
LASSO=ROOT/'Retouch_Studio/Retouch_Lasso'
sys.path[:0]=[str(ENGINE),str(LASSO)]
from lasso_window import initial_fit_app
from lasso_core import Viewport


class ClockRoot:
    def __init__(self):self.now=0.;self.n=0;self.events=[];self.cancelled=set()
    def after(self,ms,fn):
        self.n+=1;heapq.heappush(self.events,(self.now+ms/1000,self.n,fn));return self.n
    def after_cancel(self,key):self.cancelled.add(key)
    def advance(self,end):
        while self.events and self.events[0][0]<=end:
            at,key,fn=heapq.heappop(self.events);self.now=at
            if key not in self.cancelled:fn()
        self.now=end


def harness(monkeypatch,photo=(6000,4000)):
    root=ClockRoot();monkeypatch.setattr(time,'monotonic',lambda:root.now)
    tree=ast.parse((LASSO/'mask_lasso.py').read_text())
    cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='App')
    method=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='_first_fit')
    env={};exec(compile(ast.fix_missing_locations(ast.Module(body=[method],type_ignores=[])),'original-fit','exec'),env)
    original_fit=env['_first_fit']
    class Base:
        def __init__(self):
            self.root=root;self.size=(1,1);self.mapped=False;self.fits=0;self.actions=[]
            self.canvas=NS(winfo_width=lambda:self.size[0],winfo_height=lambda:self.size[1],winfo_ismapped=lambda:self.mapped)
            self.vp=Viewport(*photo,1200,800)
            self.sess=NS(state='idle',IDLE='idle',message='')
            self.mask=np.arange(100,dtype=np.uint8).reshape(10,10)
            self.redraw=lambda:None
            root.after(50,self._first_fit)
        def _first_fit(self):self.fits+=1;original_fit(self)
        def _on_configure(self,e):self.vp.resize(e.width,e.height)
        def _on_click(self,e):self.actions.append('click')
        def _zoom(self,*a):self.actions.append('zoom');self.vp.zoom=2.5
        def _pan_start(self,e):self.actions.append('pan')
        def _pan_move(self,e):self.actions.append('pan_move')
        def _on_key(self,e):self.actions.append('key');self.vp.zoom=3.
    return initial_fit_app(Base)(),root


def configure(app,size,mapped=True):
    app.size=size;app.mapped=mapped;app._on_configure(NS(width=size[0],height=size[1]))


@pytest.mark.parametrize('photo',[(6000,4000),(4000,6000)])
def test_placeholder_then_late_maximized_canvas_fits_once(monkeypatch,photo):
    app,root=harness(monkeypatch,photo);mask=app.mask.copy()
    root.advance(.25);assert app.fits==0,'do not fit a hidden 1x1 placeholder at 50ms'
    configure(app,(800,500));root.advance(.30)
    configure(app,(1200,700));root.advance(.40)
    configure(app,(1800,1000));root.advance(.70)
    assert app.fits==1 and not app._initial_fit_pending
    assert app.vp.zoom==pytest.approx(min(1800/photo[0],1000/photo[1])*.97)
    corners=app.vp.to_screen(np.array([[0,0],photo]));assert np.all(corners[0]>=0) and np.all(corners[1]<=(1800,1000))
    assert np.array_equal(app.mask,mask)
    # Subsequent window resize preserves user's chosen zoom, not another startup fit.
    app.vp.zoom=2.;configure(app,(1300,800));root.advance(2.);assert app.fits==1 and app.vp.zoom==2.


@pytest.mark.parametrize('action',['_on_click','_zoom','_pan_start','_pan_move','_on_key'])
def test_manual_interaction_cancels_pending_fit_permanently(monkeypatch,action):
    app,root=harness(monkeypatch);configure(app,(1500,900));root.advance(.10)
    getattr(app,action)(NS());zoom=app.vp.zoom
    root.advance(.8);app._first_fit();app._fit_when_ready();root.advance(1.)
    assert app.fits==0 and app.vp.zoom==zoom and not app._initial_fit_pending
    assert len(app.actions)==1


def test_unmapped_window_has_bounded_retries(monkeypatch):
    app,root=harness(monkeypatch);root.advance(5.)
    assert app.fits==0 and not app._initial_fit_pending
    assert app._initial_fit_checks==20 and app._initial_fit_job is None


def test_canvas_size_change_without_event_is_rechecked(monkeypatch):
    app,root=harness(monkeypatch);configure(app,(800,500));root.advance(.31)
    app.size=(1700,950);app.mapped=True
    root.advance(.65)
    assert app.fits==1 and (app.vp.cw,app.vp.ch)==(1700,950)
