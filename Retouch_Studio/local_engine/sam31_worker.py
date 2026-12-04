"""Retouch Studio 2.0.31 — SAM 3.1 child in existing test venv; photos only in RAM."""
import os
import sys
import time
_STARTED = time.perf_counter()
# Set offline before Torch/SAM imports; socket guard applies to this child only.
from sam31_model import offline_runtime, preflight, build_predictor
from perf_trace import emit, span
if __name__ == "__main__":
    offline_runtime()
import json
import numpy as np
from PIL import Image
from people_worker import decode, mask_reply, coverage_reply, report_progress
emit('sam31.worker_imports', (time.perf_counter()-_STARTED)*1000)


def unpack_outputs(outputs, size):
    if not isinstance(outputs,dict):
        raise ValueError('SAM 3.1 не повернув outputs.')
    def array(value):
        if hasattr(value,'detach'):
            value=value.detach().cpu().numpy()
        return np.asarray(value)
    ids=array(outputs['out_obj_ids']).reshape(-1)
    scores=array(outputs.get('out_probs',np.zeros(len(ids)))).reshape(-1)
    masks=array(outputs['out_binary_masks']).copy()
    if masks.ndim==4 and masks.shape[1]==1:masks=masks[:,0]
    if masks.shape!=(len(ids),size[1],size[0]) or len(scores)!=len(ids) or len(ids)>4:
        raise ValueError('Неочікувані розміри виходу SAM 3.1 (ліміт 4 людей).')
    if not np.isfinite(ids).all() or any(int(i)!=i or i<0 for i in ids) or len(set(int(i) for i in ids))!=len(ids):
        raise ValueError('Некоректні object ID SAM 3.1.')
    if not np.isfinite(scores).all() or any(p < 0 or p > 1 for p in scores) or (masks.dtype!=np.bool_ and not np.isin(masks,(0,1)).all()):
        raise ValueError('Некоректні маски/оцінки SAM 3.1.')
    return ids.astype(int).tolist(),masks.astype(bool),scores.astype(float).tolist()


def infer(predictor, image, box=None):
    # Pinned upstream explicitly supports a one-element PIL list as still image.
    # No source PNG, temporary photo folder, EXIF or filesystem decoding here.
    prompt={'text':'person','output_prob_thresh':.5}
    if box is not None:
        values=np.asarray(box,dtype=float)
        if (values.shape!=(4,) or not np.isfinite(values).all() or np.any(values<0)
                or np.any(values>1) or values[2]<=0 or values[3]<=0
                or values[0]+values[2]>1.000001 or values[1]+values[3]>1.000001):
            raise ValueError('Некоректна нормалізована рамка SAM.')
        prompt.update(bounding_boxes=[values.tolist()],bounding_box_labels=[1],clear_old_boxes=True)
    request=predictor.handle_request
    session=request({'type':'start_session','resource_path':[image], 'offload_video_to_cpu':True})['session_id']
    try:
        result=request({'type':'add_prompt','session_id':session,'frame_index':0,
                        **prompt})
        return unpack_outputs(result['outputs'],image.size)
    finally:
        request({'type':'close_session','session_id':session})


def export_people(rgb, general, ids, masks, scores, patches=None, contact_audit=None, diagnostics=None, candidates=None):
    # Full document coordinates. Nearest-neighbor restores binary masks, without
    # implying that small fingers were inferred at the full document resolution.
    import cv2
    height,width=rgb.shape[:2]
    if general.shape!=(height,width):raise ValueError('Загальна маска не відповідає фото.')
    people=[];clipped=[]
    with span('sam31.full_resolution_clip_exports',width=width,height=height):
        from mask_composition import recover_outer_fringe
        native_masks = [cv2.resize(mask.astype(np.uint8),(width,height),interpolation=cv2.INTER_NEAREST).astype(bool)
                        for mask in masks]
        from sam31_contact import apply_contact_patches
        if diagnostics:
            diagnostics.ownership('sam', '1 · SAM після внутрішньої обробки', masks, ids)
            diagnostics.ownership('baseline', '2 · SAM у межах загальної маски',
                                  (m & (general > 0) for m in native_masks), ids)
        before_contact = native_masks if diagnostics else None
        native_masks, contact_changed = apply_contact_patches(native_masks, general, patches or [])
        if diagnostics:
            changed = np.zeros(general.shape, bool)
            for old,new in zip(before_contact,native_masks):
                changed |= old != new
            diagnostics.highlight('changed', '4 · Фактичні зміни контакту', changed, (255,50,50), int(changed.sum()))
            diagnostics.ownership('contact', '3 · Після контактної корекції',
                                  (m & (general > 0) for m in native_masks), ids)
            del before_contact, changed
        composed, composition = recover_outer_fringe(general, native_masks)
        if diagnostics:
            fringe = np.zeros(general.shape, bool)
            for old,new in zip(native_masks,composed):
                fringe |= old != (new > 0)
            fringe &= general > 0
            diagnostics.highlight('fringe', '5 · Зміни зовнішнього краю', fringe, (255,230,0), int(fringe.sum()))
            diagnostics.ownership('final', '6 · Фінальні маски до ручних правок', composed, ids)
        del native_masks
        for obj_id,full,score in zip(ids,composed,scores):
            if not full.any():continue
            people.append({**mask_reply(full),'score':score,'sam31_id':obj_id,'confirmed':False})
            clipped.append(full)
        people.sort(key=lambda person:person['head']['x'])
        review=coverage_reply(general,clipped, include_overlay=True)
        review["restored_pixels"] = composition["restored_pixels"]
        if contact_audit is not None:
            review.update(contact_attempted=contact_audit['attempted'],contact_accepted=contact_audit['accepted'],
                          contact_changed_pixels=contact_changed)
        emit('sam31.contact_changed_pixels',0,count=contact_changed)
    additions = []
    additions_error = ""
    if candidates is not None:
        try:
            if candidates.shape != masks.shape:
                raise ValueError('Розміри кандидатів доповнення не збігаються.')
            from sam31_additions import build_additions
            additions = build_additions(general,ids,composed,candidates)
        except Exception:
            # Optional proposal generation must not hide the finished baseline.
            # Fatal process termination cannot be recovered here.
            additions_error = "export_failed"
            emit('sam31.addition_export_failed',0,count=1)
    if diagnostics:
        diagnostic_result = diagnostics.finish(people)
        order = {'sam':0,'baseline':1,'contact':2,'changed':3,'fringe':4,'final':5}
        diagnostic_result['views'].sort(key=lambda v:order.get(v['key'],6))
    return {**({'additions_error':additions_error} if additions_error else {}), **({'additions':additions} if candidates is not None else {}), **({'diagnostics':diagnostic_result} if diagnostics else {}), 'people':people,'review':review,'composition':composition,'contact':dict(contact_audit or {}, changed_pixels=contact_changed),'model':'SAM31','device':'CUDA',
            'processed_width':int(masks.shape[2]),'processed_height':int(masks.shape[1]),
            'source_width':width,'source_height':height,
            'note':'SAM 3.1: до 4 людей, копія до 2048 px; маски у координатах повного фото; короткі зовнішні пропуски далеко від інших людей відновлюються з alpha BiRefNet. Контакт перевіряється додатковими кадрами SAM; зміни приймаються лише після зіставлення двох людей за опорними ділянками. Нерозподілені пікселі й перетини лише підраховуються, не призначаються автоматично. Це не перевірка правильності рук; невидимі частини тіла не відновлюються.'}


def run(payload):
    if payload.get('op')!='sam31':raise ValueError('Цей worker приймає тільки операцію sam31.')
    with span('sam31.photo_and_mask_decode',bytes=len(payload['jpeg'])):
        rgb=decode(payload['jpeg'],'RGB');general=decode(payload['mask'],'L')
    if general.shape!=rgb.shape[:2] or not general.any():
        raise ValueError('Потрібна непорожня загальна маска того самого фото.')
    emit('sam31.phase_verify',0)
    # Paths are supplied by the server resolver, never by a public image payload.
    checkpoint=os.environ['RS_SAM31_CHECKPOINT']
    preflight(checkpoint)
    with span('sam31.prepare_image',width=int(rgb.shape[1]),height=int(rgb.shape[0])):
        image=Image.fromarray(rgb)
        image.thumbnail((2048,2048),Image.Resampling.LANCZOS)
    report_progress(15);emit('sam31.phase_loading',0)
    with span('sam31.model_load'):
        predictor=build_predictor(checkpoint)
    import torch
    torch.cuda.reset_peak_memory_stats()
    report_progress(35);emit('sam31.phase_inference',0)
    with span('sam31.inference'):
        with torch.inference_mode(),torch.autocast('cuda',dtype=torch.bfloat16):
            ids,masks,scores=infer(predictor,image)
        torch.cuda.synchronize()
    from sam31_contact import refine_contacts
    diagnostics = None
    if payload.get('diagnostics') is True:
        from sam31_diagnostics import SeparationDiagnostics
        diagnostics = SeparationDiagnostics(general.shape)
    report_progress(65);emit('sam31.phase_contact',0)
    with span('sam31.contact_total'):
        with torch.inference_mode(),torch.autocast('cuda',dtype=torch.bfloat16):
            patches,contact_audit=refine_contacts(rgb,general,masks,lambda crop:infer(predictor,crop), diagnostics=diagnostics)
        torch.cuda.synchronize()
    experiment = None
    candidate_result = []
    if payload.get('box_experiment') is True and diagnostics is not None:
        from sam31_boxes import experiment_boxes, REASON_UK
        report_progress(78);emit('sam31.phase_boxes',0)
        with span('sam31.box_experiment_total'):
            with torch.inference_mode(),torch.autocast('cuda',dtype=torch.bfloat16):
                experiment=experiment_boxes(image,general,ids,masks,
                    lambda source,box:infer(predictor,source,box=box),diagnostics,
                    on_candidates=candidate_result.append if payload.get("addition_proposals") is True else None)
        # Do not synchronize here after an optional failed experiment: retain
        # baseline results even if the optional CUDA operation failed.
    emit('sam31.peak_allocated_vram',0,bytes=int(torch.cuda.max_memory_allocated()))
    report_progress(80);emit('sam31.phase_export',0)
    result=export_people(rgb,general,ids,masks,scores,patches,contact_audit,diagnostics=diagnostics,
                         candidates=candidate_result[0] if candidate_result else None)
    if experiment is not None:
        result['box_experiment']=experiment
        diagnostic_result=result['diagnostics']
        diagnostic_result['box_experiment']=experiment
        if experiment['status']=='skipped_single':
            text='Експеримент рамок пропущено: потрібно щонайменше дві людини.'
        else:
            text=(f"Експеримент рамок: спроб {experiment['attempted']}, зіставлено {experiment['matched']}, "
                  f"відхилено {experiment['rejected']}, збоїв {experiment['failed']}. "
                  'Основні маски НЕ замінено. На карті рамок показано лише успішно зіставлених людей; '
                  'відсутній колір може означати відхилене зіставлення. Порівняйте з етапом 1. '
                  'Рамки не збільшують внутрішню роздільність SAM.')
            failures=[REASON_UK[r['reason']] for r in experiment.get('results',[]) if r['reason'] not in ('matched',)]
            if failures:text+=' Причини: '+', '.join(dict.fromkeys(failures))+'.'
        diagnostic_result['note']+=' '+text
        for view in diagnostic_result['views']:
            if view['key']=='boxes':view['legend']+=' '+text
    report_progress(100)
    return result


if __name__=='__main__':
    try:
        with span('sam31.stdin_read_json'):
            raw=sys.stdin.buffer.read(64*1024*1024+1)
            if len(raw)>64*1024*1024:raise ValueError('Завеликий запит SAM 3.1.')
            payload=json.loads(raw)
        with span('sam31.run_total'):result=run(payload)
        with span('sam31.result_json'):encoded=json.dumps(result)
        with span('sam31.result_pipe_write',bytes=len(encoded)):
            print('RS_WORKFLOW_RESULT:'+encoded,flush=True)
    except Exception as error:
        print(type(error).__name__+': '+str(error),file=sys.stderr,flush=True)
        sys.exit(1)
