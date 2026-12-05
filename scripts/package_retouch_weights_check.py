"""Build only the standalone TXT-report probe, NEVER the plugin or weights."""
import hashlib
import json
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parents[1]
TOOL=ROOT/'tools/retouch_weights_check'
ENGINE=ROOT/'Retouch_Studio/local_engine'
OUT=ROOT/'Retouch_Weights_Check_1.0.0.zip'
PREFIX='Retouch_Weights_Check_1.0.0/'


def payload():
    files={name:(TOOL/name).read_bytes() for name in ('START_CHECK.bat','start_check.ps1','probe.py','README_uk.md','TESTING_1.0.0_uk.md')}
    files['START_CHECK.bat']=files['START_CHECK.bat'].replace(b'\r\n',b'\n').replace(b'\n',b'\r\n')
    files['retouch_core.py']=(ENGINE/'retouch_core.py').read_bytes()
    for name in ('__init__.py','unet.py','LICENSE_ModelScope.txt'):
        files['retouch_vendor/'+name]=(ENGINE/'retouch_vendor'/name).read_bytes()
    receipt={'version':'1.0.0','models_included':False,
             'files':{name:{'size':len(data),'sha256':hashlib.sha256(data).hexdigest()} for name,data in sorted(files.items())}}
    files['package_files.json']=(json.dumps(receipt,indent=2)+'\n').encode('utf-8')
    return files


def main():
    with zipfile.ZipFile(OUT,'w') as archive:
        for name,data in sorted(payload().items()):
            info=zipfile.ZipInfo(PREFIX+name,(2026,12,3,0,0,0))
            info.compress_type=zipfile.ZIP_DEFLATED
            info.external_attr=0o100644<<16
            archive.writestr(info,data)
    with zipfile.ZipFile(OUT) as archive:
        assert archive.testzip() is None
    print(OUT.name,OUT.stat().st_size,hashlib.sha256(OUT.read_bytes()).hexdigest())


if __name__=='__main__':main()
