"""Window-manager requests and the unchanged fit algorithm, without Tk/display."""
import ast
import json
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace as NS
import numpy as np
import pytest

ROOT=Path(__file__).resolve().parents[1]
ENGINE=ROOT/'Retouch_Studio/local_engine'
LASSO=ROOT/'Retouch_Studio/Retouch_Lasso'
sys.path[:0]=[str(ENGINE),str(LASSO)]
from lasso_window import maximize_window
from lasso_core import Viewport


class Root:
    def __init__(self, fail_state=False, fail_hint=False):
        self.calls=[];self.fail_state=fail_state;self.fail_hint=fail_hint
    def state(self, value):
        self.calls.append(('state',value))
        if self.fail_state:raise RuntimeError('unsupported state')
    def attributes(self, key, value):
        self.calls.append(('hint',key,value))
        if self.fail_hint:raise RuntimeError('unsupported hint')
    def update_idletasks(self):self.calls.append(('layout',))


def test_windows_maximize_before_final_layout_no_borderless_or_normal():
    root=Root();assert maximize_window(root)
    assert root.calls==[('state','zoomed'),('layout',)]


def test_alternative_manager_hint_and_failure_keep_editor_usable():
    root=Root(fail_state=True);assert maximize_window(root)
    assert root.calls==[('state','zoomed'),('hint','-zoomed',True),('layout',)]
    root=Root(True,True);assert not maximize_window(root)
    assert root.calls[-1]==('layout',)


@pytest.mark.parametrize('photo,canvas', [((6000,4000),(1500,900)),((4000,6000),(1500,900)),((500,500),(2200,1250))])
def test_original_first_fit_uses_entire_final_canvas_without_cropping(photo,canvas):
    tree=ast.parse((LASSO/'mask_lasso.py').read_text())
    cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='App')
    method=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='_first_fit')
    scope={};exec(compile(ast.fix_missing_locations(ast.Module(body=[method],type_ignores=[])),'original-first-fit','exec'),scope)
    vp=Viewport(*photo,1200,800);mask=np.arange(100,dtype=np.uint8).reshape(10,10);original=mask.copy();redraw=[]
    app=NS(vp=vp,canvas=NS(winfo_width=lambda:canvas[0],winfo_height=lambda:canvas[1]),
        sess=NS(message=''),redraw=lambda:redraw.append(True))
    root=Root();assert maximize_window(root);scope['_first_fit'](app)
    assert (vp.cw,vp.ch)==canvas and redraw==[True]
    expected=min(canvas[0]/photo[0],canvas[1]/photo[1])*.97
    assert vp.zoom==pytest.approx(expected)
    corners=vp.to_screen(np.array([[0,0],photo]))
    assert np.all(corners[0]>=0) and np.all(corners[1]<=canvas)
    assert np.array_equal(mask,original)


def test_exact_new_module_in_package_and_startup_order():
    version=json.loads((ENGINE/'manifest.json').read_text())['version'];assert version=='2.0.31'
    with zipfile.ZipFile(ROOT/f'Retouch_Studio_{version}_full.zip') as z:
        assert z.read('local_engine/lasso_window.py')==(ENGINE/'lasso_window.py').read_bytes()
    code=(ENGINE/'people_worker.py').read_text()
    assert code.index('root.deiconify()')<code.index('maximize_window(root)')<code.index('root.mainloop()')
    assert 'root.state("normal")' not in code
