"""Integrated lasso input/render regressions, without a Tk display or photos."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS
import zipfile
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT/'Retouch_Studio/local_engine'
LASSO = ROOT/'Retouch_Studio/Retouch_Lasso'
sys.path[:0] = [str(ENGINE), str(LASSO)]
from lasso_core import (LassoSession, EdgeField, MaskDoc, Settings, Viewport,
                        RenderOptions, build_pyramid, render, Segment)
from lasso_motion import responsive_app
from lasso_preview import PreviewCache


def fixture():
    rng = np.random.default_rng(2029)
    rgb = rng.integers(0, 256, (240, 320, 3), dtype=np.uint8)
    mask = rng.integers(0, 256, (240, 320), dtype=np.uint8)
    sess = LassoSession(EdgeField(rgb), MaskDoc(mask), Settings())
    vp = Viewport(320, 240, 400, 300)
    return rgb, mask, sess, vp, RenderOptions()


@pytest.mark.parametrize('mode', ['tint', 'outline', 'none'])
@pytest.mark.parametrize('state', ['idle', 'tracing', 'paused', 'preview', 'completed'])
def test_cached_frame_is_pixel_identical_to_original(mode, state):
    rgb, mask, sess, vp, opt = fixture()
    original_rgb, original_mask = rgb.copy(), mask.copy()
    opt.mask_display = mode
    if state != 'idle':
        sess.zoom = vp.zoom
        sess.click(40, 40)
        for point in [(50, 40), (70, 43), (80, 50)]: sess.move(*point)
        sess.click(90, 55)
        sess.click(110, 85)
        sess.click(100, 120)
        if state == 'paused': sess.pause('test')
        if state in ('preview', 'completed'):
            assert sess.close(allow_long=True)
            if state == 'completed': sess.confirm()
    photo, masks = build_pyramid(rgb), build_pyramid(sess.doc.cur)
    cache = PreviewCache()
    for k in range(3):
        opt.show_trail = bool(k % 2)
        opt.show_corridor = bool(k != 2)
        if k == 1 and sess.cursor: sess.cursor = (120, 120)
        if state == 'completed' and sess.active_contours():
            opt.selected_contour = sess.active_contours()[0][0]
        expected = render(vp, photo, masks, sess, opt)
        actual = cache.render(vp, photo, masks, sess, opt, sess.doc.version)
        assert np.array_equal(expected, actual)
    assert cache.builds == 1
    assert np.array_equal(rgb, original_rgb) and np.array_equal(mask, original_mask)


def test_cache_invalidates_every_static_input_not_live_overlays():
    rgb, mask, sess, vp, opt = fixture()
    photo, masks = build_pyramid(rgb), build_pyramid(mask)
    cache = PreviewCache()
    version = 0
    def check():
        actual = cache.render(vp, photo, masks, sess, opt, version)
        assert np.array_equal(actual, render(vp, photo, masks, sess, opt))
    check();check();assert cache.builds == 1
    for change in ('pan','zoom','size','opacity','display','version','photo','mask'):
        previous = cache.builds
        if change == 'pan': vp.pan(6, 3)
        elif change == 'zoom': vp.zoom_at(20, 20, 1.25)
        elif change == 'size': vp.resize(420, 350)
        elif change == 'opacity': opt.tint_opacity = .39
        elif change == 'display': opt.mask_display = 'outline'
        elif change == 'version': masks[0][10:20] = 0;version += 1
        elif change == 'photo': photo = [rgb.copy()]
        elif change == 'mask': masks = [mask.copy()]
        check();assert cache.builds == previous + 1, change


class BaseInput:
    """Only the existing App motion mechanics; no alternate lasso solver."""
    def __init__(self, sess):
        self.sess = sess
        self.vp = NS(cw=600, ch=300, zoom=1., x0=0., y0=0., to_image=lambda u,v:(u,v))
        self._space = False;self._move = None
    def _on_motion(self, event):
        self._move = (event.x, event.y, bool(event.state & 4))
    def _key(self, event): return event.keysym
    def _on_key(self, event):
        if event.keysym == 'Escape':self.sess.cancel()
        elif event.keysym == 'BackSpace':self._move=None;self.sess.backspace()
    def _on_key_release(self,event):
        self._move = (180, 80, False)


def session():
    rgb = np.full((300, 600, 3), 60, np.uint8)
    rgb[80:] = 190
    s = LassoSession(EdgeField(rgb), MaskDoc(np.zeros((300,600), np.uint8)), Settings())
    s.zoom=1.;s.click(30, 80);s.move(35, 80)
    return s


def push(app, x, y=80, ctrl=False):
    app._on_motion(NS(x=x,y=y,state=4 if ctrl else 0))


def test_real_intermediate_samples_prevent_false_jump_and_match_original_solver():
    s, reference = session(), session()
    app = responsive_app(BaseInput)(s)
    points=[(x,80) for x in range(40,181,10)]
    for x,y in points:
        push(app,x,y);reference.move(x,y)
    assert len(app._motion_samples) == len(points)
    app._flush_move()
    assert not s.paused and not reference.paused
    assert np.array_equal(s.live, reference.live)
    assert len(s.segments) == len(reference.segments)
    for a,b in zip(s.segments,reference.segments):
        assert a.kind==b.kind and np.array_equal(a.path,b.path)
    assert s.trail==reference.trail
    # Old latest-only motion would have looked like a >80 px jump.
    old = session();old.move(180,80);assert old.paused


def test_actual_gap_still_pauses_without_bridging():
    s = session();app = responsive_app(BaseInput)(s)
    push(app,45);push(app,200);push(app,210);app._flush_move()
    assert s.paused and s.live is None and not s.segments
    assert s.s.max_jump_screen == 80


def test_queue_bound_fails_closed_and_keeps_committed_segments():
    s=session();app=responsive_app(BaseInput)(s)
    for i in range(65):push(app,40+i)
    assert s.paused and len(app._motion_samples)==0 and app._move is None
    app._flush_move();assert not s.segments


@pytest.mark.parametrize('reason',['pan','resize','new_contour','undo','escape','leave'])
def test_stale_motion_does_not_get_replayed_after_transition(reason):
    s=session();app=responsive_app(BaseInput)(s);push(app,55)
    if reason == 'pan':app.vp.x0 += 10
    elif reason == 'resize':app.vp.cw += 10
    elif reason == 'new_contour':s.cancel();s.click(40,80)
    elif reason == 'undo':app._move=None;s.undo()
    elif reason == 'escape':app._on_key(NS(keysym='Escape',state=0))
    elif reason == 'leave':s.pause('leave')
    app._flush_move()
    assert not s.segments and s.live is None
    assert not app._motion_samples


def test_modifier_transition_is_not_lost():
    s=session();app=responsive_app(BaseInput)(s)
    push(app,50);push(app,60,ctrl=True);app._flush_move()
    assert s.live_kind=='straight'
    push(app,70);app._flush_move();assert s.live_kind=='auto'


def test_rejected_click_feature_completely_absent_and_packaging_exact():
    version=json.loads((ENGINE/'manifest.json').read_text())['version']
    assert version=='2.0.31'
    for name in ['main.js','workflow_panel.js','workflow_state.js','index.html','people_worker.py','people_workflow.py']:
        text=(ENGINE/name).read_text()
        for removed in ['workflowClick','click_edit','clickMode','clickAt','wantsClick','click_region']:
            assert removed not in text, (name, removed)
    assert not (ENGINE/'click_region.py').exists()
    with zipfile.ZipFile(ROOT/f'Retouch_Studio_{version}_full.zip') as archive:
        assert not any('click_region' in name for name in archive.namelist())
        for name in ['lasso_motion.py','lasso_preview.py']:
            assert archive.read('local_engine/'+name)==(ENGINE/name).read_bytes()


def test_real_standalone_motion_handler_buffers_without_display():
    """Execute actual protected App methods, not a replacement mouse handler."""
    import ast
    import math
    tree = ast.parse((LASSO/'mask_lasso.py').read_text())
    app_node = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'App')
    names = {'_on_motion', '_flush_move', 'redraw', '_on_leave', '_undo_action'}
    methods = [node for node in app_node.body if isinstance(node, ast.FunctionDef) and node.name in names]
    namespace = {'math':math}
    exec(compile(ast.fix_missing_locations(ast.Module(body=methods,type_ignores=[])), 'original-App-handlers', 'exec'), namespace)
    OriginalInput = type('OriginalInput', (BaseInput,), {name:namespace[name] for name in names})
    s=session();app=responsive_app(OriginalInput)(s)
    app._pending=False;app._double_candidate=None;app._dialog_open=False;app._mouse=(0,0)
    callbacks=[];app.root=NS(after_idle=callbacks.append)
    for x in range(40,181,10):push(app,x)
    assert len(callbacks)==1  # One pending frame; none of the real samples lost.
    app._flush_move();assert not s.paused and tuple(s.live[-1])==(180,80)
    push(app,190);app._undo_action();app._flush_move()
    assert not app._motion_samples and s.live is None
    push(app,200);app._on_leave(None);app._flush_move();assert s.paused


def test_integrated_draw_reuses_preview_until_mask_or_view_changes(monkeypatch):
    from PIL import Image
    import types
    rgb, mask, sess, vp, opt = fixture()
    app=responsive_app(BaseInput)(sess)
    app.vp=vp;app.doc=sess.doc;app.opt=opt;app.mask_version=sess.doc.version
    app.photo_pyr=build_pyramid(rgb);app.mask_pyr=build_pyramid(mask)
    frames=[]
    class Photo:
        def __init__(self,im): self.im=im.copy();frames.append(np.asarray(im).copy())
        def width(self):return self.im.width
        def height(self):return self.im.height
        def paste(self,im):self.im=im.copy();frames.append(np.asarray(im).copy())
    fake=types.ModuleType('PIL.ImageTk');fake.PhotoImage=Photo
    monkeypatch.setitem(sys.modules,'PIL.ImageTk',fake)
    import PIL
    monkeypatch.setattr(PIL,'ImageTk',fake,raising=False)
    app.tkimg=None;app.img_id='preview';app.canvas=NS(itemconfig=lambda *a,**kw:None)
    status=[];app._update_status=lambda:status.append(True)
    app._draw();app.sess.cursor=(90,80);app._draw()
    assert app._preview_cache.builds==1 and len(frames)==2 and len(status)==2
    assert np.array_equal(frames[-1],render(vp,app.photo_pyr,app.mask_pyr,sess,opt))
    app.doc.cur[:30]=0;app.doc.version+=1;app._draw()
    assert app._preview_cache.builds==2 and app.mask_version==app.doc.version
    assert np.array_equal(frames[-1],render(vp,app.photo_pyr,app.mask_pyr,sess,opt))
