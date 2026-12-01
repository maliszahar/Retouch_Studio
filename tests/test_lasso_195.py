"""1.9.5 local changes on top of 1.9.3; synthetic/headless, not Windows GUI."""
import sys,types,importlib,os,tempfile,json
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image
root=Path(__file__).resolve().parents[1]
folder=root/'Retouch_Studio/ТЕСТ_ЛАСО_1.9.5'
sys.path.insert(0,str(folder))
import lasso_core_195 as c
from livewire_195 import EdgeField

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
m=importlib.import_module('mask_lasso_195')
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
 assert orig.read_bytes()==old and Path(out).exists() and meta['operations'][0]['mode']=='add' and '1.9.5' in meta['tool']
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
fake_ttk=types.SimpleNamespace(Frame=FakeWidget,Scrollbar=FakeWidget,Button=FakeWidget,Label=FakeWidget,Separator=FakeWidget,Radiobutton=FakeWidget,Checkbutton=FakeWidget,Scale=FakeWidget,Style=FakeWidget)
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
