"""Synthetic ownership-transfer tests: no private photographs or model weights."""
import base64
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import zipfile
import numpy as np
from PIL import Image
import pytest

ROOT=Path(__file__).resolve().parents[1]
ENGINE=ROOT/'Retouch_Studio/local_engine'
LASSO=ROOT/'Retouch_Studio/Retouch_Lasso'
sys.path[:0]=[str(ENGINE),str(LASSO)]
from lasso_transfer import TransferDoc, transfer_app
from lasso_core import MaskDoc, LassoSession, Settings, MODE_REMOVE, MODE_ADD, MODE_RESTORE, Segment
from livewire import EdgeField

POLY=np.array([[3,3],[12,3],[12,12],[3,12]],np.int32)

def scene(count=3):
    general=np.full((20,20),137,np.uint8)
    masks=[np.zeros((20,20),np.uint8) for _ in range(count)]
    masks[0][2:15,2:15]=97
    masks[1][0:5]=37
    if count>2:masks[2][4:10,4:10]=87
    return masks,general


def test_transfer_native_alpha_exclusive_and_only_existing_source_pixels():
    masks,general=scene();before=[m.copy() for m in masks]
    doc=TransferDoc(masks,0,general);doc.set_target(1)
    ch=doc.preview(POLY,MODE_REMOVE,12)
    assert ch.transfer_target==1
    assert all(np.array_equal(a,b) for a,b in zip(doc.masks,masks)), 'preview must not mutate'
    doc.apply(ch)
    region=np.zeros_like(general,bool);region[3:13,3:13]=True
    assert np.all(doc.cur[region]==0) and np.all(doc.masks[1][region]==97)
    assert np.all(doc.masks[2][region]==0)
    for new,old in zip(doc.masks,before):assert np.array_equal(new[~region],old[~region])
    for new,old in zip(masks,before):assert np.array_equal(new,old), 'inputs remain untouched'
    doc.undo()
    for new,old in zip(doc.masks,before):assert np.array_equal(new,old)
    doc.redo();assert np.all(doc.masks[1][region]==97)


def test_general_boundary_and_unowned_pixels_not_filled():
    masks,general=scene(2);general[5,5]=0;general[6,6]=53;masks[0][8,8]=0
    doc=TransferDoc(masks,0,general);doc.set_target(1);doc.apply(doc.preview(POLY,MODE_REMOVE))
    assert doc.cur[5,5]==97 and doc.masks[1][5,5]==0
    assert doc.cur[6,6]==0 and doc.masks[1][6,6]==53
    assert doc.masks[1][8,8]==0


@pytest.mark.parametrize('mode',[MODE_ADD,MODE_REMOVE,MODE_RESTORE])
def test_ordinary_modes_match_original_without_touching_peers(mode):
    masks,general=scene();doc=TransferDoc(masks,0,general);classic=MaskDoc(masks[0])
    ch=doc.preview(POLY,mode,2);expected=classic.preview(POLY,mode,2)
    assert np.array_equal(ch.after,expected.after) and not hasattr(ch,'transfer_target')
    doc.apply(ch);doc.undo();doc.redo()
    for i in [1,2]:assert np.array_equal(doc.masks[i],masks[i])


def test_promotion_after_enter_reuses_exact_region_and_one_undo():
    masks,general=scene();doc=TransferDoc(masks,0,general)
    old=doc.preview(POLY,MODE_REMOVE,4);doc.apply(old)
    removed=doc.cur.copy();assert np.any(removed!=masks[0])
    promoted=doc.promote_last_removal(1)
    assert len(doc.undo_stack)==1 and promoted.region is old.region
    assert np.all(doc.masks[1][3:13,3:13]==97)
    doc.undo()
    for a,b in zip(doc.masks,masks):assert np.array_equal(a,b)
    doc.redo();assert np.all(doc.cur[3:13,3:13]==0)
    with pytest.raises(ValueError,match='звичайне'):doc.promote_last_removal(1)


def test_multiple_targets_then_undo_redo_do_not_mix_transactions():
    masks,general=scene();doc=TransferDoc(masks,0,general)
    doc.set_target(1);doc.apply(doc.preview(POLY,MODE_REMOVE));first=[m.copy() for m in doc.masks]
    doc.set_target(2);doc.apply(doc.preview(POLY+np.array([1,1]),MODE_REMOVE))
    doc.undo()
    for a,b in zip(doc.masks,first):assert np.array_equal(a,b)
    doc.undo()
    for a,b in zip(doc.masks,masks):assert np.array_equal(a,b)
    doc.redo();doc.redo();assert doc.masks[2][13,13]==97


def test_stale_preview_cannot_partially_apply_any_mask():
    masks,general=scene();doc=TransferDoc(masks,0,general);doc.set_target(1)
    ch=doc.preview(POLY,MODE_REMOVE);doc.masks[1][5,5]=55
    before=[m.copy() for m in doc.masks]
    with pytest.raises(RuntimeError):doc.apply(ch)
    for a,b in zip(doc.masks,before):assert np.array_equal(a,b)
    doc=TransferDoc(masks,0,general);doc.set_target(1);ch=doc.preview(POLY,MODE_REMOVE);doc.cur[5,5]=55
    before=[m.copy() for m in doc.masks]
    with pytest.raises(RuntimeError):doc.apply(ch)
    for a,b in zip(doc.masks,before):assert np.array_equal(a,b)


@pytest.mark.parametrize('target',[0,-1,3,True,'1'])
def test_invalid_target(target):
    masks,general=scene();doc=TransferDoc(masks,0,general)
    with pytest.raises(ValueError):doc.set_target(target)


def test_promote_requires_last_removal_no_redo_branch():
    masks,general=scene();doc=TransferDoc(masks,0,general)
    with pytest.raises(ValueError):doc.promote_last_removal(1)
    doc.apply(doc.preview(POLY,MODE_ADD))
    with pytest.raises(ValueError):doc.promote_last_removal(1)
    doc.undo()
    with pytest.raises(ValueError):doc.promote_last_removal(1)


class Var:
    def __init__(self,value=''):self.value=value
    def get(self):return self.value
    def set(self,value):self.value=value

class Widget:
    def __init__(self,*a,**kw):self.kw=kw
    def pack(self,*a,**kw):pass
    def bind(self,*a):pass

class Base:
    def __init__(self):
        masks,general=scene()
        self.settings=Settings();self.doc=MaskDoc(masks[0]);self.mode_var=Var(MODE_REMOVE)
        self.sess=LassoSession(EdgeField(np.full((20,20,3),100,np.uint8)),self.doc,self.settings)
    def _on_mode(self):self.settings.mode=self.mode_var.get();self.sess.refresh_preview()
    def redraw(self):pass
    def _key(self,e):return e.keysym
    def _on_key(self,e):
        if e.keysym=='d':self.mode_var.set(MODE_ADD);self._on_mode()
    def _on_double(self,e):self.mode_var.set(self.settings.mode);return 'break'


def app_fixture(count=3):
    masks,general=scene(count);app=transfer_app(Base,masks,0,general)()
    app.install_transfer_controls(None,NS(StringVar=Var,Radiobutton=Widget),NS(Frame=Widget,Label=Widget,Combobox=Widget,Button=Widget))
    return app,masks


def test_controls_auto_target_only_with_two_people_and_mode_reset():
    app,_=app_fixture(2);assert app._target_index()==1
    app.mode_var.set('transfer');app._on_mode();assert app.doc.target==1 and app.settings.mode==MODE_REMOVE
    app._on_double(None);assert app.mode_var.get()=='transfer' and app.doc.target==1
    app.mode_var.set(MODE_ADD);app._on_mode();assert app.doc.target is None and app.settings.mode==MODE_ADD
    app.mode_var.set('transfer');app._on_mode();app._on_key(NS(keysym='d'));assert app.doc.target is None
    app,_=app_fixture(3)
    with pytest.raises(ValueError):app._target_index()
    app.mode_var.set('transfer');app._on_mode();assert app.doc.target is None


def test_session_confirm_promotion_and_log_undo_keep_two_masks_together():
    app,masks=app_fixture();s=app.sess
    s.start=(3,3);s.segments=[Segment(np.vstack([POLY,POLY[:1]]),'click')];s.state=s.PREVIEW
    s._build_preview();assert s.confirm()>0
    app.transfer_target_var.set('Людина №2');app._transfer_last()
    assert s.log[-1]['transfer_target']==1
    assert not s.begin_inversion(s.log[-1]['contour_id'])
    s.undo()
    for a,b in zip(app.doc.masks,masks):assert np.array_equal(a,b)
    assert s.log[-1]['undone']
    s.redo();assert not s.log[-1]['undone'] and app.doc.masks[1][6,6]==97


def encode(a):
    buf=io.BytesIO();Image.fromarray(a).save(buf,format='PNG');return base64.b64encode(buf.getvalue()).decode()


def test_worker_roundtrip_clipping_preserves_peer_results_and_updated_review(monkeypatch):
    import people_worker as worker
    masks,general=scene();rgb=np.full((20,20,3),100,np.uint8)
    def edit(rgb,mask,blank,people_masks,selected,general):
        doc=TransferDoc(people_masks,selected,general);doc.set_target(1);doc.apply(doc.preview(POLY,MODE_REMOVE))
        return {**worker.mask_reply(doc.cur),'cancelled':False,'source_index':selected,
                'peer_masks':[None,worker.mask_reply(doc.masks[1]),worker.mask_reply(doc.masks[2])]}
    monkeypatch.setattr(worker,'edit',edit)
    result=worker.run(dict(op='edit',jpeg=encode(rgb),mask=encode(masks[0]),limit=encode(general),
        people_masks=list(map(encode,masks)),selected=0))
    assert result['source_index']==0 and len(result['peer_masks'])==3
    assert worker.decode(result['mask'],'L')[6,6]==0
    assert worker.decode(result['peer_masks'][1]['mask'],'L')[6,6]==97
    assert worker.decode(result['peer_masks'][2]['mask'],'L')[6,6]==0
    assert 'review' in result and result['review']['overlap_pixels']>=0


def test_current_package_contains_new_module_and_unchanged_standalone():
    version=json.loads((ENGINE/'manifest.json').read_text())['version'];assert version=='2.0.31'
    with zipfile.ZipFile(ROOT/f'Retouch_Studio_{version}_full.zip') as z:
        assert z.read('local_engine/lasso_transfer.py')==(ENGINE/'lasso_transfer.py').read_bytes()
    # Frozen release includes no standalone lasso files, so installation cannot overwrite it.
    with zipfile.ZipFile(ROOT/f'Retouch_Studio_{version}_full.zip') as z:
        assert not any(name.startswith('Retouch_Lasso/') for name in z.namelist())


def test_worker_cancel_keeps_all_masks_unapplied(monkeypatch):
    import people_worker as worker
    masks,general=scene();rgb=np.full((20,20,3),100,np.uint8)
    monkeypatch.setattr(worker,'edit',lambda *a,**kw:{'cancelled':True})
    result=worker.run(dict(op='edit',jpeg=encode(rgb),mask=encode(masks[0]),limit=encode(general),people_masks=list(map(encode,masks)),selected=0))
    assert result=={'cancelled':True}


@pytest.mark.parametrize('invalid', [{'selected':True},{'selected':4},{'people_masks':[]},{'blank':True},{'limit':None}])
def test_worker_rejects_invalid_ownership_context_before_opening_gui(monkeypatch,invalid):
    import people_worker as worker
    masks,general=scene();rgb=np.full((20,20,3),100,np.uint8)
    def forbidden(*a,**kw):raise AssertionError('GUI must not open')
    monkeypatch.setattr(worker,'edit',forbidden)
    payload=dict(op='edit',jpeg=encode(rgb),mask=encode(masks[0]),limit=encode(general),people_masks=list(map(encode,masks)),selected=0)
    payload.update(invalid)
    with pytest.raises(ValueError):worker.run(payload)


def test_random_regions_transfer_only_owned_pixels_with_original_alpha():
    rng=np.random.default_rng(2030)
    for _ in range(15):
        general=rng.integers(0,256,(20,20),dtype=np.uint8)
        masks=[np.minimum(general,rng.integers(0,256,(20,20),dtype=np.uint8)) for i in range(4)]
        masks[0][rng.random((20,20))<.4]=0
        doc=TransferDoc(masks,0,general);doc.set_target(2)
        ch=doc.preview(POLY,MODE_REMOVE);doc.apply(ch)
        region=np.zeros((20,20),bool);region[3:13,3:13]=(masks[0][3:13,3:13]>0)&(general[3:13,3:13]>0)
        assert np.all(doc.masks[0][region]==0) and np.all(doc.masks[1][region]==0) and np.all(doc.masks[3][region]==0)
        assert np.array_equal(doc.masks[2][region],np.maximum(masks[2][region],masks[0][region]))
        for a,b in zip(doc.masks,masks):assert np.array_equal(a[~region],b[~region])


def test_transfer_preview_is_cyan_and_changes_no_rgb_or_masks():
    from lasso_preview import PreviewCache
    from lasso_core import Viewport, RenderOptions
    masks,general=scene();doc=TransferDoc(masks,0,general);doc.set_target(1)
    rgb=np.zeros((20,20,3),np.uint8)
    sess=LassoSession(EdgeField(rgb),doc,Settings());sess.preview=doc.preview(POLY,MODE_REMOVE)
    vp=Viewport(20,20,100,100);vp.zoom=1;vp.x0=vp.y0=0
    frame=PreviewCache().render(vp,[rgb],[doc.cur],sess,RenderOptions(mask_display='none'),doc.version)
    assert frame[6,6,0]==0 and frame[6,6,2]>frame[6,6,1]>0
    assert not np.any(rgb)
    for a,b in zip(doc.masks,masks):assert np.array_equal(a,b)
