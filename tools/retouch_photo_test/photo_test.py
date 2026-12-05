"""User-confirmed mother-face crop: local visual research only.

No generic face detection or Photoshop integration is claimed. A local preview
requires explicit user approval; its source SHA is checked before every model.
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

VERSION="1.0.3"
ROOT=Path(__file__).resolve().parent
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
            "roi_method":"user_confirmed_ROI_NO_face_recognition",
            "roi":None,"beard_moles_freckles_tattoos_protected":False}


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


def write_png(image,path):
    # Fresh PNG with only an sRGB profile; no EXIF/camera/GPS or original path.
    from PIL import Image,ImageCms
    clean=Image.frombytes(image.mode,image.size,image.tobytes())
    icc=ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
    with Path(path).open('xb') as stream:clean.save(stream,format='PNG',icc_profile=icc)


def write_skin_confidence(probability,out):
    """Viewable 16-bit grayscale diagnostic; no photo metadata or binary disguise.

    White=skin probability 1, black=0. Fixed parser space, NOT native-size alpha.
    Allows local guard debugging without checkpoint/probability-tensor uploads.
    """
    import numpy as np
    from PIL import Image
    p=np.asarray(probability)
    if p.shape!=(512,512) or not np.isfinite(p).all() or (p<0).any() or (p>1).any():
        error('skin_probability','Некоректна діагностика ймовірності шкіри.')
    pixels=np.rint(p*65535).astype(np.uint16)
    with (Path(out)/'SKIN_CONFIDENCE.png').open('xb') as stream:
        Image.fromarray(pixels).save(stream,format='PNG')
    return {'file':'SKIN_CONFIDENCE.png','encoding':'uint16_round_skin_probability_times_65535',
            'shape':[512,512],'photo_metadata_included':False}


def parsing(photo,checkpoint,out,report,approved_sha=None,roi=None):
    verify_parser(checkpoint)
    from selection import approved_photo
    original,roi=approved_photo(photo,approved_sha,roi)
    image=original.crop(roi)
    report['roi']=list(roi)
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
    report['skin_confidence_diagnostic']=write_skin_confidence(probabilities[1],out)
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
    if info['status']!='candidate_only':error('face_guard_skipped','Маска не пройшла захисну перевірку: ретуш пропущено. Надішліть RESULT.txt, PROTECTION.png і SKIN_CONFIDENCE.png.')
    with (out/'allowance.npy').open('xb') as stream:np.save(stream,alpha,allow_pickle=False)
    report['status']='success'


def render_outputs(image,corrected,alpha,out,write=True,roi=None):
    """Only the user-approved mother's ROI may change. No JPEG recompression outside it."""
    import numpy as np
    from PIL import Image
    from retouch_core import composite
    source=np.asarray(image)
    x0,y0,x1,y1=roi if roi is not None else ROI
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
    checks['below_roi_bitwise']=np.array_equal(full[y1:],source[y1:])
    if not all(checks.values()):error('isolation','Порушено побітову ізоляцію: результат не прийнято.')
    if write:write_png(Image.fromarray(full),out/'FULL_70.png')
    return checks,{label:int(np.count_nonzero(np.any(result!=crop,axis=2))) for label,result in outputs.items()}


def retouch(photo,checkpoint,out,report,approved_sha=None,roi=None):
    import numpy as np
    from retouch_candidate import infer_blend_map,SRGB
    from retouch_core import blend_rgb
    from selection import approved_photo
    image,roi=approved_photo(photo,approved_sha,roi)
    report.update(photos_used=True,roi=list(roi))
    crop=np.asarray(image.crop(roi))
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
    checks,changed=render_outputs(image,corrected,alpha,out,roi=roi)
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
            info=probe.checkpoint_info(args.checkpoint)
            report.update(info,photos_used=True)
            if not info['checkpoint_matches_candidate']:error('checkpoint_differs','Невірний generator checkpoint. Ваги не змінювалися.')
            from selection import approve_photo
            report.update(approve_photo(args.photo))
            report['roi']=report['approved_roi']
            report['status']='success'
        elif args.stage=='download':
            path=download_parser(args.models)
            report.update(status='success',parser_sha256=PARSER_SHA,parser_bytes=path.stat().st_size)
        else:
            probe.offline()
            if args.stage=='parse':parsing(args.photo,Path(args.models)/'resnet18.pt',Path(args.out),report,args.approved_sha,args.approved_roi)
            elif args.stage=='retouch':retouch(args.photo,args.checkpoint,Path(args.out),report,args.approved_sha,args.approved_roi)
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
    parser.add_argument('--approved-sha')
    parser.add_argument('--approved-roi',nargs=4,type=int)
    args=parser.parse_args()
    if args.stage:
        print(json.dumps(child(args),ensure_ascii=True));return 0
    out=Path(args.out)
    if not out.is_dir() or any(out.iterdir()):raise SystemExit('Need a NEW empty output directory')
    report=report_base();report['stages']=[]
    began=time.perf_counter()
    try:
        probe.verify_runtime(args.runtime)
        approval=None
        for stage in ('preflight','download','parse','retouch'):
            print({'preflight':'Підтвердьте обличчя мами у вікні перегляду...', 'download':'Допоміжна модель: перевірка / завантаження...',
                   'parse':'Захист обличчя мами (CPU, окремий процес)...',
                   'retouch':'AI blend-map обличчя мами (CUDA, окремий процес)...'}[stage],flush=True)
            command=[sys.executable,'-s',str(Path(__file__).resolve()),'--stage',stage,
                     '--photo',args.photo,'--checkpoint',args.checkpoint,'--runtime',args.runtime,
                     '--models',args.models,'--out',args.out,'--parent-pid',str(os.getpid())]
            if stage in ('parse','retouch'):
                if not approval or not approval.get('selection_confirmed'):error('approval_missing','Вибір обличчя не підтверджений.')
                command+=['--approved-sha',approval['approved_sha256'],'--approved-roi',*[str(v) for v in approval['approved_roi']]]
            value=probe.run_child(command,timeout=900 if stage=='preflight' else 300 if stage=='download' else 180)
            report['stages'].append(value)
            if stage=='preflight' and value['status']=='success':
                if (value.get('selection_confirmed') is not True or not isinstance(value.get('approved_sha256'),str)
                        or len(value['approved_sha256'])!=64 or not isinstance(value.get('approved_roi'),list) or len(value['approved_roi'])!=4):
                    error('approval_missing','Вибір обличчя не підтверджено; наступні етапи заблоковані.')
                approval=value
                report['roi']=value.get('approved_roi')
                report['selection_confirmed']=value.get('selection_confirmed',False)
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
