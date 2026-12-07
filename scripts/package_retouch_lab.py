"""2.0.38 experimental plugin: frozen allowlist + explicit retouch additions.

No directory walk over user data, no retouch weights/env/config/private photos.
Includes only a pinned, licensed OpenCV geometry-proposal XML. Older
ZIP/CCX files are never overwritten. The Lab has a separate Photoshop ID.
"""
import hashlib
import io
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT/'Retouch_Studio/local_engine'
VERSION = '2.0.38'
ADDITIONS = (
    'retouch_controller.js', 'retouch_imaging.js', 'retouch_state.js',
    'retouch_runtime.py', 'retouch_worker.py', 'retouch_core.py',
    'retouch_detector.py', 'retouch_detection/haarcascade_frontalface_default.xml',
    'retouch_detection/README_LICENSE.txt',
    'retouch_candidate.py', 'retouch_local.py', 'retouch_texture.py',
    'retouch_vendor/__init__.py', 'retouch_vendor/unet.py',
    'retouch_vendor/detection_module.py', 'retouch_vendor/detection_unet_in.py',
    'retouch_vendor/inpainting_unet.py', 'retouch_vendor/gconv.py', 'retouch_vendor/LICENSE_ModelScope.txt',
    'retouch_parsing_vendor/__init__.py', 'retouch_parsing_vendor/face_bisenet.py',
    'retouch_parsing_vendor/face_resnet.py', 'retouch_parsing_vendor/LICENSE_face_parsing.txt',
    'retouch_parsing_vendor/LICENSE_torchvision.txt',
)


def archive_bytes(entries):
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,'w') as archive:
        for name,data in sorted(entries.items()):
            if name.startswith('/') or '..' in Path(name).parts: raise ValueError('Unsafe package name')
            info=zipfile.ZipInfo(name,(2026,12,3,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED
            info.external_attr=0o100644<<16
            archive.writestr(info,data)
    with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as archive:
        assert archive.testzip() is None
        for name,data in entries.items(): assert archive.read(name)==data
    return buffer.getvalue()


def payload():
    # Check the bundled detector BEFORE generating any installer/archive.
    import sys
    sys.path.insert(0, str(ENGINE))
    from retouch_detector import CASCADE_PATH, CASCADE_SIZE, CASCADE_SHA256
    detector = CASCADE_PATH.read_bytes()
    if len(detector) != CASCADE_SIZE or hashlib.sha256(detector).hexdigest() != CASCADE_SHA256:
        raise ValueError('Bundled detector identity mismatch')
    with zipfile.ZipFile(ROOT/'Retouch_Studio/Retouch_Studio_2.0.35.ccx') as baseline:
        ccx_names=set(baseline.namelist()) | set(ADDITIONS)
    with zipfile.ZipFile(ROOT/'Retouch_Studio_2.0.35_full.zip') as baseline:
        engine_names={n.split('/',1)[1] for n in baseline.namelist() if n.startswith('local_engine/')}
    ccx={name:(ENGINE/name).read_bytes() for name in ccx_names}
    manifest=json.loads(ccx['manifest.json'])
    assert manifest['version']==VERSION and manifest['id']=='ua.agentmode.retouchstudio.retouchlab'
    assert ('v:"'+VERSION+'"').encode() in ccx['perf_trace.js']
    full={'local_engine/'+name:(ENGINE/name).read_bytes() for name in engine_names|ccx_names}
    for name in ('REGISTER_START_BUTTON.bat','START_LOCAL_ENGINE.bat','STOP_LOCAL_ENGINE.bat'):
        full[name]=(ROOT/'Retouch_Studio'/name).read_bytes()
    full[f'Retouch_Studio_{VERSION}.ccx']=archive_bytes(ccx)
    full['ПРОЧИТАЙТЕ_МЕНЕ.txt']=(ROOT/f'Retouch_Studio/ЗМІНИ_{VERSION}_uk.md').read_bytes()
    full[f'TESTING_{VERSION}_uk.md']=(ROOT/f'Retouch_Studio/TESTING_{VERSION}_uk.md').read_bytes()
    for name in full:
        if name.endswith(('.pt','.pth','.jpg','.safetensors','.log','.vbs','config.json','settings.json')) or '/runtime/' in name:
            raise ValueError('Private/generated file in package: '+name)
    return full


def build():
    full=payload();data=archive_bytes(full)
    outputs={ROOT/f'Retouch_Studio_{VERSION}_full.zip':data,ROOT/f'Retouch_Studio_{VERSION}.zip':data,
             ROOT/f'Retouch_Studio/Retouch_Studio_{VERSION}.ccx':full[f'Retouch_Studio_{VERSION}.ccx']}
    # Deterministic re-runs allowed only for this NEW version, never older ones.
    for file,content in outputs.items():
        file.write_bytes(content)
        print(file.name,len(content),hashlib.sha256(content).hexdigest())
    return outputs


if __name__=='__main__':build()
