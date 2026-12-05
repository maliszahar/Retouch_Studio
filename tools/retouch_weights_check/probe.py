"""Local checkpoint smoke test; photos and weights are NEVER uploaded.

Parent imports stdlib only. A short-lived child uses the user's existing Skin
Compare venv READ-ONLY: no pip, no environment upgrades, no model downloads.
This is a numerical synthetic test, NOT face-retouch quality/Photoshop QA.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

VERSION = "1.0.0"
EXPECTED_SIZE = 53646276
EXPECTED_SHA = "760d0c0b95c4e0a692165677fe2b82dbdf8fbbd4a3780ca966599c627b082993"
ROOT = Path(__file__).resolve().parent


class ProbeError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def base_report():
    return {"tool":"Retouch Weights Check", "version":VERSION, "status":"error", "python":sys.version.split()[0],
            "photos_used":False, "quality_validated":False, "photoshop_tested":False,
            "packages_installed":False, "weights_uploaded":False,
            "model":"ModelScope skin retouching / ABPN blend-only candidate",
            "checkpoint_source":"https://modelscope.cn/models/iic/cv_unet_skin_retouching_torch/files",
            "expected_sha256":EXPECTED_SHA,
            "note_uk":"Це технічна перевірка ваг/CUDA на синтетичному RGB, не оцінка якості ретуші."}


def checkpoint_info(path, expected_size=EXPECTED_SIZE, expected_sha=EXPECTED_SHA):
    file = Path(path)
    if not file.is_file() or file.is_symlink():
        raise ProbeError("checkpoint_missing", "Виберіть завантажений pytorch_model.pt, не ZIP і не ярлик.")
    size = file.stat().st_size
    digest = hashlib.sha256()
    with file.open("rb") as stream:
        for part in iter(lambda:stream.read(1024*1024),b""):
            digest.update(part)
    sha = digest.hexdigest()
    return {"checkpoint_bytes":size,"checkpoint_sha256":sha,
            "checkpoint_matches_candidate":size==expected_size and sha==expected_sha}


def verify_runtime(runtime):
    root = Path(runtime)
    venv = root/"venv"
    owner = root/".skin_compare_owner"
    if any(p.is_symlink() or getattr(p,"is_junction",lambda:False)() for p in (root,venv)):
        raise ProbeError("runtime_link", "Потрібна справжня папка вже встановленого Skin Compare, не посилання.")
    if (not owner.is_file() or owner.read_text(encoding="ascii").strip()!="retouch-skin-compare-1.0.0"
            or not (venv/"pyvenv.cfg").is_file()
            or "include-system-site-packages = false" not in (venv/"pyvenv.cfg").read_text(encoding="utf-8").lower()):
        raise ProbeError("wrong_runtime", "Потрібне вже робоче середовище Retouch Skin Compare 1.0.0. SAM не підходить; перевстановлювати нічого не треба.")
    if Path(sys.prefix).resolve()!=venv.resolve() or sys.version_info[:2]!=(3,12):
        raise ProbeError("wrong_python", "Тест має запускатися Python 3.12 саме з наявного Skin Compare.")


def engine_is_running():
    # Refuse any listener on the known engine port. Never kill somebody else's
    # process or silently overlap with cached SAM/Sapiens. Custom port supported.
    port = int(os.environ.get("RS_PORT","8765"))
    if not 1<=port<=65535:
        raise ProbeError("invalid_port", "Невірний RS_PORT.")
    try:
        with socket.create_connection(("127.0.0.1",port),timeout=.5):
            return True
    except (ConnectionRefusedError,TimeoutError,OSError):
        return False


def offline():
    for name in ("HF_TOKEN","HUGGING_FACE_HUB_TOKEN","HUGGINGFACE_TOKEN"):
        os.environ.pop(name,None)
    os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1",
        HF_HUB_DISABLE_IMPLICIT_TOKEN="1",DO_NOT_TRACK="1",TORCH_FORCE_WEIGHTS_ONLY_LOAD="1",
        TOKENIZERS_PARALLELISM="false",PYTHONDONTWRITEBYTECODE="1")
    def denied(*args,**kwargs):
        raise PermissionError("Network disabled in weights-check worker")
    socket.create_connection=denied
    socket.socket.connect=denied
    socket.socket.connect_ex=denied


def inference(checkpoint, report):
    # Called only AFTER hash validation and offline mode in the model child.
    import numpy as np
    import torch
    from retouch_vendor.unet import UNet
    from retouch_core import blend_rgb, composite, effect_alpha
    report.update(numpy=np.__version__,torch=str(torch.__version__),cuda_runtime=str(torch.version.cuda))
    if torch.__version__!="2.10.0+cu128":
        raise ProbeError("torch_version", "Очікується вже перевірений Torch 2.10.0+cu128 зі Skin Compare. Нічого не оновлюйте — надішліть RESULT.txt.")
    if not torch.cuda.is_available():
        raise ProbeError("cuda_unavailable", "CUDA недоступна; прихованого переходу на CPU немає.")
    report.update(gpu=torch.cuda.get_device_name(),gpu_total_mib=round(torch.cuda.get_device_properties(0).total_memory/1048576,1))
    torch.set_num_threads(2)
    torch.cuda.reset_peak_memory_stats()
    report["stage"]="safe_checkpoint_load"
    state=torch.load(str(checkpoint),map_location="cpu",weights_only=True)
    if not isinstance(state,dict) or "generator" not in state:
        raise ProbeError("generator_missing", "Checkpoint не містить generator; іншу модель автоматично не підставлено.")
    model=UNet(3,3,init_weights=False)
    model.load_state_dict(state["generator"],strict=True)
    report.update(generator_tensors=len(state["generator"]),strict_checkpoint_load=True)
    del state
    model=model.to("cuda").eval()
    # Synthetic RGB gradient with native16 values; NO photograph is requested.
    yy,xx=np.mgrid[0:512,0:512]
    source=np.stack([(xx*113+10001)%65536,(yy*127+30003)%65536,((xx+yy)*97+60007)%65536],axis=2).astype(np.uint16)
    tensor=torch.from_numpy(source.astype(np.float32)/65535).permute(2,0,1).unsqueeze(0).to("cuda")*2-1
    report["stage"]="cuda_forward"
    torch.cuda.synchronize()
    start=time.perf_counter()
    with torch.inference_mode():
        field=model(tensor)
    torch.cuda.synchronize()
    report["inference_ms"]=round((time.perf_counter()-start)*1000,1)
    if tuple(field.shape)!=(1,3,512,512) or not torch.isfinite(field).all().item():
        raise ProbeError("invalid_model_output", "UNet повернув неочікувані shape/NaN/Inf.")
    if field.min().item()<0 or field.max().item()>1:
        raise ProbeError("invalid_model_range", "Blend-map UNet виходить за 0..1.")
    native=field[0].permute(1,2,0).cpu().numpy().copy()
    report.update(output_shape=list(field.shape),blend_min=float(native.min()),blend_max=float(native.max()),
        blend_mean=float(native.mean()),blend_std=float(native.std()),dtype="float32",
        peak_allocated_mib=round(torch.cuda.max_memory_allocated()/1048576,1),
        peak_reserved_mib=round(torch.cuda.max_memory_reserved()/1048576,1))
    report["stage"]="native16_synthetic_compositing"
    person=np.zeros((512,512),np.uint8);person[30:480,20:280]=255
    skin=person.copy();safe=np.full((512,512),255,np.uint8);safe[130:155,80:180]=0
    other=np.zeros_like(person);other[:,270:]=255
    alpha=effect_alpha(person,skin,safe,(0,0,512,512),[other])
    corrected=blend_rgb(source,native)
    zero=composite(source,corrected,alpha,0)
    half=composite(source,corrected,alpha,.5)
    checks={"zero_strength_bitwise":zero.tobytes()==source.tobytes(),
            "outside_effect_bitwise":np.array_equal(half[alpha==0],source[alpha==0]),
            "neighbour_bitwise":np.array_equal(half[other>0],source[other>0]),
            "protected_synthetic_area_bitwise":np.array_equal(half[safe==0],source[safe==0]),
            "native16_preserved":half.dtype==np.uint16}
    report["synthetic_checks"]=checks
    report["changed_synthetic_pixels"]=int(np.count_nonzero(np.any(half!=source,axis=2)))
    if not all(checks.values()):
        raise ProbeError("composition_contract_failed", "Порушено synthetic native16 composition contract.")
    report.update(status="success",stage="done",unload_policy="child_exit_before_reporting_success")


def worker(checkpoint,runtime):
    report=base_report()
    try:
        report["stage"]="runtime_validation"
        verify_runtime(runtime)
        if engine_is_running():
            raise ProbeError("engine_running", "Зупиніть рушій штатним STOP_LOCAL_ENGINE.bat і закрийте Photoshop/Skin Compare перед тестом. Чужі процеси тест не завершує.")
        report["stage"]="checkpoint_hash"
        report.update(checkpoint_info(checkpoint))
        if not report["checkpoint_matches_candidate"]:
            raise ProbeError("checkpoint_differs", "Цей файл відрізняється від дослідженого кандидата. Це не доказ пошкодження. Не завантажуємо неперевірений checkpoint — надішліть RESULT.txt.")
        offline()
        inference(checkpoint,report)
    except Exception as error:
        report["status"]="error"
        report["error_type"]=type(error).__name__
        if isinstance(error,ProbeError):
            report["error_code"]=error.code
            report["message_uk"]=str(error)
        else:
            # No tracebacks/paths/credentials in the shareable report.
            report["error_code"]="unexpected_at_"+report.get("stage","start")
            report["message_uk"]="Помилка на вказаному етапі. Надішліть цей RESULT.txt; пакети й моделі не змінюйте."
    return report


def run_child(command, timeout=180):
    """Parent never imports Torch; wait/kill/wait before releasing the worker."""
    process=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                             creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    timed_out=False
    try:
        stdout,stderr=process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out=True
        process.kill()
        try:
            stdout,stderr=process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            # No retries/new model starts after an unconfirmed child death.
            raise ProbeError("child_exit_unconfirmed", "Завершення тестового процесу не підтверджено. Не запускайте інші моделі; закрийте вікно тесту та перевірте процес вручну.") from None
    except BaseException:
        if process.poll() is None:
            process.kill()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:pass
        raise
    if process.poll() is None:
        raise ProbeError("child_exit_unconfirmed", "Завершення модельного процесу не підтверджено.")
    if timed_out:
        raise ProbeError("timeout", "Тест перевищив 180 секунд. Його процес завершено, нові моделі не запускались.")
    if process.returncode!=0:
        raise ProbeError("child_crash", "Процес тесту аварійно завершився. Середовища й ваги не змінювалися.")
    if len(stdout)>1024*1024:
        raise ProbeError("oversize_reply", "Завеликий діагностичний результат; він не прийнятий.")
    try:
        result=json.loads(stdout.decode("utf-8"))
    except (ValueError,UnicodeError):
        raise ProbeError("invalid_reply", "Не отримано коректного результату модельного процесу.") from None
    if not isinstance(result,dict) or result.get("status") not in ("success","error"):
        raise ProbeError("invalid_reply", "Невідомий формат результату.")
    result["child_exit_confirmed"]=True
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--checkpoint",required=True)
    parser.add_argument("--runtime",required=True)
    parser.add_argument("--report")
    parser.add_argument("--worker",action="store_true")
    args=parser.parse_args()
    if args.worker:
        print(json.dumps(worker(args.checkpoint,args.runtime),ensure_ascii=True))
        return 0
    if not args.report:
        parser.error("--report is required in the parent")
    path=Path(args.report)
    if path.exists():
        raise SystemExit("Refusing to overwrite an existing report")
    report=base_report()
    began=time.perf_counter()
    try:
        # Reject an unexpected interpreter before spawning a model process.
        verify_runtime(args.runtime)
        report=run_child([sys.executable,"-s",str(Path(__file__).resolve()),"--worker",
                          "--checkpoint",args.checkpoint,"--runtime",args.runtime])
    except Exception as error:
        report.update(status="error",error_type=type(error).__name__,
                      error_code=error.code if isinstance(error,ProbeError) else "launcher_error",
                      message_uk=str(error) if isinstance(error,ProbeError) else "Не вдалося запустити перевірку; надішліть RESULT.txt.")
    report["wall_ms"]=round((time.perf_counter()-began)*1000,1)
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print("SUCCESS" if report["status"]=="success" else "ERROR: "+report.get("message_uk","Надішліть RESULT.txt"))
    print("RESULT.txt is ready. No weights or photos were uploaded.")
    return 0 if report["status"]=="success" else 1


if __name__=="__main__":
    raise SystemExit(main())
