"""Retouch Studio 2.0.1 — асинхронний міст до наявних середовищ, без файлів фото.

Один процес/завдання одночасно. Моделі лише читаються, середовища не змінюються.
Результати живуть у пам'яті 10 хв після завершення; браузерний доступ блокує Handler.
by malysh
"""
import json
import os
from pathlib import Path
import subprocess
import threading
import time
import uuid

VERSION = "2.0.1"
ROOT = Path(__file__).resolve().parent.parent
WORKER = Path(__file__).with_name("people_worker.py")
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


def execute(payload):
    op = payload.get("op")
    if op not in ("foreground", "instances", "edit"):
        raise ValueError("Невідома операція")
    python = discover_python("edit" if op == "edit" else "model")
    # stdin/stdout — тільки пам'ять, без тимчасового JPEG і без журналу з фото.
    result = subprocess.run([str(python), str(WORKER)],
                            input=json.dumps(payload).encode("utf-8"), capture_output=True,
                            timeout=3600 if op == "edit" else 300, env=worker_env(),
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    marker = b"RS_WORKFLOW_RESULT:"
    lines = [line[len(marker):] for line in result.stdout.splitlines() if line.startswith(marker)]
    if result.returncode != 0 or not lines:
        # Не повертаємо stdout: стороння бібліотека може надрукувати вхідні дані.
        raise RuntimeError("Вікно/модель не завершили завдання. " +
                           result.stderr.decode("utf-8", "replace")[-1500:])
    return json.loads(lines[-1])


class Jobs:
    def __init__(self, runner=execute, clock=time.monotonic):
        self.runner, self.clock = runner, clock
        self.lock = threading.Lock()
        self.jobs = {}

    def _expire(self):
        now = self.clock()
        self.jobs = {k: v for k, v in self.jobs.items()
                     if v["state"] == "running" or now - v["finished"] < 600}

    def start(self, payload):
        if payload.get("op") not in ("foreground", "instances", "edit"):
            raise ValueError("Невідома операція")
        with self.lock:
            self._expire()
            if any(v["state"] == "running" for v in self.jobs.values()):
                raise ValueError("Попереднє завдання ще працює. Закрийте ласо або дочекайтеся моделі.")
            # Не накопичуємо великі маски завершених запитів.
            self.jobs.clear()
            key = uuid.uuid4().hex
            self.jobs[key] = {"state": "running"}
        threading.Thread(target=self._run, args=(key, payload), daemon=True).start()
        return {"ok": True, "job_id": key}

    def _run(self, key, payload):
        try:
            result = self.runner(payload)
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
            return {"ok": True, **{k: v for k, v in value.items() if k != "finished"}}


JOBS = Jobs()
