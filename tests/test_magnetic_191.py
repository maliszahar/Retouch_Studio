"""Edge paths, precise mask isolation, confirmation, zoom, and safety; no real weights/Windows."""
import sys,types,tempfile,importlib.util
from pathlib import Path
from unittest.mock import patch
try:import tkinter
except ImportError:
    tk=types.ModuleType('tkinter');tk.filedialog=types.SimpleNamespace();tk.messagebox=types.SimpleNamespace();sys.modules['tkinter']=tk
import numpy as np
from PIL import Image
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'Retouch_Studio/ТЕСТ_RF_SAM2_1.8.8'))
spec=importlib.util.spec_from_file_location('mag191',root/'Retouch_Studio/ТЕСТ_МАГНІТНОГО_КРАЮ_1.9.1/magnetic_191.py')
a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a)

# Synthetic strong edge: the path should move towards the image edge, not just join clicks.
edges=np.zeros((70,120),np.uint8);edges[30,5:115]=255
path,fallback=a.trace_edge(edges,(10,25),(100,25),radius=12,max_nodes=90000)
assert not fallback and path[0]==(10,25) and path[-1]==(100,25)
assert sum(y==30 for x,y in path)>50,(len(path),max(y for x,y in path))
# No out-of-image path and bounded timeout fallback is explicit.
line,fb=a.trace_edge(edges,(10,25),(100,25),radius=12,max_nodes=1)
assert fb and line[0]==(10,25) and line[-1]==(100,25)
try:a.trace_edge(edges,(-1,5),(5,5))
except ValueError:pass
else:raise AssertionError('out of image accepted')

img=Image.new('RGB',(120,80),(50,100,150));base=np.zeros((80,120),bool);base[10:70,10:100]=True
edit=a.Lasso(img,base);unchanged=edit.mask.copy()
with patch.object(a,'trace_edge',side_effect=lambda edges,s,e,radius:(a.straight(s,e),False)):
    for pt in [(25,25),(75,25),(75,50),(25,50)]:edit.add_point(pt,30)
    assert np.array_equal(edit.mask,unchanged)
    edit.close_preview(30);proposal=edit.proposal.copy()
    assert np.array_equal(edit.mask,unchanged),'preview modified mask'
    assert proposal[35,40] and not proposal[5,5]
    changed=edit.apply();assert changed>0
    assert np.array_equal(edit.mask,unchanged & ~proposal)
    assert np.array_equal(edit.mask[~proposal],unchanged[~proposal])
    assert not np.any(edit.mask & ~unchanged)
    assert any('CONFIRMED removed=' in item for item in edit.actions)
    with tempfile.TemporaryDirectory() as d:
        p=Path(d);original=p/'photo.png';img.save(original);original_bytes=original.read_bytes()
        a.save_results(p,img,edit,(120,80),(30,30))
        assert all((p/n).exists() for n in ['1_BEFORE.png','2_AFTER.png','3_PREVIEW.png','result.txt'])
        assert (p/'1_BEFORE.png').read_bytes()!=(p/'2_AFTER.png').read_bytes()
        assert 'CONFIRMED removed=' in (p/'result.txt').read_text()
        try:a.save_results(p,img,edit,(120,80),(30,30))
        except FileExistsError:pass
        else:raise AssertionError('overwrote results')
        assert original.read_bytes()==original_bytes
    edit.undo_mask();assert np.array_equal(edit.mask,unchanged)
    try:edit.close_preview(20)
    except ValueError:pass
    else:raise AssertionError('no contour accepted')
    edit.add_point((20,20),20);edit.add_point((30,20),20);edit.undo_point()
    assert len(edit.points)==1 and not edit.segments
print('OK: image edge path, straight fallback, mask-only polygon, undo and safe file outputs')

# Headless GUI simulation: clicks, unconfirmed red preview, reject/accept,
# original-sized tile zoom, and recorded saved removal.
buttons={};canvases=[];questions=[];photos=[]
class Variable:
    def __init__(self,value=None,**kw):self.val=value
    def set(self,v):self.val=v
    def get(self):return self.val
class Widget:
    def __init__(self,*args,**kw):
        self.kw=kw;self.width=kw.get('width',120);self.height=kw.get('height',80)
        self.callbacks={};self.scrollx=0;self.scrolly=0;self.region=(0,0,self.width,self.height)
        if kw.get('text'):buttons[kw['text']]=self
        if 'highlightthickness' in kw:canvases.append(self)
    def __getattr__(self,n):return lambda *a,**kw:None
    def winfo_screenwidth(self):return 1200
    def winfo_screenheight(self):return 1000
    def winfo_width(self):return self.width
    def winfo_height(self):return self.height
    def canvasx(self,x):return self.scrollx+x
    def canvasy(self,y):return self.scrolly+y
    def bind(self,event,callback):self.callbacks[event]=callback
    def configure(self,**kw):
        if 'scrollregion' in kw:self.region=kw['scrollregion']
    def xview_moveto(self,f):self.scrollx=f*self.region[2]
    def yview_moveto(self,f):self.scrolly=f*self.region[3]
    def wait_window(self,win):
        canvas=canvases[-1]
        assert canvas.kw.get('cursor')=='crosshair'
        canvas.callbacks['<Motion>'](types.SimpleNamespace(x=25,y=25))
        canvas.callbacks['<Leave>'](types.SimpleNamespace())
        for x,y in [(25,25),(75,25),(75,50),(25,50)]:canvas.callbacks['<Button-1>'](types.SimpleNamespace(x=x,y=y))
        buttons['Замкнути і показати'].kw['command']()
        assert e.proposal is not None and np.array_equal(e.mask,base)
        # Hidden preview must first become visible before confirmation.
        buttons['Показати маску'].kw['variable'].set(False)
        buttons['Підтвердити прибирання'].kw['command']()
        assert not questions and np.array_equal(e.mask,base)
        buttons['Підтвердити прибирання'].kw['command']() # decline
        assert e.proposal is not None and np.array_equal(e.mask,base)
        buttons['Підтвердити прибирання'].kw['command']() # confirm
        assert e.proposal is None and np.any(e.mask!=base)
        for i in range(6):buttons['Збільшити +'].kw['command']()
        assert max(w*h for w,h in photos)<=30000,photos # no huge zoomed bitmap
        buttons['Зберегти результат'].kw['command']()

def photo(image,**kw):photos.append(image.size);return object()
def answer(*args,**kwargs):questions.append(args);return len(questions)>1
e=a.Lasso(img,base)
with patch.object(a,'trace_edge',side_effect=lambda edges,s,e,radius:(a.straight(s,e),False)), \
     patch.object(a.tk,'Toplevel',Widget,create=True),patch.object(a.tk,'Frame',Widget,create=True), \
     patch.object(a.tk,'Button',Widget,create=True),patch.object(a.tk,'Checkbutton',Widget,create=True), \
     patch.object(a.tk,'Label',Widget,create=True),patch.object(a.tk,'Canvas',Widget,create=True), \
     patch.object(a.tk,'Scrollbar',Widget,create=True),patch.object(a.tk,'Scale',Widget,create=True), \
     patch.object(a.tk,'StringVar',Variable,create=True),patch.object(a.tk,'BooleanVar',Variable,create=True),patch.object(a.tk,'IntVar',Variable,create=True), \
     patch.object(a.ImageTk,'PhotoImage',photo),patch.object(a.messagebox,'askyesno',side_effect=answer,create=True), \
     patch.object(a.messagebox,'showinfo',create=True),patch.object(a.messagebox,'showerror',create=True):
    editor=a.Editor(Widget(),img,e);assert editor.saved and len(questions)==2
    assert any('CONFIRMED removed=' in x for x in e.actions)
print('OK: simulated GUI confirmation, saved state and large-zoom tile rendering')

# End-to-end orchestration with mocked RF/SAM and real PNG outputs: baseline at
# half resolution must be upsampled to ORIGINAL dimensions before editing.
class FakeSAM:
    def __init__(self,img):self.w,self.h=img.size
    def predict(self,face,box=None):
        mask=np.zeros((self.h,self.w),bool);mask[5:self.h-5,5:self.w-5]=True
        return mask,.8
class FakeEditor:
    def __init__(self,root,img,edit):
        assert img.size==(120,80) and edit.mask.shape==(80,120)
        with patch.object(a,'trace_edge',side_effect=lambda edges,s,e,radius:(a.straight(s,e),False)):
            for p in [(20,20),(40,20),(40,40),(20,40)]:edit.add_point(p,20)
            edit.close_preview(20);edit.apply()
        self.saved=True
with tempfile.TemporaryDirectory() as d:
    photo=Path(d)/'original.png';Image.new('RGB',(120,80),(40,80,120)).save(photo);orig=photo.read_bytes()
    with patch.object(a.tk,'Tk',Widget,create=True),patch.object(a.tk,'Label',Widget,create=True), \
         patch.object(a.tk,'StringVar',Variable,create=True),patch.object(a.filedialog,'askopenfilename',return_value=str(photo),create=True), \
         patch.object(a.filedialog,'askdirectory',return_value=d,create=True),patch.object(a.messagebox,'showinfo',create=True), \
         patch.object(a.messagebox,'showerror',create=True),patch.object(a,'load_image',return_value=Image.new('RGB',(60,40))), \
         patch.object(a,'choose_point',return_value=(20,15)),patch.object(a,'session',return_value=object()), \
         patch.object(a,'select_rf',return_value=((.9,None,(0,0,59,39)),1)),patch.object(a,'SAM2',FakeSAM),patch.object(a,'Editor',FakeEditor):
        assert a.main()==0
    dirs=list(Path(d).glob('Retouch_RF_SAM2_*'));assert len(dirs)==1
    assert Image.open(dirs[0]/'2_AFTER.png').size==(120,80)
    assert 'CONFIRMED removed=' in (dirs[0]/'result.txt').read_text() and photo.read_bytes()==orig
print('OK: end-to-end output, original resolution and original photo preserved')
