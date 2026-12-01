"""Filesystem safety tests. These do not run on Windows or exercise its GUI."""
import sys,tempfile,os,types
from pathlib import Path
from unittest.mock import patch
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'Retouch_Studio'/'Retouch_Lasso'))
# tkinter is optional in Linux test environment; Windows environment includes it.
try: import tkinter
except ImportError:
 t=types.ModuleType('tkinter'); t.messagebox=types.SimpleNamespace();sys.modules['tkinter']=t
import organize_tests as o

def initial(base):
 (base/'Retouch_Studio_1.9.3').mkdir();(base/'Retouch_Studio_1.9.3'/'2_LASSO.bat').write_text('do not touch')
 (base/'Retouch_Studio_1.9.3'/'.lasso_env').mkdir();(base/'Retouch_Studio_1.9.3'/'.lasso_env'/'data').write_text('env')
 for x in ['local_engine','Retouch_Lasso','Retouch_Studio_1.9.7','ТЕСТ_DFINE_1.8.3','ВИПРАВЛЕННЯ_SAM_1.8.7','unrelated']:
  (base/x).mkdir();(base/x/'untouched.data').write_text('personal/model data')
 (base/'Retouch_Studio_1.9.7.zip').write_text('zip')

with tempfile.TemporaryDirectory() as t:
 p=Path(t);initial(p); names,skipped=o.plan(p)
 assert set(names)=={'Retouch_Studio_1.9.7','ТЕСТ_DFINE_1.8.3','ВИПРАВЛЕННЯ_SAM_1.8.7'} and not skipped
 moved,errors,skip=o.move_folders(p,names);assert set(moved)==set(names) and not errors and not skip
 for n in moved:
  assert not (p/n).exists() and (p/o.ARCHIVE/n/'untouched.data').read_text()=='personal/model data'
 for n in ('local_engine','Retouch_Lasso','unrelated'):
  assert (p/n/'untouched.data').read_text()=='personal/model data'
 assert (p/'Retouch_Studio_1.9.3'/'.lasso_env'/'data').read_text()=='env'
 assert (p/'Retouch_Studio_1.9.7.zip').read_text()=='zip'
 assert o.plan(p)==([],[])
 print('OK: whitelisted folders moved intact, 1.9.3 env, app, unrelated and ZIP stay; repeat is safe')

with tempfile.TemporaryDirectory() as t:
 p=Path(t);initial(p);(p/o.ARCHIVE).mkdir();(p/o.ARCHIVE/'ТЕСТ_DFINE_1.8.3').mkdir()
 (p/o.ARCHIVE/'ТЕСТ_DFINE_1.8.3'/'original').write_text('keep')
 names,skip=o.plan(p);assert 'ТЕСТ_DFINE_1.8.3' in skip and 'ТЕСТ_DFINE_1.8.3' not in names
 o.move_folders(p,names+['ТЕСТ_DFINE_1.8.3','local_engine'])
 assert (p/'ТЕСТ_DFINE_1.8.3'/'untouched.data').is_file()
 assert (p/o.ARCHIVE/'ТЕСТ_DFINE_1.8.3'/'original').read_text()=='keep' and (p/'local_engine').is_dir()
 print('OK: destination conflicts and non-whitelisted entries never overwritten or moved')

with tempfile.TemporaryDirectory() as t:
 p=Path(t);initial(p)
 (p/'ТЕСТ_MASK2FORMER_1.8.4').symlink_to(p/'unrelated',target_is_directory=True)
 names,skip=o.plan(p);assert 'ТЕСТ_MASK2FORMER_1.8.4' in skip
 (p/o.ARCHIVE).symlink_to(p/'unrelated',target_is_directory=True)
 try:o.plan(p);assert False
 except ValueError:pass
 assert (p/'ТЕСТ_MASK2FORMER_1.8.4').is_symlink() and (p/'unrelated'/'untouched.data').is_file()
 print('OK: linked candidate and linked archive refused')

with tempfile.TemporaryDirectory() as t:
 p=Path(t);initial(p);names,_=o.plan(p)
 (p/o.ARCHIVE).mkdir();(p/o.ARCHIVE/names[0]).mkdir()
 moved,errors,skip=o.move_folders(p,names)
 assert names[0] in skip and (p/names[0]).exists() and (p/o.ARCHIVE/names[0]).exists()
 print('OK: newly created destination after confirmation is not overwritten')

with tempfile.TemporaryDirectory() as t:
 p=Path(t)
 try:o.plan(p);assert False
 except ValueError:pass
 assert list(p.iterdir())==[]
 print('OK: refuses wrong installation location before any changes')

# Simulate cancellation in the Tk confirmation flow; no archive is created.
with tempfile.TemporaryDirectory() as t:
 p=Path(t);initial(p)
 window=types.SimpleNamespace(withdraw=lambda:None,destroy=lambda:None)
 box=types.SimpleNamespace(NO='no',askyesno=lambda *a,**kw:False,showinfo=lambda *a,**kw:None,showerror=lambda *a,**kw:None)
 with patch.object(o,'__file__',str(p/'Retouch_Lasso'/'organize_tests.py')), patch.object(o.tk,'Tk',return_value=window,create=True), patch.object(o,'messagebox',box):o.main()
 assert not (p/o.ARCHIVE).exists() and (p/'Retouch_Studio_1.9.7').is_dir()
 print('OK: cancelling organizer changes nothing (mock GUI)')
