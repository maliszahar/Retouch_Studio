"""1.9.6 local changes on top of 1.9.3; synthetic/headless, not Windows GUI."""
import sys,types,importlib,os,tempfile,json
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image
root=Path(__file__).resolve().parents[1]
folder=root/'Retouch_Studio/ТЕСТ_ЛАСО_1.9.6'
sys.path.insert(0,str(folder))
import lasso_core_196 as c
from livewire_196 import EdgeField

base=np.zeros((100,120),np.uint8);base[20:80,20:60]=255
img=np.full((100,120,3),100,np.uint8)
field=EdgeField(img)

def make_doc():return c.MaskDoc(base.copy())
def polygon():return np.array([(40,30),(90,30),(90,70),(40,70)],np.int32)
# Add genuinely expands beyond baseline. Restore mode alone cannot do this.
doc=make_doc();ch=doc.preview(polygon(),c.MODE_ADD);assert ch.n_changed>0
assert np.array_equal(doc.cur,base)
assert np.all(ch.after[~ch.region]==ch.before[~ch.region]);assert np.count_nonzero(ch.after>ch.before)>0
assert np.count_nonzero(doc.preview(polygon(),c.MODE_RESTORE).changed)==0
assert ch.after[15,40]==255 and ch.before[15,40]==0
# No add/remove outside the polygon, even with feathering.
for mode in (c.MODE_REMOVE,c.MODE_ADD,c.MODE_RESTORE):
 for feather in (0,3):
  q=doc.preview(polygon(),mode,feather);assert np.array_equal(q.after[~q.region],q.before[~q.region])
doc.apply(ch);assert np.any(doc.cur!=base);doc.undo();assert np.array_equal(doc.cur,base)
doc.redo();assert np.any(doc.cur!=base);doc.undo();assert np.array_equal(doc.cur,base)
try:doc.preview(polygon(),'bad')
except ValueError:pass
else:raise AssertionError('unknown mode was accepted')
print('OK: add/restore distinct, preview safety, feather, undo/redo')

# Full contour, including context-aware step back while tracing/preview and confirmed undo.
settings=c.Settings(magnet=False,auto_anchor=False,mode=c.MODE_ADD)
doc=make_doc();s=c.LassoSession(field,doc,settings)
for pt in [(40,30),(90,30),(90,70)]:s.click(*pt)
assert len(s.segments)==2
s.undo();assert len(s.segments)==1 and s.paused and s.live is None and np.array_equal(doc.cur,base)
anchor=s.anchor;s.move(0,0);assert s.anchor==anchor and len(s.segments)==1
s.click(*anchor);assert not s.paused
s.click(90,70);s.click(40,70);assert s.close() and s.preview is not None
assert np.array_equal(doc.cur,base) and 'блакитне' in s.message
n_before=len(s.segments);s.undo();assert s.state==s.TRACING and s.paused and len(s.segments)==n_before-1
s.click(*s.anchor);s.click(40,70);assert s.close();n=s.confirm()
assert n>0 and np.any(doc.cur!=base) and s.log[-1]['mode']==c.MODE_ADD
s.undo();assert np.array_equal(doc.cur,base);s.redo();assert np.any(doc.cur!=base)
print('OK: contour undo, paused resume, preview undo, confirm, mask undo/redo')

# Remove, add then remove same region; exact restoration; both explicit confirmations.
doc=make_doc();s=c.LassoSession(field,doc,c.Settings(magnet=False,auto_anchor=False,mode=c.MODE_REMOVE))
for pt in [(30,30),(90,30),(90,70),(30,70)]:s.click(*pt)
assert s.close();assert np.array_equal(doc.cur,base);removed=s.confirm();assert removed>0
removed_mask=doc.cur.copy();s.s.mode=c.MODE_ADD
for pt in [(30,30),(90,30),(90,70),(30,70)]:s.click(*pt)
assert s.close();assert np.array_equal(doc.cur,removed_mask);added=s.confirm();assert added>0
s.undo();assert np.array_equal(doc.cur,removed_mask);s.undo();assert np.array_equal(doc.cur,base)
print('OK: multiple confirmed operations remain separately undoable')

# Viewing opacity changes only display; proposal has an independent contrasting colour.
vp=c.Viewport(120,100,120,100);vp.zoom=1;vp.x0=0;vp.y0=0
s=c.LassoSession(field,make_doc(),c.Settings());opt=c.RenderOptions(show_corridor=False)
a=c.render(vp,[img],[base],s,opt);assert opt.tint_opacity==.2 and opt.mask_display=='tint'
opt.tint_opacity=.05;b=c.render(vp,[img],[base],s,opt)
assert a[40,30,1]>b[40,30,1]>img[40,30,1] and np.array_equal(s.doc.cur,base)
assert np.array_equal(a[10,10],img[10,10])
print('OK: default weak green tint and adjustable opacity do not alter mask')

# The real app controller is exercised with mocked Tk bindings, including Windows ctrl keycodes.
try:import tkinter
except ImportError:
 tk=types.ModuleType('tkinter');tk.filedialog=types.SimpleNamespace();tk.messagebox=types.SimpleNamespace();tk.ttk=types.SimpleNamespace();sys.modules['tkinter']=tk
m=importlib.import_module('mask_lasso_196')
class V:
 def __init__(self,x):self.x=x
 def get(self):return self.x
 def set(self,x):self.x=x
app=m.App.__new__(m.App);app.sess=c.LassoSession(field,make_doc(),c.Settings(magnet=False,auto_anchor=False))
app.settings=app.sess.s;app.mode_var=V(c.MODE_REMOVE);app._move=None;app.redraw=lambda:None
app.vp=types.SimpleNamespace(zoom=1)
for pt in [(20,20),(70,20),(70,70)]:app.sess.click(*pt)
ev=types.SimpleNamespace(keysym='z',keycode=90,char='\x1a',state=4)
with patch.object(m.sys,'platform','win32'):
 assert app._on_key(ev)=='break'
assert app.sess.paused and len(app.sess.segments)==1
app._undo_action();assert len(app.sess.segments)==0 and app.sess.paused
app.sess.cancel();ev=types.SimpleNamespace(keysym='d',keycode=68,char='d',state=0)
with patch.object(m.sys,'platform','win32'):
 app._on_key(ev);assert app.mode_var.get()==c.MODE_ADD and app.settings.mode==c.MODE_ADD
 app._on_key(ev);assert app.mode_var.get()==c.MODE_RESTORE
 app._on_key(ev);assert app.mode_var.get()==c.MODE_REMOVE
print('OK: Windows Ctrl+Z controller, button action and mode cycling (mock Tk)')

# Output is new and original file is unchanged; session identifies version and add mode.
with tempfile.TemporaryDirectory() as d:
 orig=Path(d)/'mask.png';Image.fromarray(base).save(orig);old=orig.read_bytes()
 doc=make_doc();s=c.LassoSession(field,doc,c.Settings(magnet=False,auto_anchor=False,mode=c.MODE_ADD))
 for pt in [(40,30),(90,30),(90,70),(40,70)]:s.click(*pt)
 assert s.close() and s.confirm()>0
 out=c.save_result(doc,s,str(orig),'photo.jpg');meta=json.loads(Path(out+'.session.json').read_text(encoding='utf8'))
 assert orig.read_bytes()==old and Path(out).exists() and meta['operations'][0]['mode']=='add' and '1.9.6' in meta['tool']
 assert c.save_result(doc,s,str(orig),'photo.jpg')!=out
print('OK: no-overwrite outputs and operation journal')

# Build the real control tree with fake widgets, then use the two undo buttons.
class FakeWidget:
    buttons={}; rad={}
    def __init__(self,*args,**kw):
        self.kw=kw;self.bindings={}
        if kw.get('text') and 'command' in kw:
            self.buttons[kw['text']]=self
            if 'value' in kw:self.rad[kw['value']]=self
    def __getattr__(self,name):return lambda *a,**kw:None
    def bind(self,k,fn):self.bindings[k]=fn
    def winfo_screenwidth(self):return 1600
    def winfo_screenheight(self):return 1000
    def create_window(self,*a,**kw):return 1
    def create_image(self,*a,**kw):return 1
    def bbox(self,*a):return (0,0,320,900)
class FakeVar:
    def __init__(self,value=None,**kw):self.value=value
    def get(self):return self.value
    def set(self,x):self.value=x
class FakeCombo(FakeWidget):
    def __init__(self,*args,**kw):super().__init__(*args,**kw);self.position=-1;self.value='';self.values=()
    def configure(self,**kw):self.values=kw.get('values',self.values)
    def set(self,v):self.value=v;self.position=-1
    def current(self,index=None):
        if index is None:return self.position
        self.position=index;self.value=self.values[index]

fake_ttk=types.SimpleNamespace(Combobox=FakeCombo,Frame=FakeWidget,Scrollbar=FakeWidget,Button=FakeWidget,Label=FakeWidget,Separator=FakeWidget,Radiobutton=FakeWidget,Checkbutton=FakeWidget,Scale=FakeWidget,Style=FakeWidget)
fake_tk=types.SimpleNamespace(Canvas=FakeWidget,Label=FakeWidget,BooleanVar=FakeVar,StringVar=FakeVar,DoubleVar=FakeVar,TclError=Exception)
u=m.App.__new__(m.App);u.root=FakeWidget();u.photo_path='photo.jpg';u.sess=c.LassoSession(field,make_doc(),c.Settings(magnet=False));u.settings=u.sess.s;u.opt=c.RenderOptions();u._move=None;u.redraw=lambda:None
with patch.object(m,'tk',fake_tk),patch.object(m,'ttk',fake_ttk):u._build_ui()
assert FakeWidget.rad[c.MODE_ADD].kw['text'].startswith('ДОДАТИ')
assert u.disp_var.get()=='tint' and u.w_opacity.get()==20
for p in [(20,20),(70,20),(70,70)]:u.sess.click(*p)
FakeWidget.buttons['↶ Крок назад  (Backspace / Ctrl+Z)'].kw['command']()
assert u.sess.paused and len(u.sess.segments)==1
FakeWidget.buttons['↶ Скасувати підтверджену зміну'].kw['command']()
assert len(u.sess.segments)==1 and 'Спершу' in u.sess.message
FakeWidget.rad[c.MODE_ADD].kw['variable'].set(c.MODE_ADD);FakeWidget.rad[c.MODE_ADD].kw['command']()
assert u.settings.mode==c.MODE_ADD
print('OK: control tree, buttons, add mode, opacity defaults (mock Tk)')

# Verify distinct preview colours and no implicit mutation before confirm.
for mode in (c.MODE_REMOVE,c.MODE_ADD):
 doc=make_doc();s=c.LassoSession(field,doc,c.Settings(magnet=False,mode=mode))
 for pt in [(40,30),(90,30),(90,70),(40,70)]:s.click(*pt)
 assert s.close() and np.array_equal(doc.cur,base)
 frame=c.render(vp,[img],[base],s,c.RenderOptions(mask_display='none',show_corridor=False))
 px=frame[45,50] if mode==c.MODE_REMOVE else frame[45,80]
 assert (px[0]>px[1]) if mode==c.MODE_REMOVE else (px[2]>px[0])
print('OK: red removal and cyan addition previews, no mutation')

# A long closure cannot proceed silently, and dialog decline keeps the contour intact.
doc=make_doc();s=c.LassoSession(field,doc,c.Settings(magnet=False))
for pt in [(5,5),(100,5),(100,90)]:s.click(*pt)
assert s.needs_long_closure();n=len(s.segments)
assert not s.close() and s.state==s.TRACING and len(s.segments)==n and np.array_equal(doc.cur,base)
u.sess=s;u.root=FakeWidget();u._move=None
with patch.object(m.messagebox,'askyesno',return_value=False,create=True):u._close_action()
assert s.state==s.TRACING and len(s.segments)==n and np.array_equal(doc.cur,base)
with patch.object(m.messagebox,'askyesno',return_value=True,create=True):u._close_action()
assert s.state==s.PREVIEW and 'УВАГА' in s.message and np.array_equal(doc.cur,base)
print('OK: explicit long-closure consent and visible warning')

# Opening the consent dialog must not discard the live tail via a Tk Leave event.
s=c.LassoSession(field,make_doc(),c.Settings(magnet=False))
for pt in [(5,5),(100,5),(100,40)]:s.click(*pt)
s.move(100,90);assert s.live is not None and s.needs_long_closure()
u.sess=s;u._move=None;u._dialog_open=False
with patch.object(m.messagebox,'askyesno',side_effect=lambda *a,**kw:(u._on_leave(None) or True),create=True):u._close_action()
assert s.state==s.PREVIEW and tuple(s.segments[-1].path[-1])==(100,90)
print('OK: modal long-closure prompt preserves live tail')

# Ten individually confirmed edits remain outlined while starting new contours.
large_mask=np.zeros((130,500),np.uint8);large_mask[:,:250]=255
large_img=np.full((130,500,3),100,np.uint8)
large_field=EdgeField(large_img);doc=c.MaskDoc(large_mask.copy())
s=c.LassoSession(large_field,doc,c.Settings(magnet=False,auto_anchor=False))

def apply_box(x,mode):
    s.s.mode=mode
    before=doc.cur.copy()
    for pt in [(x,40),(x+30,40),(x+30,70),(x,70)]:s.click(*pt)
    assert s.close() and s.preview is not None and np.array_equal(before,doc.cur)
    assert s.confirm()>0 and s.state==s.IDLE
    assert len(s.log)==len(s.completed_paths)
for x in (10,55,100,145,190):apply_box(x,c.MODE_REMOVE)
for x in (260,305,350,395,440):apply_box(x,c.MODE_ADD)
assert len(s.log)==10 and all(not op['undone'] for op in s.log)
assert len(s.completed_paths)==10
for op,path in zip(s.log,s.completed_paths):
    assert isinstance(path,np.ndarray) and len(path)>=4 and op['mode'] in (c.MODE_REMOVE,c.MODE_ADD)
print('OK: ten independently previewed and confirmed operations retain outlines')

vp_big=c.Viewport(500,130,500,130);vp_big.zoom=1;vp_big.x0=0;vp_big.y0=0
visible=c.RenderOptions(mask_display='none',show_corridor=False,show_completed=True)
hidden=c.RenderOptions(mask_display='none',show_corridor=False,show_completed=False)
frame_on=c.render(vp_big,[large_img],[doc.cur],s,visible)
frame_off=c.render(vp_big,[large_img],[doc.cur],s,hidden)
assert not np.array_equal(frame_on,frame_off) and np.array_equal(frame_off,large_img)
assert np.any(frame_on[40,10]!=frame_off[40,10])
assert np.any(frame_on[40,440]!=frame_off[40,440])
prev=doc.cur.copy();s.undo();assert s.log[-1]['undone'] and not np.array_equal(doc.cur,prev)
assert np.array_equal(c.render(vp_big,[large_img],[doc.cur],s,visible)[40,440],frame_off[40,440])
s.redo();assert not s.log[-1]['undone'] and np.array_equal(doc.cur,prev)
assert np.any(c.render(vp_big,[large_img],[doc.cur],s,visible)[40,440]!=frame_off[40,440])
# Toggle changes the overlay only, never the underlying mask.
prev=doc.cur.copy();visible.show_completed=False;c.render(vp_big,[large_img],[doc.cur],s,visible)
assert np.array_equal(doc.cur,prev);visible.show_completed=True
print('OK: visibility toggle, undo hides and redo restores the correct outline')

# A new operation after undo clears redo, but must not resurrect an undone outline in the journal.
s.undo();assert s.log[9]['undone'];apply_box(440,c.MODE_ADD)
assert s.log[9]['undone'] and not s.log[10]['undone'] and not doc.redo_stack
with tempfile.TemporaryDirectory() as d:
    source=Path(d)/'initial.png';Image.fromarray(large_mask).save(source);original_bytes=source.read_bytes()
    out=c.save_result(doc,s,str(source),'photo.jpg')
    meta=json.loads(Path(out+'.session.json').read_text(encoding='utf8'))
    assert meta['operations'][9]['undone'] and not meta['operations'][10]['undone']
    assert source.read_bytes()==original_bytes and np.array_equal(np.asarray(Image.open(out)),doc.cur)
    newdoc=c.MaskDoc(np.asarray(Image.open(out)).copy());newsession=c.LassoSession(large_field,newdoc,c.Settings())
    assert not newsession.completed_paths and np.array_equal(newdoc.cur,doc.cur)
print('OK: undo-then-new-edit, accurate saved history, and correct saved mask after reopening')

# Starting a new live contour and pausing or undoing its point must not hide confirmed outlines.
before=list(op['undone'] for op in s.log)
s.click(10,110);s.move(45,110);s.pause('test');s.backspace()
assert list(op['undone'] for op in s.log)==before and len(s.completed_paths)==11
assert s.paused;s.click(*s.anchor);assert not s.paused
s.cancel();assert list(op['undone'] for op in s.log)==before
print('OK: new contour pause/resume/step-back leaves previous outlines intact')

# UI checkbox is connected to render option, without mutating mask.
u.opt=c.RenderOptions();u.completed_var=FakeVar(True);u.redraw=lambda:None
u.completed_var.set(False);u._on_completed();assert not u.opt.show_completed
u.completed_var.set(True);u._on_completed();assert u.opt.show_completed
print('OK: UI completed-outline checkbox (mock Tk)')

# Reversing one contour is a new previewed transaction, not a global mask inversion.
im=np.full((180,240,3),100,np.uint8);initial=np.zeros((180,240),np.uint8)
d=c.MaskDoc(initial.copy());session=c.LassoSession(EdgeField(im),d,c.Settings(magnet=False,auto_anchor=False,mode=c.MODE_ADD))
def do_box(x,y,mode):
    session.s.mode=mode
    for pt in [(x,y),(x+35,y),(x+35,y+35),(x,y+35)]:session.click(*pt)
    assert session.close() and session.confirm()>0

do_box(15,15,c.MODE_ADD);do_box(110,15,c.MODE_ADD)
assert session.active_contours()==[(0,0),(1,1)]
both=d.cur.copy();other=both[15:51,110:146].copy()
assert session.begin_inversion(0) and session.state==session.PREVIEW
assert session.preview.mode==c.MODE_REMOVE and np.array_equal(d.cur,both)
assert 'перетинах' in session.message and session.pending_inversion==0
session.cancel();assert np.array_equal(d.cur,both) and session.active_contours()==[(0,0),(1,1)]
assert session.begin_inversion(0);assert session.confirm()>0
assert np.count_nonzero(d.cur[15:51,15:51])==0
assert np.array_equal(d.cur[15:51,110:146],other)
assert session.active_contours()==[(0,2),(1,1)] and session.log[2]['inversion']
assert session.log[2]['contour_id']==0 and session.log[2]['mode']==c.MODE_REMOVE
removed=d.cur.copy();session.undo()
assert np.array_equal(d.cur,both) and session.active_contours()==[(0,0),(1,1)]
session.redo();assert np.array_equal(d.cur,removed) and session.active_contours()==[(0,2),(1,1)]
assert session.begin_inversion(0) and session.preview.mode==c.MODE_ADD
assert session.confirm()>0 and np.array_equal(d.cur,both)
assert session.active_contours()==[(0,3),(1,1)]
print('OK: one selected contour reverses with preview, separate mask undo/redo, others unchanged')

# Overlap is inherently shared, but no pixels outside selected polygon may change.
do_box(30,30,c.MODE_ADD)
assert session.begin_inversion(0)
before=d.cur.copy();proposal=session.preview
assert np.array_equal(proposal.before[~proposal.region],proposal.after[~proposal.region])
assert 'перетинах' in session.message and np.array_equal(before,d.cur)
assert session.confirm()>0
outside=np.ones_like(before,bool);outside[proposal.y0:proposal.y1,proposal.x0:proposal.x1]=~proposal.region
assert np.array_equal(before[outside],d.cur[outside])
print('OK: shared overlap warning, no mutation outside chosen contour')

# Invalid/undone selections do not change state, and editing the shape creates a new contour.
assert not session.begin_inversion(999) and session.state==session.IDLE
assert session.begin_inversion(0);session.reopen()
assert session.pending_inversion is None and session.paused and session.state==session.TRACING
session.cancel();assert session.state==session.IDLE
session.click(10,110)
assert not session.begin_inversion(1) and session.state==session.TRACING
session.cancel()
print('OK: invalid choice, active drawing, and edited inversion safety')

# Exercise dropdown selection and button on the real controller with fake Tk widgets.
u.sess=session;u.settings=session.s;u.mode_var=FakeVar(c.MODE_REMOVE);u.opt=c.RenderOptions()
u._selected_contour=None;u._contour_ids=[];u._contour_values=();u.contour_combo=FakeCombo();u.completed_var=FakeVar(True)
u.redraw=lambda:None;u._refresh_contours()
assert len(u._contour_ids)==len(session.active_contours())
position=u._contour_ids.index(1);u.contour_combo.current(position);u._on_contour_selected()
assert u._selected_contour==1 and u.opt.selected_contour==1 and u.opt.show_completed
baseline=d.cur.copy();u._invert_selected()
assert session.state==session.PREVIEW and session.pending_inversion==1 and np.array_equal(d.cur,baseline)
assert u.mode_var.get()==session.s.mode
assert session.confirm()>0;u._refresh_contours()
assert u._selected_contour==1 and 'ПРИБРАТИ' in u.contour_combo.value
print('OK: numbered dropdown and per-contour inversion button (mock Tk)')

# Journal stores stable contour identity and accurate undo branch history.
with tempfile.TemporaryDirectory() as work:
    mask_path=Path(work)/'source.png';Image.fromarray(initial).save(mask_path);original=mask_path.read_bytes()
    session.undo();old_active=session.active_contours();assert all(not session.log[i]['undone'] for _,i in old_active)
    # Branch after undo: redo is discarded; saved undone flag remains correct.
    last_undone=next(i for i in range(len(session.log)-1,-1,-1) if session.log[i]['undone'])
    do_box(160,100,c.MODE_ADD)
    assert session.log[last_undone]['undone'] and not d.redo_stack
    out=c.save_result(d,session,str(mask_path),'photo.jpg')
    record=json.loads(Path(out+'.session.json').read_text(encoding='utf8'))
    assert record['operations'][last_undone]['undone']
    assert any(op.get('inversion') and op['contour_id']==0 for op in record['operations'])
    assert np.array_equal(np.asarray(Image.open(out)),d.cur) and mask_path.read_bytes()==original
print('OK: persisted log preserves contour identity and undone state, source file safe')

# Restore mode has no simple inverse because it is bounded by the baseline.
restore_doc=c.MaskDoc(np.full((120,120),255,np.uint8));restore_s=c.LassoSession(EdgeField(np.full((120,120,3),110,np.uint8)),restore_doc,c.Settings(magnet=False,mode=c.MODE_REMOVE))
for pt in [(20,20),(60,20),(60,60),(20,60)]:restore_s.click(*pt)
assert restore_s.close() and restore_s.confirm()>0
restore_s.s.mode=c.MODE_RESTORE
for pt in [(20,20),(60,20),(60,60),(20,60)]:restore_s.click(*pt)
assert restore_s.close() and restore_s.confirm()>0
before=restore_doc.cur.copy();assert not restore_s.begin_inversion(1)
assert restore_s.state==restore_s.IDLE and np.array_equal(before,restore_doc.cur)
print('OK: unsupported restore-mode inversion blocked safely')

# Inversion uses the exact stored polygon, not the simplified JSON outline.
complex_doc=c.MaskDoc(np.zeros((180,240),np.uint8));complex_s=c.LassoSession(EdgeField(im),complex_doc,c.Settings(magnet=False,auto_anchor=False,mode=c.MODE_ADD))
for pt in [(20,20),(70,20),(70,50),(45,50),(45,80),(20,80)]:complex_s.click(*pt)
assert complex_s.close() and complex_s.confirm()>0
original_poly=complex_s.completed_paths[0].copy();reg1=complex_doc.polygon_region(original_poly)
assert complex_s.begin_inversion(0);reg2=complex_doc.polygon_region(complex_s.polygon())
assert reg1[:4]==reg2[:4] and np.array_equal(reg1[4],reg2[4])
print('OK: inversion uses exact in-memory contour including concave corners')

# Full mocked widget callbacks: select from dropdown, click change button, confirm button.
gui=m.App.__new__(m.App);gui.root=FakeWidget();gui.photo_path='photo.jpg';gui.settings=c.Settings(magnet=False,mode=c.MODE_ADD)
gui.sess=c.LassoSession(EdgeField(im),c.MaskDoc(initial.copy()),gui.settings);gui.opt=c.RenderOptions();gui._move=None;gui._dialog_open=False
gui._selected_contour=None;gui._contour_ids=[];gui._contour_values=();gui.redraw=lambda:None
with patch.object(m,'tk',fake_tk),patch.object(m,'ttk',fake_ttk):gui._build_ui()
for x in (15,110):
 for pt in [(x,15),(x+35,15),(x+35,50),(x,50)]:gui.sess.click(*pt)
 assert gui.sess.close() and gui.sess.confirm()>0
gui._refresh_contours();gui.contour_combo.current(1)
gui.contour_combo.bindings['<<ComboboxSelected>>'](None)
old=gui.sess.doc.cur.copy();FakeWidget.buttons['⇄ Змінити ДОДАТИ / ПРИБРАТИ'].kw['command']()
assert gui.sess.pending_inversion==1 and np.array_equal(gui.sess.doc.cur,old)
FakeWidget.buttons['✔ ПІДТВЕРДИТИ зміну маски  (Y)'].kw['command']()
assert np.array_equal(gui.sess.doc.cur[15:51,15:51],old[15:51,15:51])
assert not np.array_equal(gui.sess.doc.cur[15:51,110:146],old[15:51,110:146])
print('OK: real widget button bindings select second contour and confirm only its correction (mock Tk)')
