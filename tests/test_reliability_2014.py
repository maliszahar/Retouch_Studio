"""Regression tests for the audit findings; no Photoshop or real weights required."""
import importlib.util
import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest

ENGINE = Path(__file__).resolve().parents[1] / "Retouch_Studio/local_engine"
sys.path.insert(0, str(ENGINE))
import people_workflow as bridge

spec = importlib.util.spec_from_file_location("rs_reliability_server", ENGINE / "server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


@pytest.mark.parametrize("source", [
    "import time; time.sleep(30)",
    "import sys,time; sys.stderr.write('x'*1000000); sys.stderr.flush(); time.sleep(30)",
    "import os,time; os.close(1); time.sleep(30)",
])
def test_real_worker_deadline_even_with_silent_pipes(tmp_path, source):
    worker = tmp_path / "worker.py"
    worker.write_text(source)
    processes = []
    real_popen = subprocess.Popen
    def popen(*args, **kwargs):
        proc = real_popen(*args, **kwargs)
        processes.append(proc)
        return proc
    started = time.monotonic()
    with patch.object(bridge, "discover_python", return_value=Path(sys.executable)), \
         patch.object(bridge, "WORKER", worker), patch.object(bridge.subprocess, "Popen", side_effect=popen):
        with pytest.raises(TimeoutError):
            # Large stdin also tests a child that never reads its input.
            bridge.execute({"op": "foreground", "jpeg": "a" * 2000000}, timeout_seconds=.3)
    assert time.monotonic() - started < 4
    assert processes and all(p.poll() is not None for p in processes)


def test_real_worker_stderr_is_drained_and_progress_preserved(tmp_path):
    worker = tmp_path / "worker.py"
    worker.write_text("import sys\nsys.stdin.read()\nsys.stderr.write('x'*1000000)\n"
                      "print('RS_WORKFLOW_PROGRESS:42',flush=True)\n"
                      "print('RS_WORKFLOW_RESULT:{\"ok\":true}',flush=True)\n")
    progress = []
    with patch.object(bridge, "discover_python", return_value=Path(sys.executable)), patch.object(bridge, "WORKER", worker):
        assert bridge.execute({"op": "foreground"}, progress.append, timeout_seconds=4) == {"ok": True}
    assert progress == [42]


def test_cancel_after_stdout_closed(tmp_path):
    worker = tmp_path / "worker.py"
    worker.write_text("import os,time;os.close(1);time.sleep(30)")
    cancel = threading.Event()
    timer = threading.Timer(.25, cancel.set)
    timer.start()
    try:
        with patch.object(bridge, "discover_python", return_value=Path(sys.executable)), patch.object(bridge, "WORKER", worker):
            started = time.monotonic()
            with pytest.raises(RuntimeError, match="скасовано"):
                bridge.execute({"op": "foreground"}, cancel_event=cancel, timeout_seconds=20)
            assert time.monotonic() - started < 3
    finally:
        timer.cancel()


def test_discovery_cancel_reaps_probe(tmp_path, monkeypatch):
    monkeypatch.setenv("RS_WORKFLOW_MODEL_PYTHON", sys.executable)
    monkeypatch.setitem(bridge.IMPORTS, "model", "import time; time.sleep(30)")
    cancel = threading.Event()
    processes = []
    real_popen = subprocess.Popen
    def popen(*args, **kwargs):
        proc = real_popen(*args, **kwargs)
        processes.append(proc)
        return proc
    timer = threading.Timer(.2, cancel.set)
    timer.start()
    try:
        with patch.object(bridge.subprocess, "Popen", side_effect=popen):
            with pytest.raises(RuntimeError, match="скасовано"):
                bridge.discover_python("model", tmp_path, cancel_event=cancel)
        assert processes and all(p.poll() is not None for p in processes)
    finally:
        timer.cancel()


def test_release_waits_for_worker_and_discards_result():
    entered = threading.Event()
    def runner(payload, progress=None, cancel_event=None):
        entered.set()
        assert cancel_event.wait(2)
        return {"should_not_survive": True}
    jobs = bridge.Jobs(runner)
    key = jobs.start({"op": "foreground", "jpeg": "abc"})["job_id"]
    assert entered.wait(1)
    jobs.release(key)
    assert key not in jobs.jobs
    assert not any(j["state"] in ("running", "cancelling") for j in jobs.jobs.values())


def test_idle_sweep_and_photo_cache_status():
    now = [0]
    jobs = bridge.Jobs(clock=lambda: now[0])
    jobs.upload_photo_chunk({"photo_id": "photo", "index": 0, "total": 1, "chunk": "abc"})
    assert jobs.photo_status("photo")["complete"]
    now[0] = 1900
    jobs.sweep()
    assert not jobs.photo_status("photo")["complete"]


@pytest.fixture
def httpd():
    http = server.BoundedHTTPServer(("127.0.0.1", 0), server.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    yield http
    http.shutdown()
    http.server_close()
    thread.join(2)


@pytest.mark.parametrize("headers,status", [
    ("Content-Length: -1\r\n", 400),
    ("Content-Length: 0\r\nContent-Length: 0\r\n", 400),
    ("Transfer-Encoding: chunked\r\nContent-Length: 0\r\n", 400),
    ("", 400),
    ("Content-Length: 999999999\r\n", 413),
])
def test_invalid_framing_rejected_without_waiting_for_body(httpd, headers, status):
    with socket.create_connection(httpd.server_address, timeout=2) as client:
        client.sendall(("POST /auto_preset HTTP/1.1\r\nHost: 127.0.0.1:8765\r\n" + headers + "\r\n").encode())
        first = client.recv(4096).split(b"\r\n", 1)[0]
        assert f" {status} ".encode() in first


def test_settings_schema_and_atomic_restore(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    monkeypatch.setattr(server, "SETTINGS_PATH", str(path))
    good = {"sliders": {"textureOut": 90, "smoothingOut": 35}, "zones": {"faceOn": True}, "mix": 100}
    server.handle_settings("POST", json.dumps(good).encode())
    for invalid in ({"sliders": {"textureOut": -1}}, {"zones": {"faceOn": "yes"}}, {"mix": True}):
        with pytest.raises(ValueError):
            server.handle_settings("POST", json.dumps(invalid).encode())
    assert server.handle_settings("GET", b"")["settings"] == good
    assert not list(tmp_path.glob(".settings-*"))


def test_concurrency_is_bounded(httpd):
    acquired = 0
    try:
        while httpd.slots.acquire(blocking=False):
            acquired += 1
        assert acquired == 16
    finally:
        for _ in range(acquired):
            httpd.slots.release()
