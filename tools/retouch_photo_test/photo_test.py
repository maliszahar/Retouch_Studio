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

VERSION="1.4.1"
ROOT=Path(__file__).resolve().parent
ROI=(1360,1140,1980,1880)
PARSER_SIZE=55361505
PARSER_SHA="18c44e06b77e47da86fe2b48fac78e0ccbd0b5241c829f9487ebf7fd4a6389e6"
PARSER_URL="https://github.com/yakhyo/face-parsing/releases/download/weights/resnet18.pt"
LOCAL_URL="https://github.com/aoguai/skin-retouching-onnxruntime/raw/36bf4aa9b334957806b65f8eaf7a319aedd45dd3/joint_20210926.pth"
DEFAULT_MODELS=r"D:\model AI fotoshop\retouch_photo_test_1.0.0"


def error(code,message):raise probe.ProbeError(code,message)


def report_base():
    return {"tool":"Retouch Photo Test", "version":VERSION, "status":"error", "photos_used":False,
            "quality_validated":False,"photoshop_tested":False,"uploads":False,"packages_installed":False,
            "mode":"abpn_blend_only_no_whitening_no_inpainting", "selection":"user_selected_mother",
            "roi_method":"user_confirmed_ROI_NO_face_recognition",
            "roi":None,"beard_moles_freckles_tattoos_protected":False}


def mode_name(local_mode=False,skin_softening=False):
    if skin_softening:return 'non_neural_skin_softening_plus_neural_defects' if local_mode else 'non_neural_skin_softening'
    return 'abpn_local_and_blend_no_whitening' if local_mode else 'abpn_blend_only_no_whitening_no_inpainting'


def verify_parser(path):
    p=Path(path)
    if p.is_symlink() or not p.is_file():error("parser_missing","Немає перевірених ваг parsing.")
    if p.stat().st_size!=PARSER_SIZE:error("parser_size","Неправильний розмір parsing-ваг. Наявний файл не видалявся.")
    digest=hashlib.sha256()
    with p.open('rb') as stream:
        for part in iter(lambda:stream.read(1024*1024),b''):digest.update(part)
    if digest.hexdigest()!=PARSER_SHA:error("parser_hash","Parsing SHA-256 не збігається. Наявний файл не змінювався.")
    return p


def download_weights(root,name,size,url,verify):
    folder=Path(root)
    if not folder.is_absolute():error("model_root","Потрібна абсолютна окрема папка тестових моделей.")
    for parent in [folder,*folder.parents]:
        if parent.is_symlink() or getattr(parent,'is_junction',lambda:False)():error("model_link","Папка моделей не може бути посиланням.")
    folder.mkdir(parents=True,exist_ok=True)
    target=folder/name
    if target.exists():verify(target);return target
    partial=folder/(name+'.'+uuid.uuid4().hex+'.part')
    try:
        count=0
        with urllib.request.urlopen(url,timeout=30) as response, partial.open('xb') as out:
            while True:
                data=response.read(1024*1024)
                if not data:break
                count+=len(data)
                if count>size:error('weights_size','Сервер повернув завеликий файл.')
                out.write(data)
        verify(partial)
        try:os.link(partial,target)
        except FileExistsError:verify(target)
        except OSError:
            if sys.platform!='win32':raise
            try:os.rename(partial,target)
            except FileExistsError:verify(target)
        return target
    finally:
        if partial.exists():partial.unlink()


def download_parser(root):
    return download_weights(root,'resnet18.pt',PARSER_SIZE,PARSER_URL,verify_parser)


def verify_local(path):
    from retouch_candidate import verified_file
    from retouch_local import LOCAL
    try:return verified_file(path,LOCAL)
    except ValueError:error('local_checkpoint_invalid','joint_20210926.pth не збігається з очікуваним розміром/SHA. Наявний файл не змінено.')


def download_local(root,*,consent=False,existing=None):
    if consent is not True:error('local_consent','Немає окремої згоди на локальний синтез і умови його ваг.')
    if existing:return verify_local(existing)
    from retouch_local import LOCAL
    return download_weights(root,'joint_20210926.pth',LOCAL['size'],LOCAL_URL,verify_local)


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


def parsing(photo,checkpoint,out,report,approved_sha=None,roi=None,skin_softening=False,refine_eye_skin=False):
    verify_parser(checkpoint)
    from selection import approved_photo
    original,roi=approved_photo(photo,approved_sha,roi)
    image=original.crop(roi)
    report['roi']=list(roi)
    report['photos_used']=True
    import numpy as np
    import torch
    from vendor.face_bisenet import BiSeNet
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
    report.update(parser_inference_ms=round((time.perf_counter()-start)*1000,1),
                  parser_device='cpu_explicit',parser_sha256=PARSER_SHA,parser_strict_load=True)
    finish_parsing(image,probabilities,out,report,skin_softening=skin_softening,refine_eye_skin=refine_eye_skin)


def guard_failure_message(info, target):
    """Explain a failed gate without changing it or exposing local paths."""
    reason=info.get('reason','unknown_guard_failure')
    if reason=='insufficient_confident_face_skin':
        detail=(f"Впевнених пікселів шкіри обличчя: {info['confident_face_skin_pixels']} / "
                f"{info['skin_min_seed_pixels']}, потрібна ймовірність >= {info['skin_seed_confidence']:.2f}. "
                "Використайте попередню успішну рамку цього фото, якщо вона знайдена. Не звужуйте її щоразу навмання. ")
    elif reason=='missing_frontal_features':
        detail=f"Не підтверджені компоненти рис, класи: {info.get('missing_classes',[])}. "
    elif reason=='implausible_feature_layout':
        detail=f"Не пройшла перевірка розташування рис: {info.get('layout_error','unknown')}. "
    else:
        detail=f"Причина: {reason}. "
    return (f"Маска {target} відхилена. "+detail+
            "Пороги не знижувалися, ретуш не запускалася. Діагностика збережена в RESULT.txt, "
            "PROTECTION.png, PARSING_LABELS.png і SKIN_CONFIDENCE.png.")


def finish_parsing(image, probabilities, out, report, *, skin_softening=False, refine_eye_skin=False):
    """Record EVERY guard before failing; no usable masks until ALL gates pass.

    This numpy/Pillow path is also testable without a neural runtime. Rejecting
    uncertain skin is intentional; losing its evidence on early error is not.
    """
    import numpy as np
    from PIL import Image
    from retouch_candidate import face_allowance
    out=Path(out)
    alpha,info=face_allowance(probabilities,(image.height,image.width),
                              include_skin_zones=skin_softening,refine_eye_skin=refine_eye_skin)
    report.update(parser_guard=info,allowed_pixels=int(np.count_nonzero(alpha)),
                  parser_input_transform='approved_ROI_resized_nonuniformly_to_512x512',
                  roi_native_shape=[image.height,image.width],
                  roi_aspect_ratio=round(image.width/image.height,6))
    report['skin_confidence_diagnostic']=write_skin_confidence(probabilities[1],out)
    report['skin_confidence_diagnostic'].update(
        all_map_pixels_at_seed_confidence=int(np.count_nonzero(probabilities[1]>=.95)),
        maximum_skin_probability=float(probabilities[1].max()))
    gates=[('CPU' if skin_softening else 'face',info)]
    face_alpha=None
    if skin_softening:
        face_alpha,face_info=face_allowance(probabilities,(image.height,image.width))
        report['local_model_guard']=face_info
        gates.append(('face/model',face_info))
        model_cap=alpha
        if refine_eye_skin:
            model_cap,base_info=face_allowance(probabilities,(image.height,image.width),include_skin_zones=True)
            report['model_intersection_guard']=base_info
            gates.append(('legacy CPU/model intersection',base_info))
        face_alpha=np.minimum(face_alpha,np.minimum(model_cap,alpha))
        report['local_model_allowed_pixels']=int(np.count_nonzero(face_alpha))
    # Diagnostics remain readable even when a guard says skip. An empty green
    # overlay on a rejected CPU guard is NOT an authorized fallback mask.
    write_png(image,out/'BEFORE.png')
    overlay=np.asarray(image).copy().astype(np.float32)
    green=np.array([0,220,120],np.float32)
    opacity=alpha[:,:,None]*.45
    overlay=np.rint(overlay*(1-opacity)+green*opacity).astype(np.uint8)
    write_png(Image.fromarray(overlay),out/'PROTECTION.png')
    labels=Image.fromarray(probabilities.argmax(axis=0).astype(np.uint8)*13).resize(image.size,Image.Resampling.NEAREST)
    with (out/'PARSING_LABELS.png').open('xb') as stream:labels.save(stream,format='PNG')
    for target,guard in gates:
        if guard['status']!='candidate_only':
            report['failed_guard']=target
            report['guard_failure_reason']=guard.get('reason','unknown_guard_failure')
            error('face_guard_skipped',guard_failure_message(guard,target))
    if face_alpha is not None and not face_alpha.any():
        report.update(failed_guard='face/model intersection',guard_failure_reason='empty_model_intersection')
        error('face_guard_skipped',guard_failure_message({'reason':'empty_model_intersection'},'face/model intersection'))
    # Do not write a model mask before discovering a failed CPU/legacy gate.
    if face_alpha is not None:
        with (out/'model_allowance.npy').open('xb') as stream:np.save(stream,face_alpha,allow_pickle=False)
    with (out/'allowance.npy').open('xb') as stream:np.save(stream,alpha,allow_pickle=False)
    report['status']='success'


def render_outputs(image,corrected,alpha,out,write=True,roi=None,prefix="MOTHER",write_full=True):
    """Only the user-approved mother's ROI may change. No JPEG recompression outside it."""
    import numpy as np
    from PIL import Image
    from retouch_core import composite,composite_unit
    source=np.asarray(image)
    x0,y0,x1,y1=roi if roi is not None else ROI
    crop=source[y0:y1,x0:x1]
    unit_target=corrected.dtype.kind=='f'
    if corrected.shape!=crop.shape or (not unit_target and corrected.dtype!=source.dtype) or alpha.shape!=crop.shape[:2]:
        error('geometry','Native ROI результат має неправильну геометрію/глибину.')
    if not np.isfinite(alpha).all() or (alpha<0).any() or (alpha>1).any():error('alpha','Некоректна effect alpha.')
    if not alpha.any():error('empty_alpha','Порожня захищена шкіра: ретуш пропущено.')
    mix=composite_unit if unit_target else composite
    checks={'zero_strength_bitwise':np.array_equal(mix(crop,corrected,alpha,0),crop)}
    outputs={}
    for label,amount in [('35',.35),('70',.70)]:
        result=mix(crop,corrected,alpha,amount)
        checks['outside_effect_bitwise_'+label]=np.array_equal(result[alpha==0],crop[alpha==0])
        outputs[label]=result
        if write:write_png(Image.fromarray(result),out/(prefix+'_'+label+'.png'))
    full=source.copy();full[y0:y1,x0:x1]=outputs['70']
    checks['outside_mother_roi_bitwise']=all(np.array_equal(a,b) for a,b in [
        (full[:y0],source[:y0]),(full[y1:],source[y1:]),
        (full[y0:y1,:x0],source[y0:y1,:x0]),(full[y0:y1,x1:],source[y0:y1,x1:])])
    checks['below_roi_bitwise']=np.array_equal(full[y1:],source[y1:])
    if not all(checks.values()):error('isolation','Порушено побітову ізоляцію: результат не прийнято.')
    if write and write_full:write_png(Image.fromarray(full),out/'FULL_70.png')
    return checks,{label:int(np.count_nonzero(np.any(result!=crop,axis=2))) for label,result in outputs.items()}


def retouch(photo,checkpoint,out,report,approved_sha=None,roi=None,local_mode=False,combined=False,skin_softening=False):
    import numpy as np
    from retouch_candidate import infer_blend_map,SRGB
    from retouch_core import blend_unit
    from selection import approved_photo
    image,roi=approved_photo(photo,approved_sha,roi)
    report.update(photos_used=True,roi=list(roi))
    crop=np.asarray(image.crop(roi))
    with (out/('model_allowance.npy' if skin_softening else 'allowance.npy')).open('rb') as stream:alpha=np.load(stream,allow_pickle=False,max_header_size=2048)
    if alpha.shape!=crop.shape[:2] or alpha.dtype!=np.float32:error('alpha','Невірна захисна маска.')
    start=time.perf_counter()
    model_source=crop
    source_unit=crop.astype(np.float32)/255
    input_unit=source_unit
    if combined:
        with (out/'local_corrected.npy').open('rb') as stream:model_source=np.load(stream,allow_pickle=False,max_header_size=2048)
        if model_source.shape!=crop.shape or model_source.dtype!=np.float32 or not np.isfinite(model_source).all() or (model_source<0).any() or (model_source>1).any():
            error('local_geometry','Невірний normalized local corrected ROI.')
        if not np.array_equal(model_source[alpha==0],source_unit[alpha==0]):error('local_isolation','Local ROI змінив захищені пікселі.')
        input_unit=model_source
        # Generator adapter accepts native uint8/16. Use FULL-RANGE uint16 for
        # its input only; apply its field to the unquantized local RGB below.
        model_source=np.rint(input_unit*65535).astype(np.uint16)
    field=infer_blend_map(model_source,checkpoint,color_profile=SRGB,explicit_research=True)
    corrected=blend_unit(input_unit,field)
    import torch
    report.update(torch=str(torch.__version__),gpu=torch.cuda.get_device_name(),
                  peak_allocated_mib=round(torch.cuda.max_memory_allocated()/1048576,1),
                  peak_reserved_mib=round(torch.cuda.max_memory_reserved()/1048576,1),
                  blend_min=float(field.min()),blend_max=float(field.max()),blend_mean=float(field.mean()),blend_std=float(field.std()))
    checks,changed=render_outputs(image,corrected,alpha,out,roi=roi,
                                 prefix='BLEND' if skin_softening or (local_mode and not combined) else 'MOTHER',
                                 write_full=not skin_softening and (not local_mode or combined))
    report.update(status='success',checks=checks,changed_pixels=changed,final_quantization_only=True,
                  retouch_including_load_and_save_ms=round((time.perf_counter()-start)*1000,1),
                  generator_sha256=probe.EXPECTED_SHA,strengths=[.35,.70],output_dtype='uint8',
                  output_profile=SRGB,unload_policy='child_exit_before_next_stage')


def local_stage(args,report):
    import numpy as np
    from PIL import Image
    from retouch_candidate import SRGB
    from retouch_local import detect_defects,defect_holes,inpaint_defects,LOCAL
    from selection import approved_photo
    if not args.allow_local_synthesis:error('local_consent','Локальний синтез не дозволений.')
    image,roi=approved_photo(args.photo,args.approved_sha,args.approved_roi)
    out=Path(args.out);crop=np.asarray(image.crop(roi))
    with (out/('model_allowance.npy' if getattr(args,'skin_softening',False) else 'allowance.npy')).open('rb') as stream:alpha=np.load(stream,allow_pickle=False,max_header_size=2048)
    if alpha.shape!=crop.shape[:2] or alpha.dtype!=np.float32:error('alpha','Невірна захисна маска.')
    checkpoint=args.local_checkpoint or str(Path(args.models)/'joint_20210926.pth')
    report.update(photos_used=True,roi=list(roi),local_synthesis_consent=True,identity_marks_preserved=False,
                  local_checkpoint_sha256=LOCAL['sha256'])
    start=time.perf_counter()
    if args.stage=='detect':
        probability,info=detect_defects(crop,checkpoint,color_profile=SRGB,consent=True)
        with (out/'DEFECT_CONFIDENCE.png').open('xb') as stream:
            Image.fromarray(np.rint(probability*65535).astype(np.uint16)).save(stream,format='PNG')
        holes,stats=defect_holes(probability,alpha)
        with (out/'defect_holes.npy').open('xb') as stream:np.save(stream,holes,allow_pickle=False)
        overlay=crop.astype(np.float32);opacity=holes[:,:,None]*.65
        overlay=np.rint(overlay*(1-opacity)+np.array([255,50,30],np.float32)*opacity).astype(np.uint8)
        write_png(Image.fromarray(overlay),out/'DEFECTS.png')
        report.update(info,**stats)
    else:
        with (out/'defect_holes.npy').open('rb') as stream:holes=np.load(stream,allow_pickle=False,max_header_size=2048)
        if holes.shape!=alpha.shape or not np.isfinite(holes).all() or (holes[alpha==0]!=0).any():
            error('defect_isolation','Defect holes порушили захищену маску.')
        # Re-run policy bounds before loading inpainting weights; no model at 0 holes.
        if np.count_nonzero(holes)>.2*np.count_nonzero(alpha):error('defect_too_broad','Завелика маска дефектів.')
        corrected,info=inpaint_defects(crop,holes,checkpoint,color_profile=SRGB,consent=True,return_unit=True)
        original_unit=crop.astype(np.float32)/255
        if corrected.dtype!=np.float32 or corrected.shape!=crop.shape:error('local_geometry','Local модель має повернути normalized float32 RGB.')
        if not np.array_equal(corrected[holes==0],original_unit[holes==0]):error('local_isolation','Змінено пікселі поза локальними дефектами.')
        with (out/'local_corrected.npy').open('xb') as stream:np.save(stream,corrected,allow_pickle=False)
        checks,changed=render_outputs(image,corrected,alpha,out,roi=roi,prefix='LOCAL',write_full=False)
        delta=np.abs(corrected.astype(np.float64)*255-crop)
        report.update(info,checks=checks,changed_pixels=changed,
                      raw_max_channel_delta_8bit_units=float(delta.max()),
                      raw_pixels_over_half_lsb=int(np.count_nonzero(delta.max(2)>.5)),
                      output_effect='visible_pixels_changed' if changed['70'] else 'no_visible_local_change_at_70',
                      final_quantization_only=True)
    import torch
    report.update(status='success',stage_including_load_and_save_ms=round((time.perf_counter()-start)*1000,1),
                  gpu=torch.cuda.get_device_name(),peak_allocated_mib=round(torch.cuda.max_memory_allocated()/1048576,1),
                  unload_policy='child_exit_before_next_stage')


def softening_stage(args,report):
    import numpy as np
    from selection import approved_photo
    from retouch_texture import soften_skin
    image,roi=approved_photo(args.photo,args.approved_sha,args.approved_roi)
    out=Path(args.out);crop=np.asarray(image.crop(roi))
    with (out/'allowance.npy').open('rb') as stream:alpha=np.load(stream,allow_pickle=False,max_header_size=2048)
    if alpha.shape!=crop.shape[:2] or alpha.dtype!=np.float32:error('alpha','Некоректна skin allowance.')
    local=None
    if args.allow_local_synthesis:
        with (out/'local_corrected.npy').open('rb') as stream:local=np.load(stream,allow_pickle=False,max_header_size=2048)
    start=time.perf_counter()
    # The reference isolates broad skin softening; combined adds only the
    # separately consented defect corrections, not a hidden neural tone gain.
    filter_start=time.perf_counter()
    pure,info=soften_skin(crop,alpha,texture=args.texture,fine_lines=args.fine_lines)
    pure_filter_ms=(time.perf_counter()-filter_start)*1000
    pure_checks,pure_changed=render_outputs(image,pure,alpha,out,roi=roi,prefix='SOFTEN',write_full=False)
    corrected=pure
    local_filter_ms=0.
    if local is not None:
        filter_start=time.perf_counter()
        corrected,info=soften_skin(crop,alpha,texture=args.texture,fine_lines=args.fine_lines,corrected_unit=local)
        local_filter_ms=(time.perf_counter()-filter_start)*1000
    checks,changed=render_outputs(image,corrected,alpha,out,roi=roi)
    report.update(info,status='success',photos_used=True,roi=list(roi),checks=checks,changed_pixels=changed,
                  softening_only_checks=pure_checks,softening_only_changed_pixels=pure_changed,
                  local_target_used=local is not None,
                  local_synthesis_applied=local is not None and not np.array_equal(local,crop.astype(np.float32)/255),
                  stage_including_save_ms=round((time.perf_counter()-start)*1000,1),
                  pure_filter_ms=round(pure_filter_ms,1),local_filter_ms=round(local_filter_ms,1),
                  final_quantization_only=True,models_loaded=False,
                  coverage_scope='connected_face_nose_ears_neck_in_confirmed_ROI_not_full_body')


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
    paths += [str(getattr(args,key,'')) for key in ('photo','checkpoint','local_checkpoint','runtime','models','out')]
    for path in sorted((p for p in paths if len(p)>2),key=len,reverse=True):
        text=text.replace(path,'<local-path>')
        text=text.replace(path.replace('\\','/'),'<local-path>')
    # Library tracebacks sometimes mention other absolute Windows build paths.
    text=re.sub(r"[A-Za-z]:[\\/][^\r\n\"']+",'<local-path>',text)
    return text[:3000]


def child(args):
    report=report_base();report['stage']=args.stage
    local_mode=bool(getattr(args,'allow_local_synthesis',False))
    report.update(mode=mode_name(local_mode,getattr(args,'skin_softening',False)),local_synthesis_consent=local_mode)
    try:
        if getattr(args,'refine_eye_skin',False) and not args.skin_softening:
            error('eye_skin_mode','Eye-skin refinement requires explicit skin-softening mode.')
        start_parent_guard(args.parent_pid)
        probe.verify_runtime(args.runtime)
        if probe.engine_is_running():error('engine_running','Зупиніть локальний рушій і закрийте Photoshop/Skin Compare перед тестом.')
        if args.stage=='preflight':
            probe.offline()
            info=probe.checkpoint_info(args.checkpoint)
            report.update(info,photos_used=True)
            if not info['checkpoint_matches_candidate']:error('checkpoint_differs','Невірний generator checkpoint. Ваги не змінювалися.')
            from selection import approve_photo
            report.update(approve_photo(args.photo,history_root=ROOT))
            report['roi']=report['approved_roi']
            report['status']='success'
        elif args.stage=='download':
            path=download_parser(args.models)
            report.update(status='success',parser_sha256=PARSER_SHA,parser_bytes=path.stat().st_size)
        elif args.stage=='download-local':
            path=download_local(args.models,consent=local_mode,existing=args.local_checkpoint)
            report.update(status='success',local_checkpoint_verified=True,local_checkpoint_bytes=path.stat().st_size)
        else:
            probe.offline()
            if args.stage in ('detect','inpaint'):local_stage(args,report)
            elif args.stage=='parse':parsing(args.photo,Path(args.models)/'resnet18.pt',Path(args.out),report,args.approved_sha,args.approved_roi,args.skin_softening,getattr(args,'refine_eye_skin',False))
            elif args.stage=='soften':
                if not args.skin_softening:error('softening_mode','Режим пом\'якшення не вибраний.')
                softening_stage(args,report)
            elif args.stage in ('retouch','combined'):
                if args.stage=='combined' and not local_mode:error('local_consent','Локальний синтез не дозволений.')
                retouch(args.photo,args.checkpoint,Path(args.out),report,args.approved_sha,args.approved_roi,local_mode,args.stage=='combined',args.skin_softening)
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
    parser.add_argument('--allow-local-synthesis',action='store_true')
    parser.add_argument('--local-checkpoint')
    parser.add_argument('--skin-softening',action='store_true')
    parser.add_argument('--refine-eye-skin',action='store_true',help='Under-eye semantic skin recovery (BAT checkbox on; CLI requires this flag)')
    parser.add_argument('--texture',type=float,default=.9)
    parser.add_argument('--fine-lines',type=float,default=.75)
    parser.add_argument('--stage',choices=['preflight','download','download-local','parse','retouch','detect','inpaint','combined','soften'])
    parser.add_argument('--parent-pid',type=int)
    parser.add_argument('--approved-sha')
    parser.add_argument('--approved-roi',nargs=4,type=int)
    args=parser.parse_args()
    if args.stage:
        print(json.dumps(child(args),ensure_ascii=True));return 0
    out=Path(args.out)
    if not out.is_dir() or any(out.iterdir()):raise SystemExit('Need a NEW empty output directory')
    report=report_base();report['stages']=[]
    report.update(eye_skin_refinement_requested=args.refine_eye_skin,local_synthesis_consent=args.allow_local_synthesis,mode=mode_name(args.allow_local_synthesis,args.skin_softening))
    began=time.perf_counter()
    try:
        probe.verify_runtime(args.runtime)
        if args.refine_eye_skin and not args.skin_softening:
            error('eye_skin_mode','Eye-skin refinement requires explicit skin-softening mode.')
        approval=None
        stages=['preflight','download']+(['download-local'] if args.allow_local_synthesis else [])+['parse','retouch']
        if not 0<=args.texture<=1 or not 0<=args.fine_lines<=1:error('softening_strength','Texture/fine-lines мають бути 0..1.')
        if args.allow_local_synthesis:stages+=['detect','inpaint']+([] if args.skin_softening else ['combined'])
        if args.skin_softening:stages+=['soften']
        for stage in stages:
            print({'preflight':'Підтвердьте обличчя мами у вікні перегляду...', 'download':'Допоміжна модель: перевірка / завантаження...',
                   'parse':'Захист обличчя мами (CPU, окремий процес)...',
                   'retouch':'AI blend-map обличчя мами (CUDA, окремий процес)...',
                   'download-local':'Local checkpoint: перевірка / завантаження 228 МБ...',
                   'detect':'Детектор локальних дефектів (окремий CUDA-процес)...',
                   'inpaint':'Локальне прибирання дефектів (окремий CUDA-процес)...',
                   'combined':'Поєднання local + blend (окремий CUDA-процес)...',
                   'soften':'Пом\'якшення текстури та дрібних ліній (CPU, НЕ нейромережа)...'}[stage],flush=True)
            command=[sys.executable,'-s',str(Path(__file__).resolve()),'--stage',stage,
                     '--photo',args.photo,'--checkpoint',args.checkpoint,'--runtime',args.runtime,
                     '--models',args.models,'--out',args.out,'--parent-pid',str(os.getpid())]
            if args.allow_local_synthesis:command+=['--allow-local-synthesis']
            if args.local_checkpoint:command+=['--local-checkpoint',args.local_checkpoint]
            if args.skin_softening:command+=['--skin-softening','--texture',str(args.texture),'--fine-lines',str(args.fine_lines)]
            if args.refine_eye_skin:command+=['--refine-eye-skin']
            if stage in ('parse','retouch','detect','inpaint','combined','soften'):
                if not approval or not approval.get('selection_confirmed'):error('approval_missing','Вибір обличчя не підтверджений.')
                command+=['--approved-sha',approval['approved_sha256'],'--approved-roi',*[str(v) for v in approval['approved_roi']]]
            value=probe.run_child(command,timeout=900 if stage in ('preflight','download-local') else 300 if stage in ('download','inpaint','soften') else 180)
            report['stages'].append(value)
            if stage=='preflight' and value['status']=='success':
                if (value.get('selection_confirmed') is not True or not isinstance(value.get('approved_sha256'),str)
                        or len(value['approved_sha256'])!=64 or not isinstance(value.get('approved_roi'),list) or len(value['approved_roi'])!=4):
                    error('approval_missing','Вибір обличчя не підтверджено; наступні етапи заблоковані.')
                if args.allow_local_synthesis or args.skin_softening:
                    x0,y0,x1,y1=value['approved_roi']
                    if (x1-x0)*(y1-y0)>4_000_000:error('local_roi_too_large','Для локального досліду виберіть голову мами до 4 Мп, не весь кадр.')
                approval=value
                report['roi']=value.get('approved_roi')
                report['selection_confirmed']=value.get('selection_confirmed',False)
            if value.get('photos_used'):report['photos_used']=True
            if value['status']!='success':
                report.update(error_code=value.get('error_code'),message_uk=value.get('message_uk'));break
        else:
            report['status']='success'
            local_result=next((v for v in report['stages'] if v.get('stage')=='inpaint'),None)
            if local_result and local_result.get('changed_pixels',{}).get('70')==0:
                report['effect_notice_uk']=('Точковий local stage не дав видимих змін на 70%; загальне пом\'якшення виконано окремим ненейромережевим етапом. Якість ще не схвалена.' if args.skin_softening else 'Локальна модель виконалася, але на 70% видимих змінених пікселів немає. Це не підтвердження якості ретуші.')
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
