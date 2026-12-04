"""SAM31 Safe Test 1.0.1. Own process, local checkpoint, no network fallback."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import importlib.metadata
import json
import os
import platform
import re
from pathlib import Path
import socket
import subprocess
import sys
import time
import traceback
import inspect

from PIL import Image

from safe_core import (ROOT, UPSTREAM_COMMIT, VERSION, export_masks, load_photo, sha256,
                       unpack_outputs, validate_prompts, validate_roi, verify_checkpoint, write_json)


def offline_runtime():
    cache = ROOT / "runtime" / "cache"
    for key, value in {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
                       "HF_HUB_DISABLE_IMPLICIT_TOKEN": "1", "DO_NOT_TRACK": "1", "PYTHONDONTWRITEBYTECODE": "1",
                       "TORCH_FORCE_WEIGHTS_ONLY_LOAD": "1", "WORLD_SIZE": "1", "RANK": "0", "LOCAL_RANK": "0", "USE_PERFLIB": "1",
                       "TRITON_CACHE_DIR": str(cache / "triton"), "HF_HOME": str(cache / "hf"),
                       "TORCH_HOME": str(cache / "torch")}.items():
        os.environ[key] = value
    for key in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"):
        os.environ.pop(key, None)  # only this child process; never print tokens
    def denied(*args, **kwargs):
        raise PermissionError("Мережу вимкнено в inference-процесі. Завантаження/надсилання заборонено.")
    socket.create_connection = denied
    socket.socket.connect = denied
    socket.socket.connect_ex = denied


def preflight(checkpoint, phase):
    phase("SHA-256 локальної моделі…")
    info = {"tool_version": VERSION, "upstream_commit": UPSTREAM_COMMIT,
            "python": sys.version.split()[0], "platform": platform.platform(),
            "checkpoint": verify_checkpoint(checkpoint)}
    if sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32:
        raise RuntimeError("Цей ізольований тест потребує Python 3.12 x64.")
    if sys.prefix == sys.base_prefix:
        raise RuntimeError("Запуск дозволений лише в окремому venv тесту, не глобальному Python.")
    phase("Перевірка PyTorch / CUDA / GPU…")
    import torch
    import torchvision
    if torch.__version__.split('+')[0] != '2.10.0' or torchvision.__version__.split('+')[0] != '0.25.0':
        raise RuntimeError("Потрібна пара torch 2.10.0 / torchvision 0.25.0 з ізольованого installer.")
    if not torch.cuda.is_available() or not torch.version.cuda:
        raise RuntimeError("CUDA недоступна: потрібен CUDA-wheel PyTorch та робочий драйвер NVIDIA.")
    cuda = tuple(int(v) for v in torch.version.cuda.split('.')[:2])
    if cuda < (12, 8):
        raise RuntimeError("Для Blackwell потрібна ця конфігурація з CUDA runtime 12.8 або новіше, не cu126.")
    prop = torch.cuda.get_device_properties(0)
    free, total = torch.cuda.mem_get_info(0)
    info["gpu"] = {"name": prop.name, "capability": list(torch.cuda.get_device_capability(0)),
                   "total_bytes": total, "free_bytes": free, "arch_list": torch.cuda.get_arch_list()}
    try:
        driver = subprocess.run(["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"],
                                capture_output=True, text=True, timeout=10,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        info["nvidia_smi_selected_fields"] = driver.stdout[:4000].strip()
    except (OSError, subprocess.TimeoutExpired):
        info["nvidia_smi_selected_fields"] = "unavailable (CUDA execution checks still apply)"
    info["torch"] = torch.__version__
    info["torchvision"] = torchvision.__version__
    info["cuda_runtime"] = torch.version.cuda
    warnings = []
    if '5060' not in prop.name or total < 15 * 1024**3:
        warnings.append("GPU/пам'ять відрізняються від очікуваної RTX 5060 Ti 16 ГБ.")
    if free < 8 * 1024**3:
        raise RuntimeError("Для безпечної спроби тест вимагає хоча б 8 ГіБ ВІЛЬНОЇ VRAM. Це не офіційний мінімум SAM і не гарантія достатності. Закрийте зайві GPU-програми вручну.")
    if not torch.cuda.is_bf16_supported():
        raise RuntimeError("BF16 недоступний; тест не підміняє режим або модель автоматично.")
    x = torch.randn(64, 64, device="cuda")
    y = x @ x.T
    assert torch.isfinite(y).all().item()
    torchvision.ops.nms(torch.tensor([[0., 0., 2., 2.]], device="cuda"),
                        torch.tensor([.9], device="cuda"), .5)
    torch.cuda.synchronize()
    phase("Малий Triton kernel: перевірка фактичного виконання…")
    from gpu_probe import run
    info["triton"] = run()
    import psutil
    info["ram"] = {"total_bytes": psutil.virtual_memory().total, "available_bytes": psutil.virtual_memory().available}
    if info["ram"]["available_bytes"] < 16 * 1024**3:
        warnings.append("Менше 16 ГіБ вільної RAM; подвійне читання checkpoint в upstream builder може вичерпати пам'ять. Загалом 32 ГБ не гарантують успіху.")
    source = ROOT / "runtime" / "sam3_source"
    from source_install import verify_source
    verify_source(source)
    import sam3
    if Path(sam3.__file__).resolve() != (source / "sam3" / "__init__.py").resolve():
        raise RuntimeError("Імпортовано інший sam3. Тест не використовуватиме сторонню/стару копію.")
    info["packages"] = {name: importlib.metadata.version(name) for name in (
        "timm", "numpy", "Pillow", "iopath", "einops", "huggingface-hub", "setuptools",
        "pycocotools", "scipy", "scikit-image", "opencv-python", "triton-windows")}
    info["warnings"] = warnings
    return info


def restore_derived_rope_buffers(model, state_dict, missing_keys):
    """Only reconstruct pinned ViT Attention real/imag caches from LOADED complex buffer.

    vitdet.Attention._setup_rope_freqs registers these views only for use_rope_real.
    Some checkpoints contain freqs_cis but not the derived views. Do not accept
    absent weights, absent complex source, different modules or arbitrary suffixes.
    """
    import torch
    restored = []
    for key in missing_keys:
        match = re.fullmatch(
            r"(detector\.backbone\.vision_backbone\.trunk\.blocks\.[0-9]+\.attn)"
            r"\.freqs_cis_(real|imag)", key)
        if not match:
            continue
        path, component = match.groups()
        base_key = path + ".freqs_cis"
        if base_key not in state_dict or base_key in missing_keys:
            continue
        module = model.get_submodule(path)
        if (type(module).__module__ != "sam3.model.vitdet" or type(module).__name__ != "Attention"
                or not module.use_rope_real or not module.use_rope or module.use_ve_rope):
            continue
        name = "freqs_cis_" + component
        if name in module._parameters or name not in module._buffers or "freqs_cis" not in module._buffers:
            continue
        base, target = module._buffers["freqs_cis"], module._buffers[name]
        if base is None or target is None or not torch.is_complex(base) or not torch.isfinite(base).all().item():
            continue
        source = base.real if component == "real" else base.imag
        if target.shape != source.shape or target.dtype != source.dtype or target.device != source.device:
            continue
        # copy_, not rebinding: retain registered buffer/device and refresh from the
        # checkpoint-loaded base rather than constructor defaults (copy can alias).
        with torch.no_grad():
            target.copy_(source.clone())
        restored.append(key)
    return restored


@contextmanager
def final_checkpoint_guard():
    """Final model must match, except explicitly reconstructed derived RoPE caches."""
    import torch
    original = torch.nn.Module.load_state_dict
    audit = {"final_model_checked": False}
    def checked(model, *args, **kwargs):
        result = original(model, *args, **kwargs)
        if type(model).__name__ == "Sam3MultiplexTrackingWithInteractivity":
            audit["missing_keys"] = list(result.missing_keys)
            audit["unexpected_keys"] = list(result.unexpected_keys)
            audit["final_model_checked"] = True
            state_dict = args[0] if args else kwargs["state_dict"]
            restored = restore_derived_rope_buffers(model, state_dict, result.missing_keys)
            unresolved = [key for key in result.missing_keys if key not in restored]
            audit["restored_derived_rope_buffers"] = restored
            audit["unresolved_missing_keys"] = unresolved
            if unresolved or result.unexpected_keys:
                raise RuntimeError("Final SAM 3.1 checkpoint keys mismatch; inference refused. "
                                   f"Missing: {unresolved[:10]}; unexpected: {result.unexpected_keys[:10]}")
            if restored:
                print(f"Reconstructed {len(restored)} derived RoPE buffers from loaded freqs_cis; no learned weights replaced.", flush=True)
        return result
    torch.nn.Module.load_state_dict = checked
    try:
        yield audit
        if not audit["final_model_checked"]:
            raise RuntimeError("Final checkpoint loading was not observed; inference refused.")
    finally:
        torch.nn.Module.load_state_dict = original


def build_predictor(checkpoint, audit_path=None):
    from sam3.model_builder import build_sam3_multiplex_video_predictor
    vocab = ROOT / "runtime" / "sam3_source" / "sam3" / "assets" / "bpe_simple_vocab_16e6.txt.gz"
    if not vocab.is_file():
        raise FileNotFoundError("Відсутній локальний BPE vocabulary офіційного репозиторію.")
    audit = {"final_model_checked": False}
    try:
        with final_checkpoint_guard() as audit:
            predictor = build_sam3_multiplex_video_predictor(
                checkpoint_path=str(Path(checkpoint).resolve()), bpe_path=str(vocab),
                max_num_objects=4, multiplex_count=16, use_fa3=False, use_rope_real=True,
                compile=False, warm_up=False, async_loading_frames=False)
    finally:
        if audit_path is not None:
            write_json(audit_path, audit)
    predictor.safe_test_checkpoint_audit = audit
    adapt_init_state(predictor)
    return predictor


def adapt_init_state(predictor):
    # Pinned upstream BasePredictor passes offload_state_to_cpu=False, but this
    # multiplex model's init_state has no such parameter. Only bridge that API
    # mismatch in memory; do not edit installed official source/weights.
    original = predictor.model.init_state
    if "offload_state_to_cpu" not in inspect.signature(original).parameters:
        def compatible_init(*args, offload_state_to_cpu=False, **kwargs):
            if offload_state_to_cpu:
                raise ValueError("Upstream multiplex не підтримує offload_state_to_cpu=True.")
            return original(*args, **kwargs)
        predictor.model.init_state = compatible_init


def infer(predictor, photo_copy, mode, prompts, threshold, phase):
    request = predictor.handle_request
    session = request({"type": "start_session", "resource_path": str(photo_copy),
                       "offload_video_to_cpu": True})["session_id"]
    try:
        if mode == "auto":
            phase("SAM 3.1: text prompt person, один кадр…")
            response = request({"type": "add_prompt", "session_id": session, "frame_index": 0,
                                "text": "person", "output_prob_thresh": threshold})
        else:
            # Fresh session, no automatic IDs to confuse mother/child between runs.
            # IDs 1/2 are user labels, not automatic gender/age recognition.
            for obj_id in (1, 2):
                points = prompts[str(obj_id)]
                phase(f"SAM 3.1: точки для {'мами' if obj_id == 1 else 'дитини'} (позначено вами)…")
                response = request({"type": "add_prompt", "session_id": session, "frame_index": 0,
                                    "obj_id": obj_id, "points": [p[:2] for p in points],
                                    "point_labels": [p[2] for p in points], "rel_coordinates": True,
                                    "clear_old_points": True, "output_prob_thresh": threshold})
        # Upstream output can share buffers; copy before closing the session.
        with Image.open(photo_copy) as image:
            return unpack_outputs(response["outputs"], image.size)
    finally:
        request({"type": "close_session", "session_id": session})


def run_job(job_path):
    job_path = Path(job_path).resolve(strict=True)
    out = job_path.parent
    if (out / "report.json").exists():
        raise FileExistsError("Цей запуск вже має report.json. Створіть нову папку запуску.")
    job = json.loads(job_path.read_text(encoding="utf-8"))
    mode = job["mode"]
    if mode not in ("diagnose", "auto", "refine"):
        raise ValueError("Невідомий режим.")
    report = {"tool_version": VERSION, "mode": mode, "status": "running", "quality_verified": False,
              "upstream_adapter": "init_state: omit unsupported offload_state_to_cpu=False only; source unchanged"}
    began = time.monotonic()
    def phase(text):
        print(text, flush=True)
        write_json(out / "status.json", {"phase": text, "elapsed_seconds": round(time.monotonic()-began, 1)})
    photo = None
    original_hash = None
    try:
        offline_runtime()
        report["environment"] = preflight(job["checkpoint"], phase)
        write_json(out / "environment.json", report["environment"])
        if mode != "diagnose":
            photo = Path(job["photo"]).resolve(strict=True)
            original_hash = sha256(photo)
            if original_hash != job["photo_sha256"]:
                raise ValueError("Фото змінилося після вибору. Виберіть його заново; старі точки не застосовано.")
            phase("Створення окремої EXIF-oriented копії фото…")
            image = load_photo(photo, job.get("max_side", 2048))
            copy = out / "input_copy.png"
            image.save(copy)
            report["photo_sha256_before"] = original_hash
            report["processed_size"] = list(image.size)
            prompts = validate_prompts(job["prompts"]) if mode == "refine" else None
            roi = prompts["roi"] if prompts else validate_roi(job.get("roi"))
            phase("Завантаження SAM 3.1 Multiplex. Це може зайняти час; без вигаданого відсотка…")
            predictor = build_predictor(job["checkpoint"], out / "checkpoint_key_audit.json")
            report["checkpoint_key_audit"] = predictor.safe_test_checkpoint_audit
            import torch
            torch.cuda.reset_peak_memory_stats()
            with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
                ids, masks, scores = infer(predictor, copy, mode, prompts, .5, phase)
            phase("Збереження окремих масок / накладань / прозорих копій…")
            roles = {"1": "мама — позначено користувачем", "2": "дитина — позначено користувачем"} if prompts else {}
            report["result"] = export_masks(out / "masks", image, ids, masks, scores, roi, roles)
            report["peak_vram_bytes_inference_only"] = torch.cuda.max_memory_allocated()
            if not ids:
                report["warning"] = "Нуль виявлень — не успішне виділення. Спробуйте ручні точки."
            if mode == "refine" and set(ids) != {1, 2}:
                report["warning"] = "Не повернуто обидва задані об'єкти 1 і 2. Ручне розділення не підтверджено."
        report["status"] = "completed_not_quality_verified"
    except Exception as error:
        report["status"] = "failed"
        report["error"] = f"{type(error).__name__}: {error}"
        traceback.print_exc()
    finally:
        if photo and original_hash:
            try:
                report["photo_sha256_after"] = sha256(photo)
            except OSError:
                report["photo_sha256_after"] = None
            report["original_unchanged"] = report["photo_sha256_after"] == original_hash
            if not report["original_unchanged"]:
                report["status"] = "failed"
                report["error"] = "Вхідний файл змінився під час тесту (можливо іншою програмою). Результат не вважати відповідним оригіналу."
        report["elapsed_seconds"] = round(time.monotonic()-began, 2)
        write_json(out / "report.json", report)
        phase("Готово: перевірте report.json і маски вручну." if report["status"] != "failed" else "Помилка. Причина в report.json та run.log.")
    return 1 if report["status"] == "failed" else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", required=True, type=Path)
    args = parser.parse_args()
    sys.exit(run_job(args.job))
