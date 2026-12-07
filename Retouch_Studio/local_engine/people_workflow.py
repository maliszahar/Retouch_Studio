"""Retouch Studio 2.0.35 — асинхронний міст до наявних середовищ, без файлів фото.

Один процес/завдання одночасно. Моделі лише читаються, середовища не змінюються.
Фото завантажується частинами лише в оперативну пам'ять і не пишеться на диск.
by malysh
"""
from contextlib import contextmanager
from perf_trace import clean_event
from model_lifecycle import MODELS as MODEL_RESOURCES
from retouch_runtime import STAGES as RETOUCH_STAGES
import json
import inspect
import queue
import os
from pathlib import Path
import re
import subprocess
import threading
import time
import uuid

VERSION = "2.0.36"
ROOT = Path(__file__).resolve().parent.parent
WORKER = Path(__file__).with_name("people_worker.py")
SAM31_WORKER = Path(__file__).with_name("sam31_worker.py")
SAPIENS_WORKER = Path(__file__).with_name("sapiens_worker.py")
MAX_PHOTO_B64 = 48 * 1024 * 1024
MAX_CHUNK_B64 = 4 * 1024 * 1024
PHOTO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

ENVS = {
    "model": [
        ("ПОРІВНЯННЯ_МОДЕЛЕЙ_1.8.0", ".comparison_env"),
        ("ВИПРАВЛЕННЯ_ТЕСТУ_1.8.1", ".comparison_env"),
        ("Retouch_Studio_1.9.3", ".lasso_env"),
        ("Retouch_Studio_1.8.8", ".rf_sam_env"),
        ("ТЕСТ_RF_SAM2_1.8.8", ".rf_sam_env"),
    ],
    "edit": [("Retouch_Studio_1.9.3", ".lasso_env")],
}
IMPORTS = {
    "model": "import numpy,cv2,onnxruntime",
    "edit": "import numpy,cv2,PIL,tkinter; from skimage.graph import MCP_Geometric",
}


class PhotoMissingError(KeyError):
    """Знімок у пам'яті рушія відсутній (наприклад після перезапуску server.py)."""


def discover_python(kind, root=ROOT, run=None, cancel_event=None, deadline=None):
    """Probe local environments; stop the probe process on cancel/deadline."""
    candidates = []
    override = os.environ.get("RS_WORKFLOW_" + kind.upper() + "_PYTHON")
    if override:
        candidates.append(Path(override))
    for base in (Path(root), Path(root) / "Retouch_OLD_TESTS"):
        for folder, env in ENVS[kind]:
            candidate = base / folder / env / "Scripts" / "python.exe"
            if candidate not in candidates:
                candidates.append(candidate)
    reasons = []
    for path in candidates:
        check_cancel(cancel_event, deadline)
        if not path.is_file():
            continue
        args = [str(path), "-c", IMPORTS[kind]]
        try:
            if run is not None:  # explicit test runner
                result = run(args, capture_output=True, timeout=60, env=worker_env(),
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                code = result.returncode
            else:
                probe = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         env=worker_env(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                probe_end = time.monotonic() + 60
                try:
                    while probe.poll() is None:
                        check_cancel(cancel_event, deadline)
                        if time.monotonic() >= probe_end:
                            raise subprocess.TimeoutExpired(args, 60)
                        try: probe.wait(timeout=.1)
                        except subprocess.TimeoutExpired: pass
                    code = probe.returncode
                finally:
                    if probe.poll() is None: probe.kill()
                    probe.wait(timeout=5)
            if code == 0:
                return path
            reasons.append(str(path) + ": відсутні потрібні бібліотеки")
        except TimeoutError:
            raise
        except (OSError, subprocess.TimeoutExpired):
            reasons.append(str(path) + ": не відповідає")
    raise RuntimeError("Не знайдено робоче середовище " + kind +
                       ". Перевірено робочу папку та Retouch_OLD_TESTS. " + "; ".join(reasons))


def check_cancel(cancel_event, deadline):
    if cancel_event is not None and cancel_event.is_set():
        raise RuntimeError("Завдання скасовано")
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError("Завдання перевищило ліміт часу")


def worker_env():
    env = os.environ.copy()
    for name in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "HUGGINGFACE_TOKEN"):
        env.pop(name, None)
    env.update(PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1",
               HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    return env


def reap_worker(process):
    """Confirm our child is dead; fail closed rather than overlap unknown VRAM."""
    for attempt in range(2):
        try:
            if process.poll() is None: process.kill()
            process.wait(timeout=5)
            return
        except (subprocess.TimeoutExpired, OSError):
            pass
    MODEL_RESOURCES.quarantine()
    raise RuntimeError("Не підтверджено завершення модельного процесу. Нові моделі заблоковано до перезапуску рушія.")


def execute(payload, progress=None, cancel_event=None, timeout_seconds=None, timing=None):
    """A model child MUST exit before another model can acquire this lease."""
    if payload.get("op") not in ("foreground", "instances", "sam31", "skin") + RETOUCH_STAGES:
        return _execute(payload, progress, cancel_event, timeout_seconds, timing)
    if payload.get("op") == "skin":
        from sapiens_runtime import DEFAULT_MODEL, select_model
        select_model(payload.get("skin_model", DEFAULT_MODEL))
    cancel_event = cancel_event or threading.Event()
    duration = timeout_seconds if timeout_seconds is not None else (900 if payload.get("op") in ("sam31", "skin") else 300)
    deadline = time.monotonic() + duration
    with MODEL_RESOURCES.use(release_before=True, check=lambda:check_cancel(cancel_event, deadline)):
        # _execute waits/kills/reaps the child before releasing the model lease.
        return _execute(payload, progress, cancel_event, max(.001, deadline-time.monotonic()), timing)


def _execute(payload, progress=None, cancel_event=None, timeout_seconds=None, timing=None):
    """Bounded pipes with a deadline independent of stdout and a cancellable worker."""
    op = payload.get("op")
    if op not in ("foreground", "instances", "sam31", "edit", "skin", "skin_edit") + RETOUCH_STAGES:
        raise ValueError("Невідома операція")
    cancel_event = cancel_event or threading.Event()
    deadline = time.monotonic() + (timeout_seconds if timeout_seconds is not None else (3600 if op in ("edit", "skin_edit") else 900 if op == "sam31" else 300))
    def check():
        check_cancel(cancel_event, deadline)
    check()
    @contextmanager
    def timed(stage):
        started = time.perf_counter()
        failed = False
        try:
            yield
        except BaseException:
            failed = True
            raise
        finally:
            if timing is not None:
                timing({"stage": stage, "ms": (time.perf_counter()-started)*1000, "failed": failed})
    with timed("bridge.environment_discovery_and_probe"):
        env = worker_env()
        worker = WORKER
        if op in RETOUCH_STAGES:
            from retouch_runtime import resolve, paths
            # Skin Compare has torch/Pillow but NO OpenCV requirement. Geometry
            # detection alone uses the existing OpenCV model environment.
            if op == "retouch_prepare":
                python = discover_python("model", cancel_event=cancel_event, deadline=deadline)
                weights = paths()
            else:
                selected, weights = resolve()
                python = selected["python"]
            worker = Path(__file__).with_name("retouch_worker.py")
            env.pop("PYTHONHOME", None)
            env.pop("PYTHONPATH", None)
            env["RS_RETOUCH_WEIGHTS"] = json.dumps({k:str(v) for k,v in weights.items()})
        elif op == "skin":
            from sapiens_runtime import resolve_runtime
            selected = resolve_runtime()
            python, worker = selected["python"], SAPIENS_WORKER
            env.pop("PYTHONHOME", None)
            env.pop("PYTHONPATH", None)
            env.update(RS_SAPIENS_RUNTIME=str(selected["runtime"]), RS_SAPIENS_MODELS=str(selected["model_root"]))
        elif op == "sam31":
            from sam31_runtime import resolve_runtime
            selected = resolve_runtime()
            python = selected["python"]
            worker = SAM31_WORKER
            # The chosen executable/site-packages define SAM's environment.
            # Do not inherit a global Python override from the engine launcher.
            env.pop("PYTHONHOME", None)
            env.pop("PYTHONPATH", None)
            env.update(RS_SAM31_RUNTIME=str(selected["runtime"]),
                       RS_SAM31_CHECKPOINT=str(selected["checkpoint"]))
        else:
            python = discover_python("edit" if op in ("edit", "skin_edit") else "model",
                                     cancel_event=cancel_event, deadline=deadline)
    check()
    with timed("bridge.process_spawn"):
        process = subprocess.Popen([str(python), str(worker)],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   env=env,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    lines = queue.Queue(maxsize=2)
    stopped = threading.Event()
    errors = bytearray()
    result = None
    max_result = 128 * 1024 * 1024
    def enqueue(value):
        while not stopped.is_set():
            try:
                lines.put(value, timeout=.1)
                return
            except queue.Full:
                continue
    def read_stdout():
        try:
            while not stopped.is_set():
                raw = process.stdout.readline(max_result + 1)
                if not raw:
                    break
                if len(raw) > max_result:
                    enqueue(ValueError("Результат перевищує ліміт пам’яті"))
                    break
                enqueue(raw)
        except (OSError, ValueError) as error:
            enqueue(error)
        finally:
            process.stdout.close()
            enqueue(None)
    def read_stderr():
        try:
            while not stopped.is_set():
                raw = process.stderr.read(4096)
                if not raw:
                    break
                errors.extend(raw)
                if len(errors) > 65536:
                    del errors[:-65536]
        except (OSError, ValueError):
            pass
        finally:
            process.stderr.close()
    def write_stdin():
        try:
            with timed("bridge.payload_json"):
                encoded = json.dumps(payload).encode("utf-8")
            with timed("bridge.stdin_write"):
                process.stdin.write(encoded)
                process.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass
        finally:
            try: process.stdin.close()
            except (OSError, ValueError): pass
    threads = [threading.Thread(target=fn, daemon=True) for fn in (read_stdout, read_stderr, write_stdin)]
    for thread in threads:
        thread.start()
    try:
        while True:
            check()
            try:
                raw = lines.get(timeout=.1)
            except queue.Empty:
                continue
            if raw is None:
                break
            if isinstance(raw, Exception):
                raise raw
            line = raw.strip()
            if line.startswith(b"RS_WORKFLOW_RESULT:"):
                result = line[len(b"RS_WORKFLOW_RESULT:"):]
            elif line.startswith(b"RS_WORKFLOW_TIMING:"):
                try:
                    event = clean_event(json.loads(line[len(b"RS_WORKFLOW_TIMING:"):]))
                    if event is not None and timing is not None:
                        timing(event)
                except (ValueError, TypeError):
                    pass
            elif line.startswith(b"RS_WORKFLOW_PROGRESS:"):
                try:
                    value = int(line[len(b"RS_WORKFLOW_PROGRESS:"):])
                except ValueError:
                    continue
                if progress is not None:
                    progress(max(0, min(100, value)))
        check()
        while process.poll() is None:
            check()
            try: process.wait(timeout=.1)
            except subprocess.TimeoutExpired: pass
        returncode = process.returncode
        if returncode != 0 or result is None:
            raise RuntimeError("Вікно/модель не завершили завдання. " + errors.decode("utf-8", "replace")[-1500:])
        with timed("bridge.result_json_parse"):
            return json.loads(result)
    finally:
        stopped.set()
        try:
            reap_worker(process)
        finally:
            # Closing a buffered pipe from this thread could itself hang.
            # Each I/O reader owns its pipe; child termination releases I/O.
            for thread in threads:
                thread.join(timeout=1)


class Jobs:
    def __init__(self, runner=execute, clock=time.monotonic):
        self.runner, self.clock = runner, clock
        self.lock = threading.Lock()
        self.jobs = {}
        self.photos = {}

    def _expire(self):
        now = self.clock()
        self.jobs = {k: v for k, v in self.jobs.items()
                     if v["state"] in ("running", "cancelling") or now - v["finished"] < 600}
        if not any(v["state"] in ("running", "cancelling") for v in self.jobs.values()):
            self.photos = {k: v for k, v in self.photos.items() if now - v["updated"] < 1800}

    def upload_photo_chunk(self, payload):
        photo_id = str(payload.get("photo_id") or "")
        if not PHOTO_ID_RE.match(photo_id):
            raise ValueError("Невірний ідентифікатор знімка")
        index = int(payload.get("index", -1))
        total = int(payload.get("total", 0))
        chunk = payload.get("chunk")
        if total < 1 or total > 64 or index < 0 or index >= total:
            raise ValueError("Невірний номер частини знімка")
        if not isinstance(chunk, str) or not chunk or len(chunk) > MAX_CHUNK_B64:
            raise ValueError("Невірний розмір частини знімка")
        with self.lock:
            self._expire()
            now = self.clock()
            entry = self.photos.get(photo_id)
            if index == 0 or entry is None or entry.get("total") != total:
                # Тримаємо в пам'яті лише один активний знімок.
                self.photos = {
                    photo_id: {"total": total, "chunks": [None] * total, "size": 0, "updated": now}
                }
                entry = self.photos[photo_id]
            if "jpeg" in entry:
                entry["updated"] = now
                return {"ok": True, "complete": True}
            old = entry["chunks"][index]
            new_size = entry["size"] - (len(old) if old else 0) + len(chunk)
            if new_size > MAX_PHOTO_B64:
                self.photos.pop(photo_id, None)
                raise ValueError("Фото перевищує ліміт пам'яті локального обміну")
            entry["chunks"][index] = chunk
            entry["size"] = new_size
            entry["updated"] = now
            complete = all(part is not None for part in entry["chunks"])
            if complete:
                entry["jpeg"] = "".join(entry["chunks"])
                del entry["chunks"]
            return {"ok": True, "complete": complete}

    def start(self, payload):
        if payload.get("op") not in ("foreground", "instances", "sam31", "edit", "skin", "skin_edit") + RETOUCH_STAGES:
            raise ValueError("Невідома операція")
        work = dict(payload)
        with self.lock:
            self._expire()
            if any(v["state"] in ("running", "cancelling") for v in self.jobs.values()):
                raise ValueError("Попереднє завдання ще працює. Закрийте ласо або дочекайтеся моделі.")
            if not work.get("jpeg") and (work.get("op") not in RETOUCH_STAGES or work.get("op") == "retouch_prepare"):
                photo_id = str(work.get("photo_id") or "")
                entry = self.photos.get(photo_id)
                if not entry or "jpeg" not in entry:
                    raise PhotoMissingError(photo_id)
                entry["updated"] = self.clock()
                work["jpeg"] = entry["jpeg"]
            # Не накопичуємо великі маски завершених запитів.
            self.jobs.clear()
            key = uuid.uuid4().hex
            self.jobs[key] = {"state": "running", "progress": 0, "started": self.clock(),
                              "cancel": threading.Event(), "done": threading.Event(), "photo_id": work.get("photo_id"), "timings": []}
        threading.Thread(target=self._run, args=(key, work), daemon=True).start()
        return {"ok": True, "job_id": key}

    def _run(self, key, payload):
        began = time.perf_counter()
        events = []
        def update_timing(event):
            safe = clean_event(event)
            if safe is not None:
                with self.lock:
                    if len(events) < 256:
                        events.append(safe)
        def update_progress(value):
            with self.lock:
                job = self.jobs.get(key)
                if job is not None:
                    job["progress"] = value
        try:
            with self.lock:
                cancel = self.jobs[key]["cancel"]
            with self.lock:
                self.jobs[key]["timings"] = events
            kwargs = {"progress": update_progress}
            if "timing" in inspect.signature(self.runner).parameters:
                kwargs["timing"] = update_timing
            if "cancel_event" in inspect.signature(self.runner).parameters:
                kwargs["cancel_event"] = cancel
            result = self.runner(payload, **kwargs)
            value = {"state": "done", "result": result}
        except Exception as error:
            value = {"state": "error", "error": str(error)}
        update_timing({"stage": "bridge.job_total", "ms": (time.perf_counter()-began)*1000})
        value["timings"] = events
        with self.lock:
            old = self.jobs.get(key)
            if old: old["done"].set()
            if old and old["cancel"].is_set():
                self.jobs.pop(key, None)
            else:
                value["finished"] = self.clock()
                self.jobs[key] = value

    def photo_status(self, photo_id):
        with self.lock:
            self._expire()
            entry = self.photos.get(str(photo_id or ""))
            complete = bool(entry and "jpeg" in entry)
            if complete: entry["updated"] = self.clock()
            return {"ok": True, "complete": complete}

    def release(self, job_id=None, photo_id=None):
        done = None
        with self.lock:
            if photo_id:
                self.photos.pop(str(photo_id), None)
            job = self.jobs.get(job_id)
            if job:
                if job["state"] in ("running", "cancelling"):
                    job["cancel"].set()
                    job["state"] = "cancelling"
                    done = job["done"]
                else:
                    self.jobs.pop(job_id, None)
        if done is not None and not done.wait(5):
            raise ValueError("Скасування ще триває. Дочекайтеся завершення процесу.")
        return {"ok": True}

    def sweep(self):
        with self.lock:
            self._expire()


    def poll(self, key):
        with self.lock:
            self._expire()
            value = self.jobs.get(key)
            if value is None:
                raise ValueError("Завдання не знайдено або час зберігання результату минув")
            result = {k: v for k, v in value.items() if k not in ("finished", "cancel", "done", "photo_id")}
            if "timings" in result:
                result["timings"] = list(result["timings"])
            if value.get("state") == "running":
                result["elapsed"] = round(self.clock() - value.get("started", self.clock()), 1)
            return {"ok": True, **result}


JOBS = Jobs()
