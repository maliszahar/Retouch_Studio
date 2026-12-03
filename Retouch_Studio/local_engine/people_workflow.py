"""Retouch Studio 2.0.5 — асинхронний міст до наявних середовищ, без файлів фото.

Один процес/завдання одночасно. Моделі лише читаються, середовища не змінюються.
Фото завантажується частинами лише в оперативну пам'ять і не пишеться на диск.
by malysh
"""
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time
import uuid

VERSION = "2.0.5"
ROOT = Path(__file__).resolve().parent.parent
WORKER = Path(__file__).with_name("people_worker.py")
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


def discover_python(kind, root=ROOT, run=subprocess.run):
    """Перевіряємо основну папку та Retouch_OLD_TESTS; нічого не встановлюємо."""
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
        if not path.is_file():
            continue
        try:
            result = run([str(path), "-c", IMPORTS[kind]], capture_output=True,
                         timeout=60, env=worker_env(),
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode == 0:
                return path
            reasons.append(str(path) + ": відсутні потрібні бібліотеки")
        except (OSError, subprocess.TimeoutExpired):
            reasons.append(str(path) + ": не відповідає")
    raise RuntimeError("Не знайдено робоче середовище " + kind +
                       ". Перевірено робочу папку та Retouch_OLD_TESTS. " + "; ".join(reasons))


def worker_env():
    env = os.environ.copy()
    env.update(PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1",
               HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    return env


def execute(payload, progress=None):
    op = payload.get("op")
    if op not in ("foreground", "instances", "edit", "mask_to_gray"):
        raise ValueError("Невідома операція")
    python = discover_python("edit" if op == "edit" else "model")
    # stdin/stdout — тільки пам'ять, без тимчасового JPEG і без журналу з фото.
    process = subprocess.Popen([str(python), str(WORKER)],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               env=worker_env(),
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        process.stdin.write(json.dumps(payload).encode("utf-8"))
        process.stdin.close()
    except (BrokenPipeError, OSError):
        pass
    deadline = time.monotonic() + (3600 if op == "edit" else 300)
    result_lines = []
    try:
        for raw in iter(process.stdout.readline, b""):
            if time.monotonic() > deadline:
                process.kill()
                raise TimeoutError("Завдання перевищило ліміт часу")
            line = raw.strip()
            if line.startswith(b"RS_WORKFLOW_RESULT:"):
                result_lines.append(line[len(b"RS_WORKFLOW_RESULT:"):])
            elif line.startswith(b"RS_WORKFLOW_PROGRESS:"):
                try:
                    value = int(line[len(b"RS_WORKFLOW_PROGRESS:"):].decode("utf-8", "replace"))
                except ValueError:
                    continue
                if progress is not None:
                    progress(max(0, min(100, value)))
        returncode = process.wait(timeout=max(1.0, deadline - time.monotonic()))
    except Exception:
        process.kill()
        raise
    if returncode != 0 or not result_lines:
        # Не повертаємо stdout: стороння бібліотека може надрукувати вхідні дані.
        raise RuntimeError("Вікно/модель не завершили завдання. " +
                           process.stderr.read().decode("utf-8", "replace")[-1500:])
    return json.loads(result_lines[-1])


class Jobs:
    def __init__(self, runner=execute, clock=time.monotonic):
        self.runner, self.clock = runner, clock
        self.lock = threading.Lock()
        self.jobs = {}
        self.photos = {}

    def _expire(self):
        now = self.clock()
        self.jobs = {k: v for k, v in self.jobs.items()
                     if v["state"] == "running" or now - v["finished"] < 600}
        if not any(v["state"] == "running" for v in self.jobs.values()):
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
        if payload.get("op") not in ("foreground", "instances", "edit", "mask_to_gray"):
            raise ValueError("Невідома операція")
        work = dict(payload)
        with self.lock:
            self._expire()
            if any(v["state"] == "running" for v in self.jobs.values()):
                raise ValueError("Попереднє завдання ще працює. Закрийте ласо або дочекайтеся моделі.")
            if payload.get("op") != "mask_to_gray" and not work.get("jpeg"):
                photo_id = str(work.get("photo_id") or "")
                entry = self.photos.get(photo_id)
                if not entry or "jpeg" not in entry:
                    raise PhotoMissingError(photo_id)
                entry["updated"] = self.clock()
                work["jpeg"] = entry["jpeg"]
            # Не накопичуємо великі маски завершених запитів.
            self.jobs.clear()
            key = uuid.uuid4().hex
            self.jobs[key] = {"state": "running", "progress": 0, "started": self.clock()}
        threading.Thread(target=self._run, args=(key, work), daemon=True).start()
        return {"ok": True, "job_id": key}

    def _run(self, key, payload):
        def update_progress(value):
            with self.lock:
                job = self.jobs.get(key)
                if job is not None:
                    job["progress"] = value
        try:
            result = self.runner(payload, progress=update_progress)
            value = {"state": "done", "result": result}
        except Exception as error:
            value = {"state": "error", "error": str(error)}
        with self.lock:
            value["finished"] = self.clock()
            self.jobs[key] = value

    def poll(self, key):
        with self.lock:
            self._expire()
            value = self.jobs.get(key)
            if value is None:
                raise ValueError("Завдання не знайдено або час зберігання результату минув")
            result = {k: v for k, v in value.items() if k != "finished"}
            if value.get("state") == "running":
                result["elapsed"] = round(self.clock() - value.get("started", self.clock()), 1)
            return {"ok": True, **result}


JOBS = Jobs()
