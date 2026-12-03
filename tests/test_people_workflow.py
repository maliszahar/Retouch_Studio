"""Синтетичні тести 2.0.1. Жодних приватних фото чи реальних ваг."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import base64
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import threading
import time
import types
from unittest.mock import patch, Mock

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "Retouch_Studio" / "local_engine"
LASSO = ROOT / "Retouch_Studio" / "Retouch_Lasso"
sys.path[:0] = [str(ENGINE), str(LASSO)]
import people_workflow as bridge
import people_worker as worker
from lasso_core import MaskDoc, MODE_ADD, MODE_REMOVE, Settings, LassoSession
from livewire import EdgeField


def await_job(jobs, key):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        value = jobs.poll(key)
        if value["state"] != "running":
            return value
        time.sleep(.005)
    raise AssertionError("test worker did not finish")


def test_png_roundtrip_and_overlay():
    mask = np.zeros((20, 30), np.uint8)
    mask[2:5, 7:13] = 128
    result = worker.mask_reply(mask)
    assert np.array_equal(worker.decode(result["mask"], "L"), mask)
    overlay = worker.decode(result["overlay"], "RGBA")
    assert (overlay[:, :, 3][mask == 0] == 0).all()
    assert (overlay[:, :, 3][mask > 0] > 0).all()
    assert not result["empty"]


def test_mask_to_gray_op_for_selected_person_layer():
    # «Слой виділеного»: op mask_to_gray повертає raw grayscale пікселі
    # обранної людини — плагін створює новий шар Photoshop із зеленим RGBA.
    mask = np.zeros((24, 40), np.uint8)
    mask[5:15, 8:22] = 255
    mask_png = worker.mask_reply(mask)["mask"]
    result = worker.run({"op": "mask_to_gray", "mask": mask_png})
    assert set(result) == {"gray", "width", "height"}
    assert result["width"] == 40 and result["height"] == 24
    raw = base64.b64decode(result["gray"])
    assert len(raw) == 40 * 24
    assert np.array_equal(np.frombuffer(raw, np.uint8).reshape(24, 40), mask)


def test_worker_does_not_require_pil_for_model_ops():
    # У старих .comparison_env може не бути Pillow: достатньо numpy + cv2 + onnxruntime.
    code = (
        "import sys; sys.modules['PIL'] = None; sys.modules['PIL.Image'] = None; "
        f"sys.path.insert(0, {str(ENGINE)!r}); import people_worker as w; "
        "import numpy as np; m = np.zeros((16, 24), np.uint8); m[2:6, 4:10] = 255; "
        "r = w.mask_reply(m); assert w.decode(r['mask'], 'L').shape == (16, 24)"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, proc.stderr


def test_head_from_mask_ignores_outstretched_arms_and_wide_portraits():
    mask = np.zeros((200, 200), np.uint8)
    # Голова зверху праворуч (x=130..170), а рука витягнута далеко ліворуч (x=10..170) нижче.
    mask[20:55, 130:170] = 255
    mask[55:180, 115:180] = 255
    mask[80:95, 10:130] = 255
    head = worker.head_from_mask(mask)
    assert 125 / 200 <= head["x"] <= 135 / 200
    assert head["y"] == pytest.approx(20 / 200)
    assert head["w"] == pytest.approx(40 / 200)
    # Крупний портрет: ширина голови > 0.18 НЕ обрізається штучно.
    closeup = np.zeros((200, 200), np.uint8)
    closeup[15:190, 40:160] = 255
    wide = worker.head_from_mask(closeup)
    assert wide["w"] == pytest.approx(120 / 200)


def test_invalid_mask_and_b64():
    with pytest.raises(Exception):
        worker.decode("not base64", "RGB")
    with pytest.raises(ValueError, match="Розміри"):
        worker.input_mask({"mask":worker.png(np.zeros((2, 2), np.uint8))}, (3, 4))
    assert not worker.input_mask({"blank":True}, (20, 30)).any()


class FakeSession:
    def __init__(self, outputs):
        self.outputs = outputs
    def get_inputs(self):
        return [type("Input", (), {"name":"image"})()]
    def run(self, outputs, inputs):
        data = inputs["image"]
        assert data.dtype == np.float32 and data.flags.c_contiguous
        return self.outputs


def test_biref_logits_and_bad_output():
    raw = np.full((1, 1, 1024, 1024), -8, np.float32)
    raw[:, :, 300:600, 300:600] = 8
    with patch.object(worker, "session", return_value=FakeSession([raw])):
        result = worker.foreground(np.zeros((80, 40, 3), np.uint8))
    mask = worker.decode(result["mask"], "L")
    assert mask.shape == (80, 40) and mask.max() == 255 and mask.min() == 0
    assert result["device"] == "CPU"
    assert "не гарантовано" in result["note"]
    with patch.object(worker, "session", return_value=FakeSession([np.zeros((1, 2))])):
        with pytest.raises(ValueError):
            worker.foreground(np.zeros((20, 20, 3), np.uint8))


@pytest.mark.parametrize("count", [0, 1, 2, 3, 5])
def test_rtm_multiple_instances_clipped_to_general(count):
    dets = np.zeros((1, count, 5), np.float32)
    dets[:, :, 4] = .8
    labels = np.zeros((1, count), np.int64)
    masks = np.zeros((1, count, 640, 640), np.float32)
    for i in range(count):
        masks[0, i, 50:550, 10 + 110*i:100 + 110*i] = 1
    outputs = [dets, labels, masks]
    general = np.full((64, 64), 255, np.uint8)
    general[30:35] = 0
    with patch.object(worker, "session", return_value=FakeSession(outputs)):
        result = worker.instances(np.zeros((64, 64, 3), np.uint8), general, "M")
    assert len(result["people"]) == count
    for person in result["people"]:
        mask = worker.decode(person["mask"], "L")
        assert not mask[30:35].any()
        assert not person["confirmed"]
    assert [p["head"]["x"] for p in result["people"]] == sorted(p["head"]["x"] for p in result["people"])


def test_bad_model_and_nonfinite_masks():
    with pytest.raises(ValueError):
        worker.instances(np.zeros((20, 20, 3), np.uint8), np.zeros((20, 20), np.uint8), "S")
    outputs = [np.array([[[0, 0, 1, 1, .8]]]), np.array([[0]]), np.full((1, 1, 640, 640), np.nan)]
    with patch.object(worker, "session", return_value=FakeSession(outputs)):
        with pytest.raises(ValueError):
            worker.instances(np.zeros((20, 20, 3), np.uint8), np.zeros((20, 20), np.uint8), "M")


def test_edit_bridge_cancel_and_clipping_no_disk(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rgb = np.zeros((20, 30, 3), np.uint8)
    general = np.zeros((20, 30), np.uint8)
    general[5:15, 5:15] = 255
    payload = {"op":"edit", "jpeg":worker.png(rgb), "blank":True, "limit":worker.png(general)}
    with patch.object(worker, "edit", return_value={"cancelled":True}) as fake_edit:
        assert worker.run(payload) == {"cancelled":True}
        assert fake_edit.call_args.kwargs["blank"] is True
    with patch.object(worker, "edit", return_value={**worker.mask_reply(np.full((20, 30), 255, np.uint8)), "cancelled":False}):
        result = worker.run(payload)
    assert result["clipped"]
    assert np.array_equal(worker.decode(result["mask"], "L"), general)
    assert list(tmp_path.iterdir()) == []


def test_memory_app_adapter_restores_hooks_and_handles_blank_and_save(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # Імітуємо мінімальний tkinter + mask_lasso.App без X11-дисплея.
    events = []
    class FakeWidget:
        def __init__(self, master=None, **kw):
            self.master = master
            self.kw = kw
        def pack(self, **kw): events.append(("pack", kw))
    class FakeRoot:
        def __init__(self): self.destroyed = False; self.quit_called = False
        def title(self, t): self.win_title = t
        def update_idletasks(self): pass
        def deiconify(self): events.append("deiconify")
        def state(self, s): events.append(("state", s))
        def lift(self): events.append("lift")
        def attributes(self, *a): events.append(("attr", a))
        def after(self, ms, fn): pass
        def focus_force(self): events.append("focus")
        def quit(self):
            self.quit_called = True
            events.append("quit")
        def destroy(self):
            assert self.quit_called, "quit() must precede destroy() so sidebar callbacks do not hit TclError"
            self.destroyed = True
            events.append("destroy")
        def mainloop(self):
            # Симулюємо редагування і натискання Ctrl+S / кнопки збереження.
            self._lasso_app.doc.cur[2:6, 3:8] = 255
            self._lasso_app.doc.version += 1
            self._lasso_app.save()

    fake_tk = types.ModuleType("tkinter")
    fake_tk.Tk = FakeRoot
    fake_tk.TclError = RuntimeError
    fake_ttk = types.ModuleType("tkinter.ttk")
    fake_ttk.Frame = FakeWidget
    fake_ttk.Button = FakeWidget
    fake_ttk.Label = FakeWidget
    fake_msg = types.ModuleType("tkinter.messagebox")
    fake_msg.askyesnocancel = lambda *a, **kw: True
    fake_tk.ttk = fake_ttk
    fake_tk.messagebox = fake_msg

    sentinel_size = lambda p: (_ for _ in ()).throw(AssertionError("disk read_mask_size called"))
    sentinel_photo = lambda p, **kw: (_ for _ in ()).throw(AssertionError("disk load_photo called"))
    sentinel_mask = lambda p: (_ for _ in ()).throw(AssertionError("disk load_mask called"))

    fake_ml = types.ModuleType("mask_lasso")
    fake_ml.read_mask_size = sentinel_size
    fake_ml.load_photo = sentinel_photo
    fake_ml.load_mask = sentinel_mask

    class BaseApp:
        def __init__(self, root, photo_path, mask_path, exif="auto"):
            msize = fake_ml.read_mask_size(mask_path)
            rgb, _ = fake_ml.load_photo(photo_path, exif=exif, mask_size=msize)
            m, _ = fake_ml.load_mask(mask_path)
            assert (rgb.shape[1], rgb.shape[0]) == msize
            self.root = root
            self.settings = Settings()
            self.doc = MaskDoc(m)
            self.sess = type("S", (), {"IDLE":"idle", "state":"idle", "message":""})()
            self.mode_var = type("V", (), {"val":MODE_REMOVE, "set":lambda s, v: setattr(s, "val", v)})()
            self.canvas = FakeWidget(master=FakeWidget(master=root))

    fake_ml.App = BaseApp
    rgb = np.zeros((12, 16, 3), np.uint8)
    mask = np.zeros((12, 16), np.uint8)
    with patch.dict(sys.modules, {"tkinter":fake_tk, "tkinter.ttk":fake_ttk, "tkinter.messagebox":fake_msg, "mask_lasso":fake_ml}):
        res = worker.edit(rgb, mask, blank=True)
    assert res["cancelled"] is False
    out = worker.decode(res["mask"], "L")
    assert out[3, 4] == 255 and out[0, 0] == 0
    assert fake_ml.read_mask_size is sentinel_size
    assert fake_ml.load_photo is sentinel_photo
    assert fake_ml.load_mask is sentinel_mask
    assert "deiconify" in events and "destroy" in events
    assert list(tmp_path.iterdir()) == []


def test_find_archived_environment_and_lasso_dir(tmp_path):
    path = tmp_path / "Retouch_OLD_TESTS" / "Retouch_Studio_1.9.3" / ".lasso_env" / "Scripts" / "python.exe"
    path.parent.mkdir(parents=True)
    path.touch()
    run = Mock(return_value=Mock(returncode=0))
    assert bridge.discover_python("edit", tmp_path, run) == path
    assert "tkinter" in run.call_args.args[0][-1]
    archived_lasso = tmp_path / "Retouch_OLD_TESTS" / "Retouch_Lasso"
    archived_lasso.mkdir(parents=True)
    (archived_lasso / "mask_lasso.py").write_text("# stub\n", encoding="utf-8")
    assert worker.find_lasso_dir(tmp_path) == archived_lasso


def test_missing_environment_does_not_install_or_remove(tmp_path):
    with pytest.raises(RuntimeError, match="Retouch_OLD_TESTS"):
        bridge.discover_python("edit", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_jobs_serialization_errors_expiry():
    release = threading.Event()
    now = [0]
    jobs = bridge.Jobs(lambda p, progress=None:(release.wait(2), {"mask":"test"})[1], lambda:now[0])
    key = jobs.start({"op":"edit", "jpeg":"data"})["job_id"]
    with pytest.raises(ValueError, match="Попереднє"):
        jobs.start({"op":"foreground", "jpeg":"data"})
    release.set()
    assert await_job(jobs, key)["result"] == {"mask":"test"}
    assert jobs.poll(key)["state"] == "done"
    now[0] = 601
    with pytest.raises(ValueError):
        jobs.poll(key)
    def fail(p, progress=None):
        raise ValueError("synthetic failure")
    jobs.runner = fail
    key = jobs.start({"op":"instances", "jpeg":"data"})["job_id"]
    assert await_job(jobs, key)["state"] == "error"


def test_photo_chunk_upload_and_start():
    """2.0.4: фото шлеться частинами; /workflow/start використовує photo_id."""
    jobs = bridge.Jobs(lambda p, progress=None: {"people": [], "model": "M"}, lambda: 0)
    photo_id = "test_photo"
    # Частина 1
    result = jobs.upload_photo_chunk({"photo_id": photo_id, "index": 0, "total": 2, "chunk": "aaa"})
    assert result["ok"] and not result["complete"]
    # Частина 2 — завершена
    result = jobs.upload_photo_chunk({"photo_id": photo_id, "index": 1, "total": 2, "chunk": "bbb"})
    assert result["ok"] and result["complete"]
    # Запуск без jpeg, лише photo_id
    key = jobs.start({"op": "instances", "photo_id": photo_id})["job_id"]
    assert await_job(jobs, key)["result"] == {"people": [], "model": "M"}
    # Невірний photo_id
    with pytest.raises(ValueError):
        jobs.upload_photo_chunk({"photo_id": "bad id!", "index": 0, "total": 1, "chunk": "x"})
    # photo_id без завантажених частин
    with pytest.raises(bridge.PhotoMissingError):
        jobs.start({"op": "instances", "photo_id": "missing_photo"})


def test_execute_uses_pipes_and_explicit_cpu_worker():
    # execute() працює через Popen з потоковим читанням stdout, щоб зчитувати
    # маркери RS_WORKFLOW_PROGRESS: (прогресс) і RS_WORKFLOW_RESULT: (завершення).
    lines = [b"noise\n", b"RS_WORKFLOW_PROGRESS:30\n", b"RS_WORKFLOW_PROGRESS:70\n",
             b"RS_WORKFLOW_RESULT:{\"cancelled\":true}\n"]
    lines_iter = iter(lines + [b""])
    fake_stdout = Mock()
    fake_stdout.readline = Mock(side_effect=lambda: next(lines_iter))
    fake_process = Mock(returncode=0, stdout=fake_stdout, stderr=b"")
    fake_process.wait = Mock(return_value=0)
    with patch.object(bridge, "discover_python", return_value=Path("python")), \
            patch.object(bridge.subprocess, "Popen", return_value=fake_process) as popen:
        progress = []
        result = bridge.execute({"op":"edit", "jpeg":"secret"}, progress=progress.append)
    assert result == {"cancelled": True}
    assert progress == [30, 70]
    kwargs = popen.call_args.kwargs
    assert b"secret" in fake_process.stdin.write.call_args.args[0]
    assert kwargs["stdout"] is bridge.subprocess.PIPE
    assert "shell" not in kwargs
    assert "capture_output" not in kwargs


def test_lasso_198_session_contours_toggle_pause_and_undo():
    # Перевіряємо збережену поведінку 1.9.8: клік без утримання, пауза/продовження,
    # декілька видимих обводок, перемикання обводки та Ctrl+Z.
    rgb = np.zeros((100, 100, 3), np.uint8)
    rgb[20:70, 20:70] = 220
    source = np.full((100, 100), 255, np.uint8)
    doc = MaskDoc(source)
    settings = Settings()
    field = EdgeField(rgb, settings.edge)
    sess = LassoSession(field, doc, settings)

    sess.click(20, 20, straight=True)
    assert sess.state == sess.TRACING
    sess.move(65, 20, straight=True)
    sess.click(65, 20, straight=True)
    sess.pause("ручна перевірка паузи")
    assert sess.paused
    sess.click(95, 95, straight=True)  # далеко від останньої точки — ще пауза
    assert sess.paused
    sess.click(65, 20, straight=True)  # біля останньої точки — продовжуємо
    assert not sess.paused
    sess.click(65, 65, straight=True)
    sess.click(20, 65, straight=True)
    assert sess.close(allow_long=True)
    sess.confirm()
    assert doc.cur[40, 40] == 0 and doc.cur[5, 5] == 255

    # Друга обводка поруч: обидві залишаються видимими в active_contours.
    settings.mode = MODE_REMOVE
    sess.click(75, 20, straight=True)
    sess.click(92, 20, straight=True)
    sess.click(92, 45, straight=True)
    sess.click(75, 45, straight=True)
    assert sess.close(allow_long=True)
    sess.confirm()
    assert len(sess.active_contours()) == 2

    # Перемикання першої обводки (як подвійний клік усередині неї).
    hits = sess.contours_at(40, 40)
    assert len(hits) == 1
    assert sess.begin_inversion(hits[0])
    sess.confirm()
    assert doc.cur[40, 40] == 255
    sess.undo()
    assert doc.cur[40, 40] == 0


def test_http_security_and_workflow_routes():
    spec = importlib.util.spec_from_file_location("rs_test_server", ENGINE / "server.py")
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)
    jobs = bridge.Jobs(lambda p, progress=None:{"people":[], "model":"M"})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    def request(path, payload, headers=None):
        conn = HTTPConnection("127.0.0.1", httpd.server_port, timeout=5)
        try:
            conn.request("POST", path, json.dumps(payload), {"Host":"127.0.0.1:8765", **(headers or {})})
            response = conn.getresponse()
            return response.status, json.loads(response.read()), dict(response.getheaders())
        finally:
            conn.close()
    try:
        with patch.object(bridge, "JOBS", jobs):
            # 2.0.4: сначала завантажимо фото частинами, потім стартуємо завдання
            status, chunk, _ = request("/workflow/photo_chunk",
                {"photo_id":"t1", "index":0, "total":1, "chunk":"abc"})
            assert status == 200 and chunk["complete"]
            status, data, headers = request("/workflow/start", {"op":"instances", "photo_id":"t1"})
            assert status == 200
            assert "Access-Control-Allow-Origin" not in headers
            await_job(jobs, data["job_id"])
            status, value, _ = request("/workflow/poll", {"job_id":data["job_id"]})
            assert status == 200 and value["result"]["people"] == []
            assert request("/workflow/start", {"op":"delete"})[0] == 400
            assert request("/workflow/poll", {"job_id":"missing"})[0] == 400
            assert request("/workflow/start", {"op":"edit"}, {"Origin":"https://evil.test"})[0] == 403
            assert request("/workflow/start", {"op":"edit"}, {"Sec-Fetch-Site":"cross-site"})[0] == 403
            assert request("/workflow/start", {"op":"edit"}, {"Host":"evil.test:8765"})[0] == 403
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(2)


def test_release_archives_202_structure_and_versions():
    import zipfile
    ccx = ROOT / "Retouch_Studio" / "Retouch_Studio_2.0.4.ccx"
    pkg = ROOT / "Retouch_Studio_2.0.4.zip"
    assert ccx.is_file() and pkg.is_file()
    assert not (ROOT / "Retouch_Studio" / "Retouch_Studio_1.7.1.ccx").exists()
    with zipfile.ZipFile(ccx) as zf:
        names = set(zf.namelist())
        assert {"index.html", "styles.css", "manifest.json", "main.js", "workflow_panel.js", "workflow_state.js"} <= names
        assert json.loads(zf.read("manifest.json"))["version"] == "2.0.4"
    with zipfile.ZipFile(pkg) as zf:
        names = set(zf.namelist())
        expected = {
            "local_engine/server.py", "local_engine/people_workflow.py", "local_engine/people_worker.py",
            "local_engine/index.html", "local_engine/main.js", "local_engine/manifest.json",
            "local_engine/styles.css", "local_engine/workflow_panel.js", "local_engine/workflow_state.js",
            "local_engine/START_LOCAL_ENGINE.bat", "local_engine/STOP_LOCAL_ENGINE.bat",
            "local_engine/REGISTER_START_BUTTON.bat",
            "Retouch_Studio_2.0.4.ccx", "ПРОЧИТАЙТЕ_МЕНЕ.txt",
        }
        assert names == expected
        for entry in expected:
            if entry.startswith("local_engine/"):
                rel = entry.split("/", 1)[1]
                assert zf.read(entry) == (ENGINE / rel).read_bytes()


def test_auto_preset_far_for_full_body():
    """2.0.4: дальній план, якщо в кадрі верх голови і пальці ніг (повна постать)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("rs_test_server2", ENGINE / "server.py")
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)
    # Повної постать: обличчя маленьке, ближче до верху, не сягає середини кадру
    result = server.auto_preset_reply({
        "faces": [{"x": 0.4, "y": 0.08, "w": 0.10, "h": 0.12}],
        "jpeg": "",
    })
    assert result["ok"] and result["preset"].endswith("far")
    # Крупний план: обличчя велике
    result = server.auto_preset_reply({
        "faces": [{"x": 0.2, "y": 0.1, "w": 0.5, "h": 0.5}],
        "jpeg": "",
    })
    assert result["ok"] and result["preset"].endswith("close")
    # Середній план: обличчя середнього розміру
    result = server.auto_preset_reply({
        "faces": [{"x": 0.3, "y": 0.2, "w": 0.25, "h": 0.25}],
        "jpeg": "",
    })
    assert result["ok"] and result["preset"].endswith("medium")

