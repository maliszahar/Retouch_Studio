"""Standalone visual probe. No photos/weights/envs and no plugin rebuild."""
import hashlib
import json
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parents[1]
TOOL=ROOT/'tools/retouch_photo_test'
ENGINE=ROOT/'Retouch_Studio/local_engine'
OUT=ROOT/'Retouch_Photo_Test_1.3.1.zip'
PREFIX='Retouch_Photo_Test_1.3.1/'


def payload():
    names=('START_PHOTO_TEST.bat','start_photo_test.ps1','photo_test.py','selection.py','README_uk.md','TESTING_1.3.1_uk.md')
    files={name:(TOOL/name).read_bytes() for name in names}
    # Windows PowerShell treats typographic quote characters as delimiters,
    # even inside strings using straight quotes. Fail before shipping a ZIP.
    ps_bytes=files['start_photo_test.ps1']
    if not ps_bytes.startswith(b'\xef\xbb\xbf'):
        raise ValueError('Windows PowerShell 5.1 launcher requires UTF-8 BOM')
    ps=ps_bytes.decode('utf-8-sig')
    if any(c in ps for c in '\u2018\u2019\u201c\u201d'):
        raise ValueError('Smart quotes are forbidden in the PowerShell launcher; use escaped ASCII quotes')
    if any(c in ps for c in '\u2013\u2014\u00a0\u200b\u200c\u200d\u2060\ufeff'):
        raise ValueError('Typographic dashes and hidden Unicode are forbidden in the PowerShell launcher')
    bat=files['START_PHOTO_TEST.bat'].replace(b'\r\n',b'\n').replace(b'\n',b'\r\n')
    files['START_PHOTO_TEST.bat']=bat
    files['probe.py']=(ROOT/'tools/retouch_weights_check/probe.py').read_bytes()
    for name in ('retouch_core.py','retouch_candidate.py','retouch_local.py','retouch_texture.py'):
        files[name]=(ENGINE/name).read_bytes()
    for name in ('__init__.py','unet.py','detection_unet_in.py','detection_module.py','inpainting_unet.py','gconv.py','LICENSE_ModelScope.txt'):
        files['retouch_vendor/'+name]=(ENGINE/'retouch_vendor'/name).read_bytes()
    for name in ('__init__.py','face_bisenet.py','face_resnet.py','LICENSE_face_parsing.txt','LICENSE_torchvision.txt'):
        files['vendor/'+name]=(TOOL/'vendor'/name).read_bytes()
    receipt={'version':'1.3.1','weights_included':False,'photos_included':False,
             'files':{n:{'size':len(d),'sha256':hashlib.sha256(d).hexdigest()} for n,d in sorted(files.items())}}
    files['package_files.json']=(json.dumps(receipt,indent=2)+'\n').encode()
    return files


def main():
    files=payload() # validate launchers BEFORE opening/truncating the output
    with zipfile.ZipFile(OUT,'w') as z:
        for name,data in sorted(files.items()):
            info=zipfile.ZipInfo(PREFIX+name,(2026,12,3,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;info.external_attr=0o100644<<16
            z.writestr(info,data)
    with zipfile.ZipFile(OUT) as z:assert z.testzip() is None
    print(OUT.name,OUT.stat().st_size,hashlib.sha256(OUT.read_bytes()).hexdigest())


if __name__=='__main__':main()
