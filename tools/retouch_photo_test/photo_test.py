"""One known reference photo / user-selected mother: local visual research only.

No generic face detection or Photoshop integration is claimed. Geometry is
calibrated to an EXACT RGB reference; another image is rejected before inference.
Parser CPU child exits before ABPN CUDA child. No original/model is modified.
"""
import argparse
import hashlib
import io
import json
import os
import re
from pathlib import Path
import sys
import threading
import time
import urllib.request
import uuid

import probe

VERSION="1.0.0"
ROOT=Path(__file__).resolve().parent
REFERENCE_SIZE=(3840,5760)
REFERENCE_FILE_SHA="8e3127be5e136097223e9238018fc9d36ca7cde75829445381588be392a75f94"
REFERENCE_RGB_SHA="f9b85659ac96b988cd3332afd04e493e2c55947ca63f138de94563bafec650c4"
ROI=(1360,1140,1980,1880)
PARSER_SIZE=55361505
PARSER_SHA="18c44e06b77e47da86fe2b48fac78e0ccbd0b5241c829f9487ebf7fd4a6389e6"
PARSER_URL="https://github.com/yakhyo/face-parsing/releases/download/weights/resnet18.pt"
DEFAULT_MODELS=r"D:\model AI fotoshop\retouch_photo_test_1.0.0"


def error(code,message):raise probe.ProbeError(code,message)


def report_base():
    return {"tool":"Retouch Photo Test", "version":VERSION, "status":"error", "photos_used":False,
            "quality_validated":False,"photoshop_tested":False,"uploads":False,"packages_installed":False,
            "mode":"abpn_blend_only_no_whitening_no_inpainting", "selection":"user_selected_mother",
            "roi_method":"fixed_geometry_for_exact_rgb_reference_NOT_generic_detection",
            "roi":list(ROI),"beard_moles_freckles_tattoos_protected":False}


def verify_parser(path):
    p=Path(path)
    if p.is_symlink() or not p.is_file():error("parser_missing","Немає перевірених ваг parsing.")
    if p.stat().st_size!=PARSER_SIZE:error("parser_size","Неправильний розмір parsing-ваг. Наявний файл не видалявся.")
    digest=hashlib.sha256()
    with p.open('rb') as stream:
        for part in iter(lambda:stream.read(1024*1024),b''):digest.update(part)
    if digest.hexdigest()!=PARSER_SHA:error("parser_hash","Parsing SHA-256 не збігається. Наявний файл не змінювався.")
    return p


def download_parser(root):
    folder=Path(root)
    if not folder.is_absolute():error("model_root","Потрібна абсолютна окрема папка тестових моделей.")
    for parent in [folder,*folder.parents]:
        if parent.is_symlink() or getattr(parent,'is_junction',lambda:False)():error("model_link","Папка моделей не може бути посиланням.")
    folder.mkdir(parents=True,exist_ok=True)
    target=folder/'resnet18.pt'
    if target.exists():verify_parser(target);return target
    partial=folder/('resnet18.'+uuid.uuid4().hex+'.part')
    try:
        count=0
        # Public author asset, no login, cookies, tokens or implicit agreement.
        with urllib.request.urlopen(PARSER_URL,timeout=30) as response, partial.open('xb') as out:
            while True:
                data=response.read(1024*1024)
                if not data:break
                count+=len(data)
                if count>PARSER_SIZE:error('parser_size','Сервер повернув завеликий файл.')
                out.write(data)
        verify_parser(partial)
        # Same-folder hard link is atomic and refuses overwriting an existing
        # file even if another test created it between the checks (NTFS).
        try:os.link(partial,target)
        except FileExistsError:verify_parser(target)
        except OSError:
            if sys.platform!='win32':raise
            # Windows rename refuses an existing destination, including exFAT
            # volumes without hard-link support. Never use os.replace().
            try:os.rename(partial,target)
            except FileExistsError:verify_parser(target)
        return target
    finally:
        if partial.exists():partial.unlink() # ONLY our newly-created partial


def reference(path):
    from PIL import Image,ImageCms,ImageOps
    with Image.open(path) as raw:
        if raw.width*raw.height>40_000_000:error('photo_size','Ліміт — 40 Мп.')
        if raw.mode!='RGB':error('photo_mode','Цей тест приймає тільки вихідне RGB-фото, не CMYK/16-bit/скриншот.')
        profile=raw.info.get('icc_profile')
        if profile:
            desc=ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(profile))).strip()
            if desc!='sRGB IEC61966-2.1':error('photo_profile','Цей перший тест підтримує тільки sRGB оригінал; автоматичної конвертації немає.')
        image=ImageOps.exif_transpose(raw).copy()
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
    # Byte-identical JPEG is safe even if libjpeg builds differ in last-bit
    # decode rounding. Otherwise allow ONLY a bit-identical decoded reference.
    if image.size!=REFERENCE_SIZE or (digest.hexdigest()!=REFERENCE_FILE_SHA and hashlib.sha256(image.tobytes()).hexdigest()!=REFERENCE_RGB_SHA):
        error('wrong_photo','Потрібне саме надане раніше 0Q5A0942 копия.jpg (3840×5760), не інша копія/скриншот/змінений варіант. Координати до іншого фото не застосовано.')
    return image


def write_png(image,path):
    # Fresh PNG with only an sRGB profile; no EXIF/camera/GPS or original path.
    from PIL import Image,ImageCms
    clean=Image.frombytes(image.mode,image.size,image.tobytes())
    icc=ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
    with Path(path).open('xb') as stream:clean.save(stream,format='PNG',icc_profile=icc)


def parsing(photo,checkpoint,out,report):
    verify_parser(checkpoint)
    image=reference(photo).crop(ROI)
    report['photos_used']=True
    import numpy as np
    import torch
    from vendor.face_bisenet import BiSeNet
    from retouch_candidate import face_allowance
    from PIL import Image
    torch.set_num_threads(2)
    model=BiSeNet(19,backbone_name='resnet18')
    model.load_state_dict(torch.load(str(checkpoint),map_location='cpu',weights_only=True),strict=True)
    model=model.cpu().eval()
    resized=np.asarray(image.resize((512,512),Image.Resampling.BILINEAR)).astype(np.float32)/255
    tensor=(resized-np.array([.485,.456,.406],np.float32))/np.array([.229,.224,.225],np.float32)
    tensor=torch.from_numpy(tensor.transpose(2,0,1).copy())[None]
    start=time.perf_counter()
    with torch.inference_mode():logits=model(tensor)[0]
    if tuple(logits.shape)!=(1,19,512,512) or not torch.isfinite(logits).all().item():
        error('parser_output','Некоректний вихід BiSeNet.')
    probabilities=torch.softmax(logits.float(),dim=1)[0].numpy()
    alpha,info=face_allowance(probabilities,(image.height,image.width))
    report.update(parser_guard=info,parser_inference_ms=round((time.perf_counter()-start)*1000,1),
                  parser_device='cpu_explicit',parser_sha256=PARSER_SHA,
                  parser_strict_load=True,allowed_pixels=int(np.count_nonzero(alpha)))
    write_png(image,out/'BEFORE.png')
    overlay=np.asarray(image).copy().astype(np.float32)
    green=np.array([0,220,120],np.float32)
    opacity=alpha[:,:,None]*.45
    overlay=np.rint(overlay*(1-opacity)+green*opacity).astype(np.uint8)
    write_png(Image.fromarray(overlay),out/'PROTECTION.png')
    # A separate label diagnostic, not a fallback effect mask.
    labels=Image.fromarray(probabilities.argmax(axis=0).astype(np.uint8)*13).resize(image.size,Image.Resampling.NEAREST)
    with (out/'PARSING_LABELS.png').open('xb') as stream:labels.save(stream,format='PNG')
    if info['status']!='candidate_only':error('face_guard_skipped','Parsing ненадійний: ретуш пропущено. Надішліть RESULT.txt, BEFORE.png і PROTECTION.png.')
    with (out/'allowance.npy').open('xb') as stream:np.save(stream,alpha,allow_pickle=False)
    report['status']='success'


def render_outputs(image,corrected,alpha,out,write=True):
    """Only this known mother's ROI may change. No JPEG recompression outside it."""
    import numpy as np
    from PIL import Image
    from retouch_core import composite
    source=np.asarray(image)
    x0,y0,x1,y1=ROI
    crop=source[y0:y1,x0:x1]
    if corrected.shape!=crop.shape or corrected.dtype!=source.dtype or alpha.shape!=crop.shape[:2]:
        error('geometry','Native ROI результат має неправильну геометрію/глибину.')
    if not np.isfinite(alpha).all() or (alpha<0).any() or (alpha>1).any():error('alpha','Некоректна effect alpha.')
    if not alpha.any():error('empty_alpha','Порожня захищена шкіра: ретуш пропущено.')
    checks={'zero_strength_bitwise':np.array_equal(composite(crop,corrected,alpha,0),crop)}
    outputs={}
    for label,amount in [('35',.35),('70',.70)]:
        result=composite(crop,corrected,alpha,amount)
        checks['outside_effect_bitwise_'+label]=np.array_equal(result[alpha==0],crop[alpha==0])
        outputs[label]=result
        if write:write_png(Image.fromarray(result),out/('MOTHER_'+label+'.png'))
    full=source.copy();full[y0:y1,x0:x1]=outputs['70']
    checks['outside_mother_roi_bitwise']=all(np.array_equal(a,b) for a,b in [
        (full[:y0],source[:y0]),(full[y1:],source[y1:]),
        (full[y0:y1,:x0],source[y0:y1,:x0]),(full[y0:y1,x1:],source[y0:y1,x1:])])
    checks['child_below_roi_untouched']=np.array_equal(full[y1:],source[y1:])
    if not all(checks.values()):error('isolation','Порушено побітову ізоляцію: результат не прийнято.')
    if write:write_png(Image.fromarray(full),out/'FULL_70.png')
    return checks,{label:int(np.count_nonzero(np.any(result!=crop,axis=2))) for label,result in outputs.items()}


def retouch(photo,checkpoint,out,report):
    import numpy as np
    from retouch_candidate import infer_blend_map,SRGB
    from retouch_core import blend_rgb
    image=reference(photo)
    report['photos_used']=True
    crop=np.asarray(image.crop(ROI))
    with (out/'allowance.npy').open('rb') as stream:alpha=np.load(stream,allow_pickle=False,max_header_size=2048)
    if alpha.shape!=crop.shape[:2] or alpha.dtype!=np.float32:error('alpha','Невірна захисна маска.')
    start=time.perf_counter()
    field=infer_blend_map(crop,checkpoint,color_profile=SRGB,explicit_research=True)
    corrected=blend_rgb(crop,field)
    import torch
    report.update(torch=str(torch.__version__),gpu=torch.cuda.get_device_name(),
                  peak_allocated_mib=round(torch.cuda.max_memory_allocated()/1048576,1),
                  peak_reserved_mib=round(torch.cuda.max_memory_reserved()/1048576,1),
                  blend_min=float(field.min()),blend_max=float(field.max()),blend_mean=float(field.mean()),blend_std=float(field.std()))
    checks,changed=render_outputs(image,corrected,alpha,out)
    report.update(status='success',checks=checks,changed_pixels=changed,
                  retouch_including_load_and_save_ms=round((time.perf_counter()-start)*1000,1),
                  generator_sha256=probe.EXPECTED_SHA,strengths=[.35,.70],output_dtype='uint8',
                  output_profile=SRGB,unload_policy='child_exit_before_next_stage')


def monitor_parent(alive, terminate=os._exit, interval=1):
    while True:
        if not alive():
            terminate(124)
            return
        time.sleep(interval)


def start_parent_guard(pid):
    if not pid or pid<1:error('parent_missing','Немає батьківського контролера; модель не запускається.')
    if sys.platform=='win32':
        import ctypes
        from ctypes import wintypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
        kernel.OpenProcess.restype=wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD]
        kernel.WaitForSingleObject.restype=wintypes.DWORD
        handle=kernel.OpenProcess(0x00100000,False,pid)
        if not handle:error('parent_missing','Батьківський контролер уже завершився.')
        alive=lambda:kernel.WaitForSingleObject(handle,0)==258
    else:
        alive=lambda:os.getppid()==pid
    if not alive():error('parent_missing','Батьківський контролер уже завершився.')
    threading.Thread(target=monitor_parent,args=(alive,),daemon=True).start()


def safe_diagnostic(exception,args):
    text=str(exception)
    paths=[str(ROOT),str(Path.home()),str(sys.prefix)]
    paths += [str(getattr(args,key,'')) for key in ('photo','checkpoint','runtime','models','out')]
    for path in sorted((p for p in paths if len(p)>2),key=len,reverse=True):
        text=text.replace(path,'<local-path>')
        text=text.replace(path.replace('\\','/'),'<local-path>')
    # Library tracebacks sometimes mention other absolute Windows build paths.
    text=re.sub(r"[A-Za-z]:[\\/][^\r\n\"']+",'<local-path>',text)
    return text[:3000]


def child(args):
    report=report_base();report['stage']=args.stage
    try:
        start_parent_guard(args.parent_pid)
        probe.verify_runtime(args.runtime)
        if probe.engine_is_running():error('engine_running','Зупиніть локальний рушій і закрийте Photoshop/Skin Compare перед тестом.')
        if args.stage=='preflight':
            probe.offline()
            reference(args.photo)
            info=probe.checkpoint_info(args.checkpoint)
            report.update(info,photos_used=True)
            if not info['checkpoint_matches_candidate']:error('checkpoint_differs','Невірний generator checkpoint. Ваги не змінювалися.')
            report['status']='success'
        elif args.stage=='download':
            path=download_parser(args.models)
            report.update(status='success',parser_sha256=PARSER_SHA,parser_bytes=path.stat().st_size)
        else:
            probe.offline()
            if args.stage=='parse':parsing(args.photo,Path(args.models)/'resnet18.pt',Path(args.out),report)
            elif args.stage=='retouch':retouch(args.photo,args.checkpoint,Path(args.out),report)
            else:error('stage','Невідомий етап.')
    except Exception as e:
        report.update(status='error',error_type=type(e).__name__,error_code=e.code if isinstance(e,probe.ProbeError) else 'unexpected_'+args.stage,
                      message_uk=str(e) if isinstance(e,probe.ProbeError) else 'Помилка на вказаному етапі. Нічого не перевстановлюйте; надішліть RESULT.txt.')
        if not isinstance(e,probe.ProbeError):report['diagnostic']=safe_diagnostic(e,args)
    return report


def main():
    parser=argparse.ArgumentParser()
    for name in ('photo','checkpoint','runtime','out'):parser.add_argument('--'+name,required=True)
    parser.add_argument('--models',default=DEFAULT_MODELS)
    parser.add_argument('--stage',choices=['preflight','download','parse','retouch'])
    parser.add_argument('--parent-pid',type=int)
    args=parser.parse_args()
    if args.stage:
        print(json.dumps(child(args),ensure_ascii=True));return 0
    out=Path(args.out)
    if not out.is_dir() or any(out.iterdir()):raise SystemExit('Need a NEW empty output directory')
    report=report_base();report['stages']=[]
    began=time.perf_counter()
    try:
        probe.verify_runtime(args.runtime)
        for stage in ('preflight','download','parse','retouch'):
            print({'preflight':'Перевірка точного оригіналу і generator checkpoint...', 'download':'Допоміжна модель: перевірка / завантаження...',
                   'parse':'Захист обличчя мами (CPU, окремий процес)...',
                   'retouch':'AI blend-map обличчя мами (CUDA, окремий процес)...'}[stage],flush=True)
            command=[sys.executable,'-s',str(Path(__file__).resolve()),'--stage',stage,
                     '--photo',args.photo,'--checkpoint',args.checkpoint,'--runtime',args.runtime,
                     '--models',args.models,'--out',args.out,'--parent-pid',str(os.getpid())]
            value=probe.run_child(command,timeout=300 if stage=='download' else 180)
            report['stages'].append(value)
            if value.get('photos_used'):report['photos_used']=True
            if value['status']!='success':
                report.update(error_code=value.get('error_code'),message_uk=value.get('message_uk'));break
        else:report['status']='success'
    except Exception as e:
        report.update(error_type=type(e).__name__,error_code=e.code if isinstance(e,probe.ProbeError) else 'launcher',
                      message_uk=str(e) if isinstance(e,probe.ProbeError) else 'Не вдалося виконати тест; надішліть RESULT.txt.')
    report['wall_ms']=round((time.perf_counter()-began)*1000,1)
    report['all_child_exits_confirmed']=(bool(report['stages']) and all(s.get('child_exit_confirmed') for s in report['stages'])
                                         and report.get('error_code')!='child_exit_unconfirmed')
    with (out/'RESULT.txt').open('x',encoding='utf-8') as stream:json.dump(report,stream,ensure_ascii=False,indent=2)
    print('ГОТОВО. Надішліть RESULT.txt, BEFORE.png, MOTHER_35.png, MOTHER_70.png і PROTECTION.png.' if report['status']=='success'
          else 'Тест не завершений. Надішліть RESULT.txt та наявні BEFORE.png / PROTECTION.png.')
    return 0 if report['status']=='success' else 1


if __name__=='__main__':raise SystemExit(main())
