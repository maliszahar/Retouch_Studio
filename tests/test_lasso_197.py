"""1.9.7 event sequencing and safety tests. Mock Tk, not Windows GUI."""
import sys,types,importlib,tempfile,json
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image
root=Path(__file__).resolve().parents[1]
p=root/'Retouch_Studio/ТЕСТ_ЛАСО_1.9.7';sys.path.insert(0,str(p))
import lasso_core_197 as c
from livewire_197 import EdgeField
try:import tkinter
except ImportError:
 tk=types.ModuleType('tkinter');tk.filedialog=types.SimpleNamespace();tk.messagebox=types.SimpleNamespace();tk.ttk=types.SimpleNamespace();sys.modules['tkinter']=tk
m=importlib.import_module('mask_lasso_197')
class Var:
 def __init__(self,value=None,**kw):self.val=value
 def get(self):return self.val
 def set(self,v):self.val=v
class FakeWidget:
 buttons={};rad={}
 def __init__(self,*a,**kw):
  self.kw=kw;self.bindings={}
  if kw.get('text') and 'command' in kw:
   self.buttons[kw['text']]=self
   if 'value' in kw:self.rad[kw['value']]=self
 def __getattr__(self,n):return lambda *a,**kw:None
 def bind(self,k,fn):self.bindings[k]=fn
 def winfo_screenwidth(self):return 1600
 def winfo_screenheight(self):return 1000
 def create_window(self,*a,**kw):return 1
 def create_image(self,*a,**kw):return 1
 def bbox(self,*a):return (0,0,320,900)
fake_ttk=types.SimpleNamespace(Frame=FakeWidget,Scrollbar=FakeWidget,Button=FakeWidget,Label=FakeWidget,Separator=FakeWidget,Radiobutton=FakeWidget,Checkbutton=FakeWidget,Scale=FakeWidget,Style=FakeWidget)
fake_tk=types.SimpleNamespace(Canvas=FakeWidget,Label=FakeWidget,BooleanVar=Var,StringVar=Var,DoubleVar=Var,TclError=Exception)

def new_app(mask=None,settings=None):
 img=np.full((240,420,3),120,np.uint8)
 if mask is None:mask=np.zeros((240,420),np.uint8)
 settings=settings or c.Settings(magnet=False,auto_anchor=False,mode=c.MODE_ADD)
 doc=c.MaskDoc(mask.copy());s=c.LassoSession(EdgeField(img),doc,settings)
 a=m.App.__new__(m.App);a.root=FakeWidget();a.photo_path='photo.jpg';a.doc=doc;a.sess=s;a.settings=settings
 a.opt=c.RenderOptions();a._double_candidate=None;a._dialog_open=False;a._move=None;a._pan_from=None;a._space=False;a._ctrl=False;a._mouse=(0,0)
 a.vp=c.Viewport(420,240,420,240);a.vp.zoom=1;a.vp.x0=a.vp.y0=0;a.redraw=lambda:None
 with patch.object(m,'tk',fake_tk),patch.object(m,'ttk',fake_ttk):a._build_ui()
 a.mode_var.set(settings.mode)
 return a

def ev(x,y,t=100,state=0):return types.SimpleNamespace(x=x,y=y,time=t,state=state)
def key(ks,keycode=0,char='',state=0):return types.SimpleNamespace(keysym=ks,keycode=keycode,char=char,state=state)
def trace_clicks(a,x,y,w=40,h=40):
 for pt in [(x,y),(x+w,y),(x+w,y+h),(x,y+h)]:a.sess.click(*pt)
 assert a.sess.state==a.sess.TRACING
 a._on_key(key('Return'))
 assert a.sess.state==a.sess.IDLE

def dbl(a,x,y,both_singles=False):
 a._on_click(ev(x,y,1000));assert a.sess.state==a.sess.TRACING
 if both_singles:a._on_click(ev(x,y,1100))
 assert a._on_double(ev(x,y,1100))=='break'

# Enter applies once with no Y; continue to another contour; save is separate.
a=new_app();trace_clicks(a,20,20);one=a.doc.cur.copy();assert one[30,30]==255 and len(a.sess.log)==1
trace_clicks(a,110,20);both=a.doc.cur.copy();assert both[30,120]==255 and len(a.sess.active_contours())==2
assert a.sess.log[0]['mode']=='add' and a.sess.log[1]['mode']=='add'
# Valid no-change contour resets to idle and doesn't add fake history.
trace_clicks(a,20,20);assert len(a.sess.log)==2 and np.array_equal(a.doc.cur,both)
print('OK: Enter applies separately without Y; next contour can start immediately')

# Only one region is reversed; support both plausible Tk click dispatch sequences.
dbl(a,35,35);assert a.sess.state==a.sess.IDLE and a.doc.cur[30,30]==0 and a.doc.cur[30,120]==255
assert len(a.sess.active_contours())==2 and a.sess.log[-1]['mode']=='remove' and a.sess.log[-1]['contour_id']==0
assert a.settings.mode==c.MODE_ADD and a.mode_var.get()==c.MODE_ADD
removed=a.doc.cur.copy()
with patch.object(m.sys,'platform','win32'):
 a._on_key(key('z',90,'\x1a',4));assert np.array_equal(a.doc.cur,both)
 a._on_key(key('y',89,'\x19',4));assert np.array_equal(a.doc.cur,removed)
dbl(a,35,35,both_singles=True);assert np.array_equal(a.doc.cur,both)
assert a.sess.log[-1]['mode']=='add' and len(a.sess.active_contours())==2
print('OK: native double-event and two-single event ordering, exact one-contour toggle and undo/redo')

# A click on an existing region can still start a new contour; movement disarms inversion.
a._on_click(ev(35,35,2000));assert a._double_candidate is not None
before=a.doc.cur.copy();a._on_motion(ev(45,35,2050));assert a._double_candidate is None
assert a._on_double(ev(35,35,2100))=='break'
assert a.sess.state==a.sess.TRACING and np.array_equal(before,a.doc.cur)
a.sess.cancel()
# Double-click outside an existing contour does not leave an unintended active outline.
a._on_click(ev(300,190,3000));a._on_double(ev(300,190,3100))
assert a.sess.state==a.sess.IDLE and np.array_equal(a.doc.cur,before)
print('OK: drawing can begin inside an old contour; movement disarms double-click; empty double-click safe')

# During an already active contour, double click does not alter an earlier region.
a._on_click(ev(250,120,4000));a._on_motion(ev(270,120,4050));a._flush_move();a._on_double(ev(35,35,4100))
assert a.sess.state==a.sess.TRACING and np.array_equal(before,a.doc.cur)
a.sess.cancel()
print('OK: double-click cannot invert an older contour while actively tracing')

# Two overlapping approved contours: ambiguous double-click changes neither.
a=new_app();trace_clicks(a,20,20,55,55);trace_clicks(a,50,30,55,55)
before=a.doc.cur.copy();records=len(a.sess.log);dbl(a,60,45)
assert np.array_equal(before,a.doc.cur) and len(a.sess.log)==records and a.sess.state==a.sess.IDLE
assert 'перетинаються' in a.sess.message
# Clicking an exclusive portion of the second contour is unambiguous.
dbl(a,95,65);assert len(a.sess.log)==records+1 and a.sess.log[-1]['contour_id']==1
print('OK: overlap is not silently guessed; exclusive portion selects the intended contour')

# Existing line is paused and resumed exactly as before.
a=new_app();a.sess.click(20,20);a.sess.click(65,20);a.sess.click(65,70)
a._on_leave(None);assert a.sess.paused
anchor=a.sess.anchor;a._on_click(ev(*anchor,5000));assert not a.sess.paused
a._undo_action();assert a.sess.paused and len(a.sess.segments)==1
print('OK: canvas leave and Ctrl+Z still pause and resume at anchor')

# Distant closure is applied immediately as requested, but warning remains visible and undo is exact.
a=new_app();initial=a.doc.cur.copy()
for pt in [(5,5),(200,5),(200,150)]:a.sess.click(*pt)
a._on_key(key('Return'));assert a.sess.state==a.sess.IDLE and np.any(a.doc.cur!=initial) and 'УВАГА' in a.sess.message
a._undo_action();assert np.array_equal(initial,a.doc.cur)
print('OK: distant Enter applies without extra dialog, warns, and can be undone')

# Headless end-to-end movement: one click, many move events, Enter, no second click.
settings=c.Settings(magnet=True,auto_anchor=True,mode=c.MODE_ADD,width_screen=7,freeze_screen=12,stable_n=3,snap_screen=0)
a=new_app(settings=settings);a._on_click(ev(200,60,7000));t=7001
pts=[(x,60) for x in range(202,262,2)]+[(260,y) for y in range(62,122,2)]+[(x,120) for x in range(258,198,-2)]+[(200,y) for y in range(118,62,-2)]
for x,y in pts:
 a._on_motion(ev(x,y,t));a._flush_move();t+=5
assert len(a.sess.segments)>=2 and a.sess.state==a.sess.TRACING
a._on_key(key('Return'));assert a.sess.state==a.sess.IDLE and len(a.sess.active_contours())==1 and a.doc.cur.sum()>0
print('OK: one click, pointer-only movement and Enter apply a complete contour (mock Tk)')

# User can perform many operations; hidden outlines affect display, not pixels.
a=new_app()
for y in (20,100):
 for x in (10,85,160,235,310):trace_clicks(a,x,y,30,30)
assert len(a.sess.active_contours())==10
mask=a.doc.cur.copy();a.opt.show_completed=True
on=c.render(a.vp,[np.full((240,420,3),120,np.uint8)],[mask],a.sess,a.opt)
a.opt.show_completed=False
off=c.render(a.vp,[np.full((240,420,3),120,np.uint8)],[mask],a.sess,a.opt)
assert not np.array_equal(on,off) and np.array_equal(mask,a.doc.cur)
print('OK: ten separate outlines and visibility toggle')

# Save uses a new file and no number/list widgets are present.
assert not hasattr(a,'contour_combo') and 'Завершити й застосувати  (Enter)' in FakeWidget.buttons
with tempfile.TemporaryDirectory() as folder:
 orig=Path(folder)/'mask.png';Image.fromarray(np.zeros((240,420),np.uint8)).save(orig);old=orig.read_bytes()
 out=c.save_result(a.doc,a.sess,str(orig),'photo.jpg');metadata=json.loads(Path(out+'.session.json').read_text(encoding='utf8'))
 assert Path(out).exists() and orig.read_bytes()==old and np.array_equal(np.asarray(Image.open(out)),a.doc.cur)
 assert '1.9.7' in metadata['tool'] and len(metadata['operations'])==10
print('OK: source file protected; output/session saved; no numbered selector')

# Real Tk bindings wired to our handlers, and button path also applies immediately.
a=new_app();assert a.canvas.bindings['<Double-Button-1>'].__func__ is m.App._on_double
assert a.canvas.bindings['<ButtonPress-1>'].__func__ is m.App._on_click
for pt in [(20,20),(60,20),(60,60),(20,60)]:a.sess.click(*pt)
FakeWidget.buttons['Завершити й застосувати  (Enter)'].kw['command']()
assert a.sess.state==a.sess.IDLE and a.doc.cur[30,30]==255
print('OK: UI has real event handlers and an Enter-equivalent immediate apply button (mock Tk)')

# Reversal is not defined for the limited baseline-only restore mode.
mask=np.full((240,420),255,np.uint8);a=new_app(mask,settings=c.Settings(magnet=False,auto_anchor=False,mode=c.MODE_REMOVE))
trace_clicks(a,20,20);a.settings.mode=c.MODE_RESTORE;a.mode_var.set(c.MODE_RESTORE)
trace_clicks(a,20,20);before=a.doc.cur.copy();n=len(a.sess.log)
dbl(a,35,35);assert np.array_equal(a.doc.cur,before) and len(a.sess.log)==n and a.sess.state==a.sess.IDLE
# Both prior polygons overlap, hence the safety guard refuses to guess either.
assert 'перетинаються' in a.sess.message
print('OK: ambiguous same-shape restore overlap cannot accidentally invert')

# Completed contour changes colour when toggled, without labels or a selected overlay.
a=new_app();trace_clicks(a,20,20)
rgb=np.full((240,420,3),120,np.uint8);opt=c.RenderOptions(mask_display='none',show_corridor=False)
f1=c.render(a.vp,[rgb],[a.doc.cur],a.sess,opt)
dbl(a,35,35);f2=c.render(a.vp,[rgb],[a.doc.cur],a.sess,opt)
assert f1[30,20,2]>f1[30,20,0] and f2[30,20,0]>f2[30,20,2]
print('OK: previous contour switches blue to pink/red without numbers')

# An unambiguous restore contour cannot be reversed, and retains its message.
a=new_app(np.full((240,420),255,np.uint8),c.Settings(magnet=False,auto_anchor=False,mode=c.MODE_RESTORE))
a.doc.cur[:]=0  # simulate a correction to an initially white mask
trace_clicks(a,20,20);before=a.doc.cur.copy();n=len(a.sess.log)
dbl(a,35,35);assert a.sess.state==a.sess.IDLE and np.array_equal(a.doc.cur,before) and len(a.sess.log)==n
assert 'не для' in a.sess.message and a.settings.mode==c.MODE_RESTORE
print('OK: restore reversal is refused with core message, no stray active contour')

# Stale candidates cannot invert after a pause, zoom, or pan.
for operation in ('slow','zoom','pan','keyboard_zoom','cancel'):
 a=new_app();trace_clicks(a,20,20);before=a.doc.cur.copy();a._on_click(ev(35,35,1000))
 if operation=='zoom':a._zoom(35,35,1.25)
 if operation=='pan':a._pan_start(ev(35,35,1100))
 if operation=='keyboard_zoom':a._on_key(key('plus',char='+'))
 if operation=='cancel':a._on_key(key('Escape'))
 a._on_double(ev(35,35,1601 if operation=='slow' else 1100))
 assert np.array_equal(a.doc.cur,before) and len(a.sess.log)==1
print('OK: stale double clicks after delay, zoom, pan, or cancel do not modify the mask')

# Invalid polygon preview remains editable, never trapped or silently applied.
a=new_app()
for pt in [(20,20),(60,20),(60,60),(20,60)]:a.sess.click(*pt)
with patch.object(a.doc,'preview',return_value=None):a._close_action()
assert a.sess.state==a.sess.TRACING and a.sess.paused and not a.doc.cur.any() and not a.sess.log
assert 'Esc' in a.sess.message
print('OK: degenerate/failed preview returns to paused editable tracing')

# Simulate internal preview failure in inversion after it entered PREVIEW.
a=new_app();trace_clicks(a,20,20);before=a.doc.cur.copy()
with patch.object(a.doc,'preview',return_value=None):dbl(a,35,35)
assert a.sess.state==a.sess.IDLE and np.array_equal(a.doc.cur,before) and a.settings.mode==c.MODE_ADD
print('OK: failed inversion preview cannot trap the UI')
