"""Real OpenCV MEMORY parsing, Unicode-path regressions; not Windows/PS QA."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

ENGINE = Path(__file__).resolve().parents[1]/'Retouch_Studio/local_engine'
sys.path.insert(0,str(ENGINE))
import retouch_detector as detector


@pytest.mark.parametrize('folder', ['ПОРІВНЯННЯ_МОДЕЛЕЙ_1.8.0', 'Plugin Photoshop/Шлях з пробілами/.comparison_env'])
def test_real_cascade_reads_unicode_file_with_python_not_opencv_filename(tmp_path,monkeypatch,folder):
    target=tmp_path/folder/detector.CASCADE_NAME;target.parent.mkdir(parents=True)
    original=detector.CASCADE_PATH.read_bytes();target.write_bytes(original)
    assert len(original)==detector.CASCADE_SIZE
    assert hashlib.sha256(original).hexdigest()==detector.CASCADE_SHA256
    classifier=cv2.CascadeClassifier;storage=cv2.FileStorage;events=[]
    def create_classifier(*args,**kwargs):
        assert not args and not kwargs, 'Windows native filename API MUST NOT receive a path'
        events.append('empty classifier');return classifier()
    def create_storage(source,flags):
        assert source.startswith('<?xml') and flags & cv2.FILE_STORAGE_MEMORY
        events.append('XML content');return storage(source,flags)
    monkeypatch.setattr(cv2,'CascadeClassifier',create_classifier)
    monkeypatch.setattr(cv2,'FileStorage',create_storage)
    monkeypatch.setattr(cv2,'data',SimpleNamespace(haarcascades='MISSING/НЕ ІСНУЄ/'))
    cascade=detector.load_cascade(target)
    assert not cascade.empty()
    # Classifier still works AFTER FileStorage.release, on a synthetic blank.
    assert len(cascade.detectMultiScale(np.zeros((256,256),np.uint8)))==0
    assert events==['XML content','empty classifier'] and target.read_bytes()==original
    assert list(target.parent.iterdir())==[target], 'no temporary files/site-packages repair'


@pytest.mark.parametrize('damage', ['missing','truncated','same_size_corrupt'])
def test_missing_or_changed_bundle_fails_before_native_parse(tmp_path,monkeypatch,damage):
    target=tmp_path/detector.CASCADE_NAME
    if damage!='missing':
        data=detector.CASCADE_PATH.read_bytes()
        if damage=='truncated':data=data[:100]
        else:data=b'!'+data[1:]
        target.write_bytes(data)
    monkeypatch.setattr(cv2,'FileStorage',lambda *a,**kw:pytest.fail('must validate before native parsing'))
    with pytest.raises(ValueError) as error:detector.load_cascade(target)
    assert 'У runtime відсутній' not in str(error.value)


@pytest.mark.parametrize('opened,read_result',[(False,False),(True,False)])
def test_memory_storage_released_on_every_parse_failure(monkeypatch,opened,read_result):
    events=[]
    class Storage:
        def isOpened(self):return opened
        def getFirstTopLevelNode(self):return 'node'
        def release(self):events.append('released')
    monkeypatch.setattr(cv2,'FileStorage',lambda text,flags:Storage())
    monkeypatch.setattr(cv2,'CascadeClassifier',lambda:SimpleNamespace(read=lambda node:read_result,empty=lambda:True))
    with pytest.raises(ValueError):detector.load_cascade()
    assert events==['released']


def test_actual_child_loads_xml_from_cyrillic_path(tmp_path):
    target=tmp_path/'МОДЕЛІ з пробілами'/detector.CASCADE_NAME;target.parent.mkdir();target.write_bytes(detector.CASCADE_PATH.read_bytes())
    code="import sys,numpy as np;from retouch_detector import load_cascade;m=load_cascade(sys.argv[1]);assert not m.empty();assert len(m.detectMultiScale(np.zeros((128,128),np.uint8)))==0;print('memory-detector-ok')"
    result=subprocess.run([sys.executable,'-c',code,str(target)],cwd=ENGINE,capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stderr
    assert result.stdout.strip()=='memory-detector-ok' and 'FileStorage::Impl::open' not in result.stderr


def test_actual_prepare_uses_bundled_detector_without_cv2_data(monkeypatch):
    import retouch_worker as worker
    import retouch_candidate as candidate
    import people_worker as pw
    # Isolate missing model files ONLY. This test does not claim neural inference.
    monkeypatch.setattr(candidate,'verified_file',lambda *a:Path('synthetic-checkpoint-verification-stub'))
    monkeypatch.setattr(cv2,'data',SimpleNamespace(haarcascades='MISSING/Кирилиця/'))
    monkeypatch.setenv('RS_RETOUCH_WEIGHTS',json.dumps({}))
    rgb=np.full((256,256,3),128,np.uint8);mask=np.full((256,256),255,np.uint8)
    p={'mode':'soft','jpeg':pw.png(rgb),'mask':pw.png(mask),'skin':pw.png(mask),'peers':[]}
    # Genuine detector successfully ran, then ambiguity/semantic safety rejects
    # a blank synthetic image, rather than crashing on the environment's path.
    with pytest.raises(ValueError,match='впевнено знайдене'):worker.prepare(p)


def test_shipped_worker_no_longer_opens_runtime_cascade_by_filename():
    source=(ENGINE/'retouch_worker.py').read_text()
    assert 'cv2.data.haarcascades' not in source
    assert 'cascade = load_cascade()' in source
