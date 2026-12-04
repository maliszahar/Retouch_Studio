"""Retouch Studio 2.0.27: pinned local SAM 3.1 adapters proven in Safe Test 1.0.1.
No image files, downloads or modifications of model/source. No automatic installation.
"""
from contextlib import contextmanager
import hashlib
import inspect
import json
import os
import re
from pathlib import Path, PurePosixPath
import socket
import sys
from perf_trace import emit, span

COMMIT = "31cb7e624e4fe95301b1be1d4e809111593d2e45"
EXPECTED_SHA256 = "0567debeec80ba4ac6369540c6c248025283cb3ff2b92827509e57e2b3541cb6"
RUNTIME = Path(os.environ.get('RS_SAM31_RUNTIME', '.')).resolve()


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(8*1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def offline_runtime():
    cache = Path(__file__).resolve().parent / '.sam31_cache'
    for key,value in {"HF_HUB_OFFLINE":"1", "TRANSFORMERS_OFFLINE":"1", "HF_HUB_DISABLE_TELEMETRY":"1",
                      "HF_HUB_DISABLE_IMPLICIT_TOKEN":"1", "DO_NOT_TRACK":"1", "PYTHONDONTWRITEBYTECODE":"1",
                      "TORCH_FORCE_WEIGHTS_ONLY_LOAD":"1", "WORLD_SIZE":"1", "RANK":"0", "LOCAL_RANK":"0", "USE_PERFLIB":"1",
                      "HF_HOME":str(cache/'hf'), "TORCH_HOME":str(cache/'torch'),
                      "TRITON_CACHE_DIR":str(cache/'triton')}.items():
        os.environ[key] = value
    for key in ('HF_TOKEN','HUGGING_FACE_HUB_TOKEN'):
        os.environ.pop(key,None)
    def denied(*a,**kw):
        raise PermissionError('Мережу вимкнено в SAM 3.1 worker. Завантаження або upload не дозволені.')
    socket.create_connection = denied
    socket.socket.connect = denied
    socket.socket.connect_ex = denied


def verify_source(source):
    if (source/'.pinned_commit').read_text().strip() != COMMIT:
        raise ValueError('Непідтримувана версія джерела SAM 3.1; нічого не оновлено автоматично.')
    manifest = json.loads((source/'.source_hashes.json').read_text())
    if 'sam3/model_builder.py' not in manifest:
        raise ValueError('Неповний manifest SAM 3.1.')
    for name,expected in manifest.items():
        parts=PurePosixPath(name).parts
        if not parts or '..' in parts or PurePosixPath(name).is_absolute() or '\\' in name or ':' in name:
            raise ValueError('Невірний шлях у manifest SAM 3.1.')
        if digest(source.joinpath(*parts)) != expected:
            raise ValueError('Джерело SAM 3.1 змінено. Перевірку не вимкнено.')


def preflight(checkpoint):
    if sys.version_info[:2] != (3,12) or sys.prefix == sys.base_prefix or sys.maxsize <= 2**32:
        raise RuntimeError('Потрібне вже встановлене окреме SAM31 середовище Python 3.12 x64.')
    if Path(sys.prefix).resolve() != (RUNTIME/'venv').resolve():
        raise RuntimeError('Інший Python замість вибраного SAM31 venv. Перевірте CONFIGURE_SAM31.bat.')
    with span('sam31.checkpoint_sha256'):
        if Path(checkpoint).suffix.lower() != '.pt' or digest(checkpoint) != EXPECTED_SHA256:
            raise ValueError('SHA-256 SAM 3.1 НЕ ЗБІГАЄТЬСЯ. Модель не завантажено й не змінено.')
    with span('sam31.source_verify'):
        verify_source(RUNTIME/'sam3_source')
    with span('sam31.torch_import'):
        import torch
        import torchvision
    if torch.__version__ != '2.10.0+cu128' or torchvision.__version__ != '0.25.0+cu128':
        raise RuntimeError('Потрібна перевірена пара torch 2.10.0+cu128 / torchvision 0.25.0+cu128.')
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError('CUDA/BF16 недоступні. Автоматичного переходу на CPU або іншу модель немає.')
    free,total=torch.cuda.mem_get_info(0)
    emit('sam31.gpu_memory',0,bytes=int(free))
    if free < 8*1024**3:
        raise RuntimeError('Менше 8 ГіБ вільної VRAM. Закрийте зайві GPU-програми вручну. Цей поріг не гарантує достатності пам’яті SAM.')
    with span('sam31.cuda_triton_probe'):
        from sam31_gpu_probe import run
        run()
        torchvision.ops.nms(torch.tensor([[0.,0.,2.,2.]],device='cuda'),torch.tensor([.9],device='cuda'),.5)
        torch.cuda.synchronize()
    import sam3
    if Path(sam3.__file__).resolve() != (RUNTIME/'sam3_source/sam3/__init__.py').resolve():
        raise RuntimeError('Імпортовано інший sam3 замість перевіреного джерела вибраного тесту.')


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


def build_predictor(checkpoint):
    from sam3.model_builder import build_sam3_multiplex_video_predictor
    vocab = RUNTIME / "sam3_source" / "sam3" / "assets" / "bpe_simple_vocab_16e6.txt.gz"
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
        # Numeric audit only; full key exceptions stay in the normal worker error.
        emit("sam31.checkpoint_keys", 0, count=len(audit.get("restored_derived_rope_buffers", [])),
             failed=bool(audit.get("unresolved_missing_keys") or audit.get("unexpected_keys")))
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
