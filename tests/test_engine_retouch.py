"""Маленькі синтетичні перевірки рушія; не замінюють фото-тест у Photoshop."""
import importlib.util
from pathlib import Path
import numpy as np

path = Path(__file__).resolve().parents[1] / "Retouch_Studio/local_engine/server.py"
spec = importlib.util.spec_from_file_location("rs_engine", path)
engine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(engine)

rng = np.random.default_rng(42)
image = np.empty((160, 160, 3), dtype=np.uint8)
image[:] = [190, 135, 105]
image = np.clip(image.astype(np.int16) + rng.integers(-20, 21, image.shape), 0, 255).astype(np.uint8)
original = image.copy()
face = [{"x": .15, "y": .1, "w": .7, "h": .75, "kind": "face"}]
params = {key: 0 for key in engine.EFFECT_DEFAULTS}
params.update(texture=90, smoothing=35)
for person in ("man", "woman", "child"):
    layers, _, _, profile = engine.retouch_pipeline(image.tobytes(), 160, 160, face, params, subject=person)
    assert profile["subject"] == person
    assert [layer["id"] for layer in layers] == ["smoothing"], (person, layers)
params["smoothing"] = 0
layers, _, _, _ = engine.retouch_pipeline(image.tobytes(), 160, 160, face, params, subject="woman")
assert not layers, "Нульові ефекти не повинні створювати шари"
assert np.array_equal(image, original), "Вхідні пікселі повинні залишатися незмінними"
print("OK: згладжування трьох профілів, нульові ефекти та незмінність вхідних пікселів")

# Справжній локальний HTTP-запит: панель отримує той самий формат RS02.
import base64
import json
import struct
import threading
from urllib.request import Request, urlopen

http = engine.ThreadingHTTPServer(("127.0.0.1", 0), engine.Handler)
worker = threading.Thread(target=http.serve_forever, daemon=True)
worker.start()
try:
    base = f"http://127.0.0.1:{http.server_port}"
    with urlopen(Request(base + "/health", headers={"Host": "127.0.0.1:8765"})) as response:
        health = json.load(response)
    assert health["engine_build"] == "1.7.3"
    params["smoothing"] = 35
    body = json.dumps({"contract": 2, "width": 160, "height": 160,
                       "pixels": base64.b64encode(image.tobytes()).decode("ascii"),
                       "faces": face, "params": params, "subject": "child"}).encode()
    with urlopen(Request(base + "/retouch-skin", data=body, headers={"Content-Type": "text/plain", "Host": "127.0.0.1:8765"})) as response:
        raw = response.read()
    magic, length, count = struct.unpack("<4sII", raw[:12])
    meta = json.loads(raw[12:12 + length])
    assert magic == b"RS02" and count == 1 and meta["subject"] == "child"
    assert meta["layers"][0]["id"] == "smoothing"
    assert len(raw) == 12 + length + meta["layers"][0]["length"]
    print("OK: /health і /retouch-skin, бінарний формат RS02")
    ok, jpeg_raw = engine.cv2.imencode('.jpg', engine.cv2.cvtColor(image, engine.cv2.COLOR_RGB2BGR))
    assert ok
    jpeg64 = base64.b64encode(jpeg_raw.tobytes()).decode('ascii')
    for endpoint, payload in (
        ('/preview_mask', {'jpeg': jpeg64, 'faces': face, 'neck': True}),
        ('/auto_preset', {'jpeg': jpeg64, 'faces': face}),
    ):
        req = Request(base + endpoint, data=json.dumps(payload).encode(),
                      headers={'Content-Type': 'text/plain', 'Host': '127.0.0.1:8765'})
        with urlopen(req) as response:
            result = json.load(response)
        assert result['ok'], result
        assert result.get('png' if endpoint == '/preview_mask' else 'preset')
    print('OK: /preview_mask і /auto_preset через HTTP')
finally:
    http.shutdown()
    http.server_close()
    worker.join()

# Маска зобов'язана обмежуватися кропом однієї вибраної людини.
ok, encoded = engine.cv2.imencode('.jpg', engine.cv2.cvtColor(image, engine.cv2.COLOR_RGB2BGR))
assert ok
jpeg = base64.b64encode(encoded.tobytes()).decode('ascii')
chosen = {'x': .15, 'y': .1, 'w': .35, 'h': .5}
assert not engine.preview_mask_reply({'jpeg': jpeg, 'faces': []})['ok']
assert not engine.preview_mask_reply({'jpeg': jpeg, 'faces': [chosen, chosen]})['ok']
masks = []
for neck in (False, True):
    data = engine.preview_mask_reply({'jpeg': jpeg, 'faces': [chosen], 'neck': neck})
    assert data['ok'], data
    raw = np.frombuffer(base64.b64decode(data['png']), dtype=np.uint8)
    rgba = engine.cv2.cvtColor(engine.cv2.imdecode(raw, engine.cv2.IMREAD_UNCHANGED), engine.cv2.COLOR_BGRA2RGBA)
    green = rgba[:, :, 1] == 200
    assert green.any()
    assert not green[:, 100:].any(), 'Маска вийшла за кроп вибраного обличчя'
    masks.append(green)
assert masks[1].sum() >= masks[0].sum()
print('OK: маска однієї людини, межі та перемикач шиї')
