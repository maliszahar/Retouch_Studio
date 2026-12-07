# Retouch Studio — локальний рушій пошуку облич + ретуш шкіри (1.0.0-beta)
# КРИТИЧНИЙ ФІКС 0.8.9: protocol_version = HTTP/1.1.
#   Сервер 0.8.x відповідав по HTTP/1.0 і закривав з'єднання після кожної
#   відповіді. Перша відповідь (наприклад /detect) проходила, а НАСТУПНИЙ
#   запит плагіна падав з «Network request failed»: мережевий стек UXP
#   перевикориставував уже закрите з'єднання. HTTP/1.1 + правильний
#   Content-Length (є у всіх відповідях) вирішує проблему.
# НОВЕ В 0.8.8: параметр strength (0..100) у /retouch-skin — повзунок «Сила»
#   у плагіні тепер керує чутливістю: 0 = лише явні дефекти (консервативно),
#   100 = агресивно. 35 = як у 0.8.7.
# РЕТУШ ДІЛЯНКАМИ (з 0.8.7+): плагін 0.9.5 надсилає МАЛЕНЬКИЙ КРОП навколо
#   вибраного обличчя (розмір повного документа не обмежує), faces нормовані
#   ДО КРОПУ. Рушій повертає ретушовану ділянку того ж розміру — плагін кладе
#   її на новий шар у правильну позицію (targetBounds).
# НОВЕ В 0.8.7: POST /retouch-skin — перша реальна ретуш.
#   Вхід: {width, height, pixels: base64 RGB, faces: [{x,y,w,h} normalized]}.
#   Якщо faces порожні — рушій сам знаходить обличчя ланцюжком /detect.
#   Алгоритм: у зонах облич/шиї -> маска шкіри (YCrCb), дефекти = темні плями
#   (L* нижче медіанного фільтра) і почервоніння (a* вище медіани) у межах шкіри,
#   фільтр за площею, розширення, cv2.inpaint (TELEA).
#   Вихід: {pixels: base64 RGB (того ж розміру), spots, faces_used, per_face}.
#   Плагін кладе результат на НОВИЙ шар; оригінальні шари не чіпаються.
# Замінює 0.8.5. GET /health, POST /detect (тіло text/plain з JSON всередині).
#
# ГОЛОВНЕ У 0.8.6 — СИЛЬНІ ОДИНОЧНІ РАМКИ БІЛЬШЕ НЕ ГИНУТЬ:
#   На реальному фото (дві жінки в 3/4 ракурсі) 0.8.5 показав лише 1 рамку:
#   жінок бачив тільки YuNet (0.86-0.93), а правило 0.8.5 вимагало 2 детектори.
#   Тепер: кластер приймається якщо
#     а) його підтвердили >= 2 різні детектори з впевненістю >= 0.55, АБО
#     б) один детектор дав впевненість >= 0.72 (з 1.0.0-beta; було 0.75 —
#        реальний профіль чоловіка 0.73 відсікався).
#   Рамка кластера = ОБВІДКА (union) найвпевненіших рамок (>= 0.55), а не
#   усереднення: усереднення дрібнило рамки і зрізало підборіддя/чоло.
#   Фінальний відступ: +2.5% ширини з боків, +8% висоти вгору, +4% вниз.
#   Дублікати всередині детектора зливаються (IoM >= 45%).
#
# Ракурси (з 0.8.3/0.8.4, зберігається): FaceLandmarker шукає фронтальні обличчя;
# профілі ловлять blaze-full-range і YuNet. У відповіді /detect: detector,
# attempts (усі спроби з голосами), faces.
#
# Виправлено баг 0.8.4: YuNet повертає float32, який ламав json.dumps
# (HTTP 500 «Object of type float32 is not JSON serializable») — тепер усі
# числа явно приводяться до float.
#
# Діагностика: /last_preview.bmp — точна копія зображення, яке рушій отримав
# від плагіна. /health показує розмір і хеш моделі. Тестовий шлях моделі:
# змінна середовища RS_MODEL_PATH.

import base64
import glob
import hashlib
import json
import math
import re
import tempfile
import os
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from model_lifecycle import MODELS as MODEL_RESOURCES

# numpy/cv2 потрібні для ретуші й детекції. Імпорт на старті: якщо бібліотеки
# не встановлені — сервер УСЕ ОДНО запуститься і /health покаже проблему
# (встановлюються через INSTALL_REQUIREMENTS.bat).
try:
    import numpy as np
    import cv2
except ImportError:
    np = None
    cv2 = None

HOST = os.environ.get("RS_HOST", "127.0.0.1")
PORT = int(os.environ.get("RS_PORT", "8765"))
if HOST not in ("127.0.0.1", "localhost"):
    raise ValueError("RS_HOST дозволяє лише loopback 127.0.0.1 / localhost")
MODEL_PATH = os.environ.get("RS_MODEL_PATH") or r"D:\model AI fotoshop\face_landmarker.task"
OFFICIAL_MODEL_SIZE = 3758596
ENGINE_DIR = os.path.dirname(os.path.abspath(__file__))
DUMP_PATH = os.path.join(ENGINE_DIR, "last_detect_preview.bmp")

FAKE_MODE = os.environ.get("RS_FAKE_FACES", "0") == "1"

landmarker = None
landmarker_last_used = 0.0    # час останнього використання моделі (для вивантаження при простої)
last_diag = {}

MODEL_IDLE_UNLOAD_SEC = 60   # persistent model caches close after 1 minute idle

# Пристрій для чіпа в панелі: GPU (назва картки через nvidia-smi) або CPU.
DEVICE_INFO = {"type": "cpu", "name": "CPU"}
DEVICE_READY = False


def detect_device():
    """Одноразова детекція відеокарти (nvidia-smi є на кожній машині з
    драйвером NVIDIA). Без GPU лишається CPU. Назва йде у /health → чіп."""
    global DEVICE_INFO, DEVICE_READY
    try:
        import subprocess
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        names = [ln.strip() for ln in (out.stdout or "").splitlines() if ln.strip()]
        if out.returncode == 0 and names:
            DEVICE_INFO = {"type": "gpu", "name": names[0]}
            log(f"Пристрій: GPU · {names[0]}")
        else:
            log("Пристрій: CPU (nvidia-smi не знайшов GPU)")
    except FileNotFoundError:
        log("Пристрій: CPU (nvidia-smi відсутній)")
    except Exception as e:
        log("Детекція пристрою не вдалась:", repr(e))
    finally:
        DEVICE_READY = True


LOG_PATH = os.path.join(ENGINE_DIR, "engine_log.txt")


def log(*args):
    """Друк у консоль + ДОДАТОК у engine_log.txt поруч із server.py.

    Файл переживає закриття чорного вікна: якщо рушій зупинився сам,
    причина завжди лишається в цьому файлі. """
    line = "[local-engine] " + " ".join(str(a) for a in args)
    print(line, flush=True)
    try:
        with open(LOG_PATH, "a", encoding="utf-8", errors="replace") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
    except Exception:
        pass


def _engine_alive():
    """Чи відповідає на порті інша, вже жива копія рушія."""
    try:
        import urllib.request
        with urllib.request.urlopen(f"http://{HOST}:{PORT}/health", timeout=2) as r:
            data = r.read(200)
        return (b'"ok": true' in data) or (b'"ok":true' in data)
    except Exception:
        return False


def _open_server(quiet=False):
    """Спробувати відкрити порт. Повертає (server|None, already_running)."""
    try:
        return BoundedHTTPServer((HOST, PORT), Handler), False
    except OSError as e:
        if _engine_alive():
            return None, True
        if not quiet:
            log(f"Порт {PORT} зараз не відкривається ({e!r}) — спробую ще раз за 2 с…")
        return None, False


def build_bmp_bytes(pixels, width, height):
    import struct
    row_bytes = width * 3
    stride = (row_bytes + 3) & ~3
    size = 54 + stride * height
    out = bytearray(size)
    struct.pack_into("<H", out, 0, 0x4D42)
    struct.pack_into("<I", out, 2, size)
    struct.pack_into("<I", out, 10, 54)
    struct.pack_into("<I", out, 14, 40)
    struct.pack_into("<i", out, 18, width)
    struct.pack_into("<i", out, 22, height)
    struct.pack_into("<H", out, 26, 1)
    struct.pack_into("<H", out, 28, 24)
    struct.pack_into("<I", out, 34, stride * height)
    struct.pack_into("<i", out, 38, 2835)
    struct.pack_into("<i", out, 42, 2835)
    for y in range(height):
        src_row = (height - 1 - y) * row_bytes
        dst_row = 54 + y * stride
        for x in range(width):
            s = src_row + x * 3
            d = dst_row + x * 3
            out[d] = pixels[s + 2]
            out[d + 1] = pixels[s + 1]
            out[d + 2] = pixels[s]
    return bytes(out)


_MODEL_INFO_CACHE = None   # 1.6.7: sha1 3,7 МБ моделі на КОЖНИЙ /health (панель питає кожні 4 с) — рахуємо ОДИН раз


def model_info():
    global _MODEL_INFO_CACHE
    if _MODEL_INFO_CACHE is not None:
        return _MODEL_INFO_CACHE
    try:
        size = os.path.getsize(MODEL_PATH)
        h = hashlib.sha1()
        with open(MODEL_PATH, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        _MODEL_INFO_CACHE = {"path": MODEL_PATH, "size": size, "sha1_8": h.hexdigest()[:8],
                "matches_official_size": size == OFFICIAL_MODEL_SIZE,
                "official_size": OFFICIAL_MODEL_SIZE}
        return _MODEL_INFO_CACHE
    except Exception as error:
        return {"path": MODEL_PATH, "error": str(error)}


def get_landmarker():
    global landmarker, landmarker_last_used
    if landmarker is not None:
        landmarker_last_used = time.time()
        return landmarker
    if not os.path.isfile(MODEL_PATH):
        raise RuntimeError(f"Модель не знайдено: {MODEL_PATH}")
    log(f"Завантажую модель: {MODEL_PATH} ({os.path.getsize(MODEL_PATH)} байт)")
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision as mp_vision
    options = mp_vision.FaceLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=MODEL_PATH),
        running_mode=mp_vision.RunningMode.IMAGE,
        num_faces=10,
        min_face_detection_confidence=0.2,
        min_face_presence_confidence=0.2,
        output_face_blendshapes=False,
        output_facial_transformation_matrixes=False,
    )
    landmarker = mp_vision.FaceLandmarker.create_from_options(options)
    landmarker_last_used = time.time()
    try:
        import mediapipe
        log("mediapipe версія:", getattr(mediapipe, "__version__", "невідома"))
    except Exception:
        pass
    log("FaceLandmarker готовий (IMAGE, num_faces=10, conf=0.2)")
    return landmarker


def model_idle_unloader():
    """60 s idle, checked every second. Never closes a model in active use."""
    while True:
        time.sleep(1)
        try:
            MODEL_RESOURCES.release_idle()
        except Exception as error:
            log("model_idle_unloader:", type(error).__name__)


SETTINGS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.json")


SETTINGS_LOCK = threading.Lock()
SETTING_SLIDERS = {"smoothingOut", "wrinklesOut", "blemishOut", "molesOut", "rednessOut", "dodgeOut",
                   "burnOut", "textureOut", "sharpOut", "eyesOut", "eyeGlowOut", "teethOut", "mattifyOut", "volumeOut", "chinOut"}
SETTING_ZONES = {"skinAllOn", "faceOn", "neckOn", "handsOn", "legsOn"}

def handle_settings(query, raw):
    with SETTINGS_LOCK:
        if query == "POST":
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("sliders", {}), dict) or not isinstance(data.get("zones", {}), dict):
                raise ValueError("Невірна структура налаштувань")
            for key, val in data.get("sliders", {}).items():
                if key not in SETTING_SLIDERS or type(val) not in (int, float) or not math.isfinite(val) or not 0 <= val <= 100:
                    raise ValueError("Невірне значення повзунка")
            if any(key not in SETTING_ZONES or type(val) is not bool for key, val in data.get("zones", {}).items()):
                raise ValueError("Невірне значення зони")
            if "mix" in data and (type(data["mix"]) not in (int, float) or not math.isfinite(data["mix"]) or not 0 <= data["mix"] <= 100):
                raise ValueError("Невірне значення mix")
            allowed = {"contract", "saved_at", "sliders", "zones", "mix"}
            data = {k:v for k,v in data.items() if k in allowed}
            fd, name = tempfile.mkstemp(prefix=".settings-", suffix=".json", dir=os.path.dirname(SETTINGS_PATH))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as out:
                    json.dump(data, out, ensure_ascii=False, allow_nan=False)
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(name, SETTINGS_PATH)
            finally:
                if os.path.exists(name):
                    os.unlink(name)
            return {"ok": True, "saved": True, "path": SETTINGS_PATH}
        if os.path.isfile(SETTINGS_PATH):
            try:
                with open(SETTINGS_PATH, encoding="utf-8") as source:
                    return {"ok": True, "settings": json.load(source)}
            except (OSError, ValueError):
                pass
        return {"ok": True, "settings": None}


def fnum(value):
    """float32/np-число -> звичайний float (інакше json.dumps падає)."""
    return float(value)


def raw_box(x, y, w, h, score=None):
    box = {
        "x": max(0.0, fnum(x)),
        "y": max(0.0, fnum(y)),
        "w": min(1.0, fnum(w)),
        "h": min(1.0, fnum(h)),
    }
    if score is not None:
        try:
            box["score"] = round(fnum(score), 4)
        except Exception:
            pass
    return box


def faces_from_landmarks(result):
    """Сирі рамки FaceLandmarker (без відступів — вони додаються один раз наприкінці)."""
    faces = []
    for landmarks in result.face_landmarks:
        xs = [p.x for p in landmarks]
        ys = [p.y for p in landmarks]
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        faces.append(raw_box(x0, y0, x1 - x0, y1 - y0))
    return faces


def to_mp_image(arr):
    import mediapipe as mp
    return mp.Image(image_format=mp.ImageFormat.SRGB, data=arr)


def detect_with_landmarker(arr):
    lm = get_landmarker()
    result = lm.detect(to_mp_image(arr))
    return faces_from_landmarks(result)


def detect_with_landmarker_mirrored(arr):
    import numpy as np
    mirrored = np.ascontiguousarray(arr[:, ::-1, :])
    lm = get_landmarker()
    result = lm.detect(to_mp_image(mirrored))
    faces = faces_from_landmarks(result)
    for f in faces:
        f["x"] = max(0.0, min(1.0, 1.0 - f["x"] - f["w"]))
    return faces


def find_model_file(pattern):
    candidates = sorted(glob.glob(os.path.join(ENGINE_DIR, pattern)))
    return candidates[0] if candidates else None


def detection_score(d):
    try:
        cats = getattr(d, "categories", None)
        if cats and len(cats):
            return fnum(cats[0].score)
    except Exception:
        pass
    try:
        return fnum(d.score[0])
    except Exception:
        pass
    return None


def detect_with_task_detector(arr, model_file):
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision as mp_vision
    opts = mp_vision.FaceDetectorOptions(
        base_options=mp_python.BaseOptions(model_asset_path=model_file),
        running_mode=mp_vision.RunningMode.IMAGE,
        min_detection_confidence=0.2,
    )
    global _MP_TASK_DET
    if _MP_TASK_DET is None:   # 1.6.7: створення детектора на КОЖНИЙ запит — кешуємо
        _MP_TASK_DET = mp_vision.FaceDetector.create_from_options(opts)
    res = _MP_TASK_DET.detect(to_mp_image(arr))
    faces = []
    for d in (res.detections or []):
        bb = d.bounding_box
        faces.append(raw_box(
            bb.origin_x / arr.shape[1],
            bb.origin_y / arr.shape[0],
            bb.width / arr.shape[1],
            bb.height / arr.shape[0],
            detection_score(d),
        ))
    return faces


def detect_with_legacy_solution(arr):
    from mediapipe.solutions.face_detection import FaceDetection
    faces = []
    with FaceDetection(model_selection=1, min_detection_confidence=0.2) as fd:
        res = fd.process(arr)
        for det in (res.detections or []):
            bb = det.location_data.relative_bounding_box
            score = None
            try:
                score = fnum(det.score[0])
            except Exception:
                pass
            faces.append(raw_box(bb.xmin, bb.ymin, bb.width, bb.height, score))
    return faces


def detect_with_yunet(arr):
    import cv2
    model_file = find_model_file("*yunet*.onnx")
    if not model_file:
        raise RuntimeError("yunet .onnx не знайдено поруч із server.py")
    global _YUNET_DET, _YUNET_SIZE
    want = (arr.shape[1], arr.shape[0])
    if _YUNET_DET is None or _YUNET_SIZE != want:   # 1.6.7: кеш; перестворення лише при зміні розміру
        _YUNET_DET = cv2.FaceDetectorYN.create(model_file, "", want, score_threshold=0.5)
        _YUNET_SIZE = want
    det = _YUNET_DET
    ok, faces_px = det.detect(cv2.cvtColor(arr, cv2.COLOR_RGB2BGR))
    faces = []
    for f in (faces_px if faces_px is not None else []):
        x, y, w, h = fnum(f[0]), fnum(f[1]), fnum(f[2]), fnum(f[3])
        score = None
        try:
            score = fnum(f[14]) if len(f) > 14 else None
        except Exception:
            pass
        faces.append(raw_box(x / arr.shape[1], y / arr.shape[0],
                             w / arr.shape[1], h / arr.shape[0], score))
    return faces


def downscale(arr, target_width=800):
    import numpy as np
    h, w = arr.shape[:2]
    if w <= target_width:
        return None
    from PIL import Image
    nh = int(h * target_width / w)
    small = Image.fromarray(arr).resize((target_width, nh), Image.BILINEAR)
    return np.asarray(small)


# ---------- Перехресна перевірка (нове у 0.8.5) ----------

def iom(a, b):
    """Перетин поділений на меншу площу (стабільний для рамок різного розміру)."""
    x0 = max(a["x"], b["x"])
    y0 = max(a["y"], b["y"])
    x1 = min(a["x"] + a["w"], b["x"] + b["w"])
    y1 = min(a["y"] + a["h"], b["y"] + b["h"])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    m = min(a["w"] * a["h"], b["w"] * b["h"])
    return inter / m if m > 0 else 0.0


def same_face(a, b, iom_thr=0.35, center_thr=0.75):
    """Це ОДНЕ й те саме лице? Перетин Є за умови, що центри рамок близько:
    blaze-full-range дає РОЗШИРЕНІ рамки, у які влазить і сусіднє лице —
    без перевірки центрів рамки двох людей зливались в одну гігантську.
    Порівнюємо з МЕНШОЮ рамкою: вона точніша (роздута не може "розтягнути"
    допустиму відстань центру)."""
    if iom(a, b) < iom_thr:
        return False
    acx, acy = a["x"] + a["w"] / 2, a["y"] + a["h"] / 2
    bcx, bcy = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
    aw, ah = min(a["w"], b["w"]), min(a["h"], b["h"])
    return abs(acx - bcx) <= center_thr * aw and abs(acy - bcy) <= center_thr * ah


def dedupe(faces, threshold=0.45):
    """Прибирає дублікати всередині одного детектора (landmarker любить дублювати)."""
    def better_first(item):
        s = item.get("score")
        return s if isinstance(s, float) else 0.0

    out = []
    for f in sorted(faces, key=better_first, reverse=True):
        if all(iom(f, g) < threshold for g in out):
            out.append(f)
    return out


def pad_final(box):
    """Єдиний фінальний відступ: боки +2.5%, вгору +8% (лоб/волосся), вниз +4%."""
    px = 0.025 * box["w"]
    top = 0.08 * box["h"]
    bot = 0.04 * box["h"]
    return raw_box(box["x"] - px, box["y"] - top, box["w"] + 2 * px, box["h"] + top + bot)


def eff_score(member):
    """Ефективна впевненість учасника кластера.
    Landmarker оцінок не дає, але майже не хибує (шифрує 478 точок) — псевдо-0.9.
    Справжні обличчя у blaze/yunet зазвичай >= 0.7; хибні спрацювання (руки,
    декор, тканина) — здебільшого < 0.4, хоча YuNet іноді дає їм 0.7+."""
    s = member["box"].get("score")
    if isinstance(s, float):
        return s
    if member["name"].startswith("landmarker"):
        return 0.9
    return 0.5


def envelope(members):
    """Обвідка (union) найвпевненіших рамок кластера — не усереднення:
    усереднення дрібнило рамки і зрізало чоло/підборіддя."""
    hs = [m for m in members if eff_score(m) >= 0.55]
    if not hs:
        hs = members
    x0 = min(m["box"]["x"] for m in hs)
    y0 = min(m["box"]["y"] for m in hs)
    x1 = max(m["box"]["x"] + m["box"]["w"] for m in hs)
    y1 = max(m["box"]["y"] + m["box"]["h"] for m in hs)
    return raw_box(x0, y0, x1 - x0, y1 - y0)


def cross_validate(candidates):
    """candidates: [(ім'я, [рамки], вага)]. Повертає (фінальні рамки, опис)."""
    clusters = []
    for name, faces, weight in candidates:
        for f in faces:
            placed = False
            for c in clusters:
                if any(same_face(f, m["box"]) for m in c["members"]):
                    c["members"].append({"name": name, "weight": weight, "box": f})
                    placed = True
                    break
            if not placed:
                clusters.append({"members": [{"name": name, "weight": weight, "box": f}]})

    for c in clusters:
        names = set(m["name"] for m in c["members"])
        c["names"] = names
        c["distinct"] = len(names)
        c["high"] = [m for m in c["members"] if eff_score(m) >= 0.55]
        c["high_distinct"] = len(set(m["name"] for m in c["high"]))
        c["weight_sum"] = sum(m["weight"] for m in c["members"])
        total = c["weight_sum"]
        c["avg"] = raw_box(
            sum(m["box"]["x"] * m["weight"] for m in c["members"]) / total,
            sum(m["box"]["y"] * m["weight"] for m in c["members"]) / total,
            sum(m["box"]["w"] * m["weight"] for m in c["members"]) / total,
            sum(m["box"]["h"] * m["weight"] for m in c["members"]) / total,
        )

    # Підтвердження (0.8.6, поріг одиночки знижено до 0.72 в 1.0.0-beta:
    # реальний профіль чоловіка дав 0.73 і відсікався):
    #  а) >= 2 РІЗНІ детектори з впевненістю >= 0.55 — золота стандарт;
    #  б) АБО один детектор з впевненістю >= 0.72 (хибні спрацювання на руках/
    #     сукні мали 0.31-0.72 — крайні випадки можливі, їх відсіває маска шкіри).
    for c in clusters:
        c["singles_ok"] = (c["high_distinct"] == 1
                           and max(eff_score(m) for m in c["high"]) >= 0.72)
        log("  кластер: " + ", ".join(
            f"{m['name']}={eff_score(m):.2f}" for m in c["members"])
            + f" | детекторів(високих): {c['high_distinct']}"
            + (" | ПРИЙНЯТО (крос)" if c["high_distinct"] >= 2 else "")
            + (" | ПРИЙНЯТО (сильна одиночна)" if c["singles_ok"] else ""))

    confirmed = [c for c in clusters if c["high_distinct"] >= 2]
    singles = [c for c in clusters if c["singles_ok"]]
    accepted = confirmed + singles
    # NMS між фінальними кластерами: роздута рамка blaze може утворити СВІЙ
    # кластер і "накрити" правильну рамку сусіда. Якщо фінальні рамки сильно
    # перекриваються (IoM >= 0.5) — лишаємо ту, що підтверджена краще
    # (більше різних детекторів; ніж вища найкраща впевненість).
    accepted.sort(key=lambda c: (c["high_distinct"],
                                 max((eff_score(m) for m in c["high"]), default=0.0)),
                  reverse=True)
    kept = []
    for c in accepted:
        bx = envelope(c["members"])
        if any(iom(bx, envelope(k["members"])) >= 0.5 for k in kept):
            log("  відкинуто перекриту рамку (перемога в іншого кластера)")
            continue
        kept.append(c)
    accepted = kept
    if accepted:
        final = [pad_final(envelope(c["members"])) for c in accepted]
        cross_names = sorted(set(n for c in confirmed for n in c["names"]))
        single_names = sorted(set(n for c in singles for n in c["names"]))
        parts = []
        if confirmed:
            parts.append("крос-валідація (" + " + ".join(cross_names) + ")")
        if singles:
            parts.append("сильні одиночні (" + " + ".join(single_names) + ")")
        return final, " + ".join(parts)

    # Ніяких перетинів між детекторами: або один детектор щось побачив, або всі
    # розійшлися. Тоді довіряємо найважчому детектору (landmarker найвищий),
    # але лише його рамки з достатньою впевненістю (якщо оцінки є).
    best_name, best_faces, _ = max(candidates, key=lambda c: c[2])
    strong = [f for f in best_faces if f.get("score") is None or f.get("score", 0) >= 0.5]
    if strong and len(strong) < len(best_faces):
        log(f"Фолбек: у «{best_name}» лишаю {len(strong)} з {len(best_faces)} рамок (відсік слабких оцінок)")
    final = [pad_final(f) for f in (strong or best_faces)]
    return final, f"{best_name} (без підтвердження іншими)"


def detect_faces(pixels, width, height):
    """Повертає (faces, detector_name, attempts, elapsed_ms)."""
    expected = width * height * 3
    if len(pixels) != expected:
        raise ValueError(f"Розмір даних не збігається: отримано {len(pixels)}, очікувалось {expected} ({width}×{height}×3)")

    if DEBUG_DUMP:
        try:
            bmp = build_bmp_bytes(pixels, width, height)
            with open(DUMP_PATH, "wb") as f:
                f.write(bmp)
            log(f"Діагностика (RS_DEBUG_DUMP=1): зображення збережено -> {DUMP_PATH} ({len(bmp)} байт, {width}×{height})")
        except Exception as dump_error:
            log("Діагностика: не вдалося зберегти дамп:", dump_error)

    if FAKE_MODE:
        log("FAKE MODE: повертаю тестову рамку (без mediapipe)")
        return [{"x": 0.3, "y": 0.2, "w": 0.4, "h": 0.4}], "fake", [{"name": "fake", "faces": 1}], 1

    import numpy as np
    arr = np.frombuffer(bytes(pixels), dtype=np.uint8).reshape((height, width, 3))
    log(f"Масив: shape={arr.shape}, mean={arr.mean():.1f}")

    attempts = []
    candidates = []  # (ім'я, рамки, вага)

    def run_collect(name, fn, weight, *args):
        t0 = time.time()
        try:
            faces = fn(*args)
            faces = dedupe(faces, 0.45)
            ms = int((time.time() - t0) * 1000)
            attempts.append({"name": name, "ok": True, "faces": len(faces), "ms": ms, "error": None})
            log(f"Спроба «{name}»: {len(faces)} облич за {ms} мс")
            if faces:
                candidates.append((name, faces, weight))
            return faces
        except Exception as error:
            ms = int((time.time() - t0) * 1000)
            attempts.append({"name": name, "ok": False, "faces": 0, "ms": ms, "error": str(error)})
            log(f"Спроба «{name}» не вдалась за {ms} мс: {error}")
            return None

    total_t0 = time.time()

    # 1) FaceLandmarker з вашої моделі (файл ТІЛЬКИ читається)
    full_model = find_model_file("blaze_face_full_range*.tflite")
    short_model = find_model_file("blaze_face_short_range*.tflite")

    run_collect("landmarker-ваша-модель", detect_with_landmarker, 1.2, arr)
    if full_model:
        run_collect("blaze-full-range", detect_with_task_detector, 1.0, arr, full_model)
    else:
        attempts.append({"name": "blaze-full-range", "ok": False, "faces": 0, "ms": 0,
                         "error": "файл blaze_face_full_range.tflite не покладено поруч із server.py"})
    if short_model:
        run_collect("blaze-short-range", detect_with_task_detector, 0.9, arr, short_model)
    try:
        from mediapipe.solutions.face_detection import FaceDetection  # noqa: F401
        run_collect("face_detection-вбудований", detect_with_legacy_solution, 0.9, arr)
    except Exception as import_error:
        attempts.append({"name": "face_detection-вбудований", "ok": False, "faces": 0, "ms": 0,
                         "error": f"недоступний: {import_error}"})
    try:
        import cv2  # noqa: F401
        run_collect("yunet-opencv", detect_with_yunet, 1.0, arr)
    except Exception as import_error:
        attempts.append({"name": "yunet-opencv", "ok": False, "faces": 0, "ms": 0,
                         "error": f"opencv не встановлений або модель відсутня ({import_error})"})

    # Рятувальні кроки, лише якщо НІХТО нічого не знайшов
    if not candidates:
        run_collect("landmarker-дзеркало", detect_with_landmarker_mirrored, 0.8, arr)
        if not candidates:
            small = downscale(arr)
            if small is not None:
                def detect_small(a):
                    return detect_with_landmarker(a)
                faces = run_collect("landmarker-800px", detect_small, 0.7, small)
                if faces:
                    # 1.6.7: координати landmarker ВЖЕ нормовані (0..1) і НЕ залежать
                    # від масштабу — попередній перерахунок /sw,/sh БУВ ПОМИЛКОЙ
                    # (рамки зменшувались і зсувались у лівий верхній кут).
                    pass

    if not candidates:
        return [], "жоден детектор не знайшов облич", attempts, int((time.time() - total_t0) * 1000)

    faces, detector_name = cross_validate(candidates)
    before_q = len(faces)
    faces = face_quality_filter(faces, arr)
    # Оцінка затемнення не визначає ні стать, ні вік: не видаємо здогад
    # за факт. Тип людини вибирається вручну в панелі.
    log(f"Фінал: {len(faces)} облич (з {before_q}; фальш-детекцій відсіяно: {before_q - len(faces)}) · {detector_name} · тип вручну")
    return faces, detector_name, attempts, int((time.time() - total_t0) * 1000)


def face_quality_filter(faces, arr):
    """Відсіює фальш-детекції на яскравих гладеньких плямах (лампа, софтбокс,
    вікно): «обличчя» має бути шкіряного тону І мати текстуру. Яскрава рівна
    пляма (mean>205, std<14) або ділянка майже без шкіри (ratio<0.08) —
    не людина. Пікселі прев'ю вже є тут (arr, RGB), тож це безкоштовно."""
    import numpy as np
    if not faces:
        return faces
    H, W = arr.shape[:2]
    kept = []
    for f in faces:
        try:
            x = max(0, int(float(f.get("x", 0)) * W))
            y = max(0, int(float(f.get("y", 0)) * H))
            w = int(float(f.get("w", 0)) * W)
            h = int(float(f.get("h", 0)) * H)
        except Exception:
            kept.append(f); continue
        if w < 8 or h < 8:
            kept.append(f); continue
        x2, y2 = min(W, x + w), min(H, y + h)
        roi = arr[max(0, y):y2, max(0, x):x2]
        if roi.size == 0:
            kept.append(f); continue
        r = roi[:, :, 0].astype(np.int16)
        g = roi[:, :, 1].astype(np.int16)
        b = roi[:, :, 2].astype(np.int16)
        skin_ratio = float(((r > 55) & (r > g) & ((r - b) > 10) & ((g - b) > -8) & ((r - g) < 90)).mean())
        mean = float(roi.mean())
        std = float(roi.std())
        fake = (mean > 205 and std < 14) or (skin_ratio < 0.08)
        if fake:
            log(f"Фільтр якості: рамка @({x},{y}) {w}×{h} — фальш (mean={mean:.0f}, std={std:.0f}, шкіра={skin_ratio:.2f})")
            continue
        kept.append(f)
    return kept


# ---------- Ретуш шкіри (нове у 0.8.7) ----------

def find_blemish_mask(roi, dark_thr=9.0, red_thr=10.0):
    """Маска дрібних дефектів у ROI: темні плями + почервоніння в межах шкіри.
    dark_thr/red_thr — чутливість (менше = агресивніше), керуються «Силою»."""
    import cv2
    import numpy as np
    lab = cv2.cvtColor(roi, cv2.COLOR_RGB2LAB)
    L = lab[:, :, 0].astype(np.float32)
    a = lab[:, :, 1].astype(np.float32)
    ycrcb = cv2.cvtColor(roi, cv2.COLOR_RGB2YCrCb)
    Y, Cr, Cb = (c.astype(np.float32) for c in cv2.split(ycrcb))
    skin = ((Cr >= 133) & (Cr <= 178) & (Cb >= 75) & (Cb <= 130) & (Y > 35)).astype(np.uint8)
    skin = cv2.morphologyEx(skin, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    skin = cv2.morphologyEx(skin, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    if int(skin.sum()) < 500:
        return np.zeros(roi.shape[:2], dtype=np.uint8)
    med = cv2.medianBlur(L.astype(np.uint8), 21).astype(np.float32)
    dark = L < (med - dark_thr)
    med_a = np.median(a[skin > 0])
    red = a > (med_a + red_thr)
    spots = ((dark | red) & (skin > 0)).astype(np.uint8) * 255
    n, labels, stats, _ = cv2.connectedComponentsWithStats(spots, 8)
    out = np.zeros_like(spots)
    roi_area = spots.shape[0] * spots.shape[1]
    min_area = max(6, int(roi_area * 0.000002))
    max_area = max(400, int(roi_area * 0.008))
    kept = 0
    for i in range(1, n):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if min_area <= area <= max_area:
            out[labels == i] = 255
            kept += 1
    log(f"  дефекти: кандидатів {n - 1}, пройшло фільтр {kept} (площа {min_area}..{max_area}px)")
    out = cv2.dilate(out, np.ones((3, 3), np.uint8))
    return out


def retouch_skin(pixels, width, height, faces_in, strength=35):
    """Повертає (rgb_bytes, spots_total, faces_used, per_face, detector).
    strength 0..100: 0 — консервативно (лише явні дефекти), 100 — агресивно."""
    st = 35 if strength is None else max(0, min(100, int(strength)))   # 1.6.7: 0 = справжній 0
    dark_thr = round(12 - 0.08 * st, 1)   # 35 -> 9.2, 100 -> 4, 0 -> 12
    red_thr = round(14 - 0.09 * st, 1)    # 35 -> 10.9, 100 -> 5, 0 -> 14
    log(f"Ретуш: strength={st} (dark_thr={dark_thr}, red_thr={red_thr})")
    import cv2
    import numpy as np
    expected = width * height * 3
    if len(pixels) != expected:
        raise ValueError(f"Розмір даних не збігається: {len(pixels)} замість {expected}")
    arr = np.frombuffer(bytes(pixels), dtype=np.uint8).reshape((height, width, 3))
    boxes = []
    for f in (faces_in or []):
        try:
            x, y, w, h = float(f["x"]), float(f["y"]), float(f["w"]), float(f["h"])
            if 0 <= x <= 1 and 0 <= y <= 1 and w > 0.01 and h > 0.01:
                boxes.append((x, y, w, h))
        except Exception:
            pass
    detector_used = "надані плагіном"
    if not boxes:
        faces, detector, attempts, _ = detect_faces(pixels, width, height)
        boxes = [(f["x"], f["y"], f["w"], f["h"]) for f in faces]
        detector_used = f"власний пошук ({detector})"
        log(f"Ретуш: власний пошук облич -> {len(boxes)} ({detector})")
    faces_used = len(boxes)
    blemish_mask = np.zeros((height, width), dtype=np.uint8)
    per_face = []
    for bi, (x, y, w, h) in enumerate(boxes):
        x0 = max(0, int((x - 0.30 * w) * width))
        x1 = min(width, int((x + w + 0.30 * w) * width))
        y0 = max(0, int((y - 0.20 * h) * height))
        y1 = min(height, int((y + h + 0.45 * h) * height))
        if x1 - x0 < 24 or y1 - y0 < 24:
            continue
        roi = arr[y0:y1, x0:x1]
        spots = find_blemish_mask(roi, dark_thr, red_thr)
        if spots.any():
            blemish_mask[y0:y1, x0:x1] = np.maximum(blemish_mask[y0:y1, x0:x1], spots)
        per_face.append({"face": bi + 1, "spots_px": int(spots.sum()) // 255, "roi": [x0, y0, x1, y1]})
        log(f"  обличчя {bi + 1}: ROI {x1 - x0}×{y1 - y0}, дефектних пікселів {int(spots.sum()) // 255}")
    n_comp, _ = cv2.connectedComponents((blemish_mask > 0).astype(np.uint8))
    spots_total = max(0, n_comp - 1)
    if spots_total:
        result = cv2.inpaint(arr, blemish_mask, 4, cv2.INPAINT_TELEA)
        log(f"Ретуш: inpaint {spots_total} дефектів (TELEA, r=4)")
    else:
        result = arr
        log("Ретуш: дефектів у межах шкіри не знайдено — повертаю копію без змін")
    return result.tobytes(), spots_total, faces_used, per_face, detector_used


# ---------- Ретуш шкіри v1.0.0-beta: багатоефектний конвеєр із шарами ----------
# КОЖЕН ефект повертається окремим RGBA-шаром (альфа = де змінено), щоб у
# Photoshop кожен повзунок керував opacity свого шару (див. main.js).
# moles=0 ЗА ЗАМОВЧУВАННЯМ → родинки ЗАЛИШАЮТЬСЯ (користувач сам вмикає їх прибирання).

ENGINE_VERSION = "2.0.37"
ENGINE_BUILD = "2.0.37"   # мітка збірки: панель звіряє її зі своєю (build-версія)
DEBUG_DUMP = os.environ.get("RS_DEBUG_DUMP", "") == "1"   # дамп фото на диск ТІЛЬКИ за явним дозволом
PIPELINE_LOCK = MODEL_RESOURCES.lock   # 1.6.7: ThreadingHTTPServer + спільні моделі → серіалізуємо важкі запити
_MP_TASK_DET = None                # кеш mediapipe task-детектора (створюється один раз)
_YUNET_DET = None                  # кеш YuNet (перестворюється тільки при зміні розміру)
_YUNET_SIZE = None


def release_cached_models():
    """Called only under the shared model lease, including before SAM/Sapiens."""
    global landmarker, landmarker_last_used, _MP_TASK_DET, _YUNET_DET, _YUNET_SIZE
    cached = (landmarker, _MP_TASK_DET, _YUNET_DET)
    landmarker = _MP_TASK_DET = _YUNET_DET = None
    _YUNET_SIZE = None
    landmarker_last_used = 0
    for model in cached:
        if model is not None and hasattr(model, "close"):
            try: model.close()
            except Exception as error: log("Model close:", type(error).__name__)
    if any(model is not None for model in cached):
        import gc
        del cached, model
        gc.collect()
        log("Моделі вивантажено: перемикання моделі або 60 с простою. Фото й маски збережено.")


MODEL_RESOURCES.register(release_cached_models)


EFFECT_DEFAULTS = {
    # Політика 1.6: усі ефекти = 0 за замовчуванням, крім Згладжування 35.
    # texture 90 — ЗАХИСТ порів (не ефект), лишається завжди.
    # Панель завжди шле параметри сама, це підстраховка.
    "smoothing": 35, "blemish": 0, "wrinkles": 0, "moles": 0,
    "redness": 0, "dodge": 0, "burn": 0, "texture": 90, "sharp": 0,
    "hair": 0, "eyes": 0,
    "eyeGlow": 0, "teeth": 0, "mattify": 0, "volume": 0, "chin": 0,
}


def _to_uint8(arr):
    return np.clip(arr, 0, 255).astype(np.uint8)


def _feather(alpha_bool, k=3):
    """Розтушувати бінарну маску (0/1) у м'який альфа-канал 0..255."""
    a = alpha_bool.astype(np.float32)
    if k > 0:
        a = cv2.GaussianBlur(a, (k * 2 + 1, k * 2 + 1), 0)
    return np.clip(a * 255, 0, 255).astype(np.uint8)


def _skin_mask(arr, box, kind):
    """Адаптивна маска шкіри (медіана Cr/Cb із центру обличчя / кропу)."""
    ycrcb = cv2.cvtColor(_to_uint8(arr), cv2.COLOR_RGB2YCrCb).astype(np.float32)
    Y, Cr, Cb = ycrcb[:, :, 0], ycrcb[:, :, 1], ycrcb[:, :, 2]
    h, w = arr.shape[:2]
    if kind == "zone" or box is None:
        sub = ycrcb[(Y > 25) & (Cr > 90) & (Cr < 160) & (Cb > 60) & (Cb < 150)]
        if sub.size:
            refCr, refCb = float(np.median(sub[:, 1])), float(np.median(sub[:, 2]))
        else:
            refCr, refCb = 145.0, 108.0
    else:
        x0 = int((box[0] + 0.15 * box[2]) * w); x1 = int((box[0] + 0.85 * box[2]) * w)
        y0 = int((box[1] + 0.15 * box[3]) * h); y1 = int((box[1] + 0.85 * box[3]) * h)
        sub = ycrcb[y0:y1, x0:x1]
        sub = sub[sub[:, :, 0] > 25]
        if sub.size:
            refCr, refCb = float(np.median(sub[:, 1])), float(np.median(sub[:, 2]))
        else:
            refCr, refCb = 145.0, 108.0
    tol = 18.0
    skin = ((np.abs(Cr - refCr) < tol) & (np.abs(Cb - refCb) < tol) & (Y > 25)).astype(np.uint8)
    if int(skin.sum()) < 300:
        skin = ((Cr >= 128) & (Cr <= 185) & (Cb >= 70) & (Cb <= 140) & (Y > 25)).astype(np.uint8)
    k = np.ones((5, 5), np.uint8)
    skin = cv2.morphologyEx(skin, cv2.MORPH_CLOSE, k)
    skin = cv2.morphologyEx(skin, cv2.MORPH_OPEN, k)
    return skin


def _lab(arr):
    lab = cv2.cvtColor(_to_uint8(arr), cv2.COLOR_RGB2LAB).astype(np.float32)
    return lab[:, :, 0], lab[:, :, 1], lab[:, :, 2]


def _area_filter(spots, min_abs, max_abs, min_rel, max_rel):
    n, labels, stats, _ = cv2.connectedComponentsWithStats(spots, 8)
    out = np.zeros_like(spots)
    area = spots.shape[0] * spots.shape[1]
    lo = max(min_abs, int(area * min_rel)); hi = max(max_abs, int(area * max_rel))
    for i in range(1, n):
        a = int(stats[i, cv2.CC_STAT_AREA])
        if lo <= a <= hi:
            out[labels == i] = 255
    out = cv2.dilate(out, np.ones((3, 3), np.uint8))
    return out


def _apply_smoothing(running, skin, smoothing, texture):
    if smoothing <= 0:
        return running, np.zeros(skin.shape, np.uint8)
    r = 2 + (smoothing / 100.0) * 18
    ksize = int(2 * math.ceil(r) + 1) | 1
    low = cv2.GaussianBlur(_to_uint8(running), (ksize, ksize), r).astype(np.float32)
    high = running - low
    out = low + high * (texture / 100.0)
    out = np.where(skin[..., None] > 0, out, running)
    diff = np.mean(np.abs(out - running), axis=2)
    # Захист текстури 90–95% робить зміну невеликою: поріг у 2 рівні
    # відкидав майже всі пікселі, особливо для профілю дитини й чоловіка.
    # Відсікаємо лише субпіксельний шум, не торкаючись ділянок поза маскою.
    alpha = ((skin > 0) & (diff > 0.25))
    return out, alpha.astype(np.uint8)


def _apply_blemish(running, skin, blemish):
    if blemish <= 0:
        return running, np.zeros(skin.shape, np.uint8)
    L, a, _ = _lab(running)
    medL = cv2.medianBlur(L.astype(np.uint8), 21).astype(np.float32)
    dark = L < (medL - (12 - 0.08 * blemish))
    medA = np.median(a[skin > 0]) if int(skin.sum()) else 0
    red = a > (medA + (14 - 0.09 * blemish))
    spots = ((dark | red) & (skin > 0)).astype(np.uint8) * 255
    mask = _area_filter(spots, 6, 600, 0.000002, 0.006)
    if not mask.any():
        return running, np.zeros(skin.shape, np.uint8)
    out = cv2.inpaint(_to_uint8(running), mask, 3, cv2.INPAINT_TELEA).astype(np.float32)
    return out, mask


def _apply_moles(running, skin, moles):
    if moles <= 0:
        return running, np.zeros(skin.shape, np.uint8)   # 0 → родинки ЗАЛИШАЮТЬСЯ
    L, a, _ = _lab(running)
    medL = cv2.medianBlur(L.astype(np.uint8), 21).astype(np.float32)
    dark = L < (medL - (10 - 0.05 * moles))
    medA = np.median(a[skin > 0]) if int(skin.sum()) else 0
    # Допуск на "не червоне" росте з силою: темні родинки мають підвищений a*,
    # тому при слабкій силі ловимо лише сіро-коричневі, при сильній — і темні.
    tol = 6 + 0.12 * moles
    notred = a < (medA + tol)
    spots = ((dark & notred & (skin > 0))).astype(np.uint8) * 255
    mask = _area_filter(spots, 40, 4000, 0.00002, 0.03)
    if not mask.any():
        return running, np.zeros(skin.shape, np.uint8)
    out = cv2.inpaint(_to_uint8(running), mask, 3, cv2.INPAINT_TELEA).astype(np.float32)
    return out, mask


def _apply_wrinkles(running, skin, wrinkles):
    if wrinkles <= 0:
        return running, np.zeros(skin.shape, np.uint8)
    L, _, _ = _lab(running)
    gx = cv2.Sobel(L, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(L, cv2.CV_32F, 0, 1, ksize=3)
    grad = np.sqrt(gx * gx + gy * gy)
    medL = cv2.medianBlur(L.astype(np.uint8), 15).astype(np.float32)
    lines = (grad > 6) & (L < medL - 4) & (skin > 0)
    if not lines.any():
        return running, np.zeros(skin.shape, np.uint8)
    r = 2 + (wrinkles / 100.0) * 10
    ksize = int(2 * math.ceil(r) + 1) | 1
    low = cv2.GaussianBlur(_to_uint8(running), (ksize, ksize), r).astype(np.float32)
    t = wrinkles / 100.0
    out = np.where(lines[..., None], running * (1 - t) + low * t, running)
    return out, lines.astype(np.uint8)


def _apply_redness(running, skin, redness):
    if redness <= 0:
        return running, np.zeros(skin.shape, np.uint8)
    L, a, b = _lab(running)
    medA = np.median(a[skin > 0]) if int(skin.sum()) else 0
    # Ціль — тільки ділянки ЧЕРВОНІШІ за медіану шкіри (щоки/ніс/прищі).
    # Рівномірно "знебарвлювати" все обличчя — неправильно.
    excess = a - medA
    t = np.clip(excess / 20.0, 0.0, 1.0) * (redness / 100.0) * 0.8
    t = t * (skin > 0)
    # 1.6.8 (огляд #2, п.2.4): a* у 8-біт LAB = 128 нейтраль; множення (1-t)
    # зсувало a НИЖЧЕ 128 → шкіра зеленіла. Тепер знімаємо ЛИШЕ надлишок
    # над медіаною: out_a = a - excess*t ≥ medA — зелений відтінок неможливий.
    out_a = a - excess * t
    out = cv2.cvtColor(_to_uint8(np.stack([L, out_a, b], 2)), cv2.COLOR_LAB2RGB).astype(np.float32)
    out = np.where(skin[..., None] > 0, out, running)
    alpha = (t > 0.03) & (skin > 0)
    return out, alpha.astype(np.uint8)


def _apply_dodge(running, skin, amount):
    if amount <= 0:
        return running, np.zeros(skin.shape, np.uint8)
    g = cv2.cvtColor(_to_uint8(running), cv2.COLOR_RGB2GRAY).astype(np.float32)
    medG = float(np.median(g[skin > 0])) if int(skin.sum()) else 128.0
    # Відносно тону ШКІРИ, а не абсолютних 128: темна шкіра не "спалюється",
    # світла не пересвічується. Підсвітлюємо тіні (тіні під очима, складки).
    lift = np.clip((medG - g) / 255.0, 0, 1) * (amount / 100.0) * 0.6
    out = running * (1 + lift[..., None])
    out = np.where(skin[..., None] > 0, out, running)
    delta = np.abs(out - running).mean(axis=2)
    alpha = ((skin > 0) & (delta > 1.0))   # тільки там, де це видно
    return out, alpha.astype(np.uint8)


def _apply_burn(running, skin, amount):
    if amount <= 0:
        return running, np.zeros(skin.shape, np.uint8)
    g = cv2.cvtColor(_to_uint8(running), cv2.COLOR_RGB2GRAY).astype(np.float32)
    medG = float(np.median(g[skin > 0])) if int(skin.sum()) else 128.0
    # Затемнюємо ЛИШЕ ділянки світліші за медіану шкіри (блиски лоба/носа/вилиць).
    drop = np.clip((g - medG) / 255.0, 0, 1) * (amount / 100.0) * 0.6
    out = running * (1 - drop[..., None])
    out = np.where(skin[..., None] > 0, out, running)
    delta = np.abs(out - running).mean(axis=2)
    alpha = ((skin > 0) & (delta > 1.0))   # тільки там, де це видно
    return out, alpha.astype(np.uint8)


def _apply_sharpen(running, skin, sharp):
    if sharp <= 0:
        return running, np.zeros(skin.shape, np.uint8)
    blur = cv2.GaussianBlur(_to_uint8(running), (0, 0), 1.5).astype(np.float32)
    high = running - blur
    out = running + high * (sharp / 100.0) * 0.8
    g = cv2.cvtColor(_to_uint8(running), cv2.COLOR_RGB2GRAY).astype(np.float32)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3); gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    edge = np.sqrt(gx * gx + gy * gy) > 12
    # Різкість — для рис (очі/губи/брови): беремо краї ПОВЗ шкіри (розширену),
    # щоб тканина/прикраси поза обличчям не чіпались.
    skin_wide = cv2.dilate(skin, np.ones((31, 31), np.uint8))
    alpha = edge & (skin_wide > 0)
    return out, alpha.astype(np.uint8)


def _layer_bytes(rgb_float, alpha_bool, feather=3):
    rgba = np.dstack([_to_uint8(rgb_float), _feather(alpha_bool, feather)])
    return base64.b64encode(rgba.tobytes()).decode("ascii")


def _face_zones(box):
    """Точні зони очей/рота з ПРОПОРЦІЙ рамки обличчя (стабільно для будь-
    якого ракурсу і без лендмарків): (cx, cy, rx, ry) у частках кадру."""
    bx, by, bw, bh = box
    return {
        "eyeL":  (bx + 0.30 * bw, by + 0.42 * bh, 0.105 * bw, 0.075 * bh),
        "eyeR":  (bx + 0.70 * bw, by + 0.42 * bh, 0.105 * bw, 0.075 * bh),
        "mouth": (bx + 0.50 * bw, by + 0.78 * bh, 0.17 * bw, 0.095 * bh),
    }


def _ellipse_mask(shape, cx, cy, rx, ry, feather=7):
    """М'який еліпс (float 0..1) для зони очей/рота."""
    h, w = shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    d = ((xx - cx * w) / max(rx * w, 1.0)) ** 2 + ((yy - cy * h) / max(ry * h, 1.0)) ** 2
    m = (d <= 1.0).astype(np.float32)
    if feather:
        k = feather * 2 + 1
        m = cv2.GaussianBlur(m, (k, k), 0)
    return m


def _apply_eyeglow(running, skin, amount, box):
    """ОЧІ · ВИРАЗНІСТЬ + СУДИНИ (як Eye Brilliance + Eye Vessels у пакеті):
    1) підсвітка райдужки (dodge середніх тонів в еліпсі ока);
    2) білки: прибираємо червоні судини — знижуємо a* у червонуватих
       пікселях білків (світлих), форму й решту кольору не чіпаємо."""
    if amount <= 0 or box is None:
        return running, np.zeros(skin.shape, np.uint8)
    k = amount / 100.0
    zones = _face_zones(box)
    out = running.copy()
    alpha = np.zeros(skin.shape, np.uint8)
    L, a, b = _lab(running)
    for key in ("eyeL", "eyeR"):
        cx, cy, rx, ry = zones[key]
        ell = _ellipse_mask(skin.shape, cx, cy, rx, ry) > 0.35
        zone = ell   # 1.6.8 (п.2.4): БЕЗ вимоги шкіри — білки/райдужка не шкіра,
                     # інакше судини ніколи не потрапляли в шар
        if not zone.any():
            continue
        a0 = a.copy()
        # 1) підсвітка райдужки: середні тони (не білок, не зіниця)
        iris = zone & (L > 45) & (L < 190)
        lift = k * 14.0 * (1.0 - np.abs(L - 120) / 120.0)
        gl = np.clip(L + lift * iris, 0, 255)
        # 2) білки: світлі пікселі; судини = червоніші за медіану білка
        whites = zone & (L > 165)
        if int(whites.sum()) > 30:
            medA_w = float(np.median(a[whites]))
            vessel = whites & (a > medA_w + 5.0)
            av = np.clip(a - k * (a - medA_w - 5.0) * (vessel > 0), medA_w - 2, 255)
            a = np.where(vessel, av, a)
        # 3) альфа = і яскравісна зміна (райдужка), і зміна a (судини)
        changed = ((np.abs(gl - L) > 1.2) | (np.abs(a - a0) > 1.0)) & zone
        alpha = np.maximum(alpha, changed.astype(np.uint8))
        L = gl
    if not alpha.any():
        return running, alpha
    out = cv2.cvtColor(_to_uint8(np.stack([L, a, b], 2)), cv2.COLOR_LAB2RGB).astype(np.float32)
    out = np.where((alpha > 0)[..., None], out, running)
    return out, alpha


def _apply_teeth(running, skin, amount, box):
    """БІЛІ ЗУБИ (White Teeth): у зоні рота знаходимо зуби = світлі й
    малосатураційні пікселі; додаємо яскравості і знімаємо жовтизну (b*).
    Губи/рот темні й червоні — у маску не потрапляють."""
    if amount <= 0 or box is None:
        return running, np.zeros(skin.shape, np.uint8)
    k = amount / 100.0
    cx, cy, rx, ry = _face_zones(box)["mouth"]
    zone = _ellipse_mask(skin.shape, cx, cy, rx, ry) > 0.35   # зуби — НЕ шкіра, маску шкіри не вимагаємо
    if not zone.any():
        return running, np.zeros(skin.shape, np.uint8)
    L, a, b = _lab(running)
    medL = float(np.median(L[zone]))
    medA = float(np.median(a[zone]))
    medB = float(np.median(b[zone]))
    teeth = zone & (L > medL + 6.0) & (a < medA + 4.0) & (b < medB + 6.0)
    if int(teeth.sum()) < 40:
        return running, np.zeros(skin.shape, np.uint8)
    Ln = np.clip(L + k * 16.0 * (teeth > 0), 0, 255)
    bn = np.clip(b - k * 7.0 * (teeth > 0), 0, 255)
    out = cv2.cvtColor(_to_uint8(np.stack([Ln, a, bn], 2)), cv2.COLOR_LAB2RGB).astype(np.float32)
    out = np.where(zone[..., None], out, running)
    alpha = (teeth & (np.abs(out - running).mean(axis=2) > 1.0)).astype(np.uint8)
    return out, alpha


def _apply_mattify(running, skin, amount):
    """БЛИСК ШКІРИ (Mattifier): жирний блиск лоба/носа/вилиць = ділянки
    шкіри помітно світліші за локальну медіану. Тягнемо яскравість вниз
    ДО медіани+запас (не темніше), трохи знімаємо сатурацію блиску."""
    if amount <= 0:
        return running, np.zeros(skin.shape, np.uint8)
    k = amount / 100.0
    L, a, _ = _lab(running)
    medL = cv2.medianBlur(L.astype(np.uint8), 31).astype(np.float32)
    hot = (L > medL + 10.0) & (skin > 0)
    if not hot.any():
        return running, np.zeros(skin.shape, np.uint8)
    target = medL + 10.0
    Ln = np.where(hot, target + (L - target) * (1.0 - k * 0.85), L)
    out = cv2.cvtColor(_to_uint8(np.stack([Ln, a, a * 0 + _lab(running)[2]], 2)), cv2.COLOR_LAB2RGB).astype(np.float32)
    out = np.where(skin[..., None] > 0, out, running)
    alpha = (hot & (np.abs(out - running).mean(axis=2) > 1.5)).astype(np.uint8)
    return out, alpha


def _apply_volume(running, skin, amount, box):
    """КОНТУР · ОБ'ЄМ (Portrait Volumes): м'який dodge&burn по зонах
    обличчя — вилички СВІТЛІШІ, під виличками і вздовж щелепи ТЕМНІШІ.
    «Скули тягнути» без мікс-кісті; все в межах шкіри, альфа м'яка."""
    if amount <= 0 or box is None:
        return running, np.zeros(skin.shape, np.uint8)
    k = amount / 100.0
    bx, by, bw, bh = box
    h, w = skin.shape[:2]
    dodge = _ellipse_mask((h, w), bx + 0.27 * bw, by + 0.44 * bh, 0.15 * bw, 0.11 * bh, feather=15) \
          + _ellipse_mask((h, w), bx + 0.73 * bw, by + 0.44 * bh, 0.15 * bw, 0.11 * bh, feather=15)
    burn = _ellipse_mask((h, w), bx + 0.27 * bw, by + 0.62 * bh, 0.12 * bw, 0.09 * bh, feather=15) \
         + _ellipse_mask((h, w), bx + 0.73 * bw, by + 0.62 * bh, 0.12 * bw, 0.09 * bh, feather=15) \
         + _ellipse_mask((h, w), bx + 0.50 * bw, by + 0.94 * bh, 0.24 * bw, 0.10 * bh, feather=15)
    dodge = np.clip(dodge, 0, 1) * (skin > 0)
    burn = np.clip(burn, 0, 1) * (skin > 0)
    g = cv2.cvtColor(_to_uint8(running), cv2.COLOR_RGB2GRAY).astype(np.float32)
    lift = dodge * k * 0.16
    drop = burn * k * 0.14
    out = running * (1 + lift[..., None]) * (1 - drop[..., None])
    out = np.where(skin[..., None] > 0, out, running)
    alpha = (((dodge > 0.05) | (burn > 0.05)) & (skin > 0)).astype(np.uint8)
    return out, alpha


def _apply_chin(running, skin, amount, box):
    """ПІДБОРІДДЯ · легка ДЕФОРМАЦІЯ: підвіщаємо підборіддя (remap вгору)
    з гладким спаданням — до ~1.8% висоти обличчя при 100%. Зона: нижня
    частина обличчя + смуга під підборіддям (спереду і в профіль)."""
    if amount <= 0 or box is None:
        return running, np.zeros(skin.shape, np.uint8)
    h, w = running.shape[:2]
    bx, by, bw, bh = box
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    # поле спадання: максимум у центрі підборіддя, нуль на краях зони.
    # УВАГА: box — частки кадру, сітка — ПІКСЕЛИ, тому центри/радіуси
    # обов'язково множимо на розміри кадру.
    cx_px = (bx + 0.5 * bw) * w
    cy_px = (by + 0.92 * bh) * h
    rx_px = max(6.0, 0.30 * bw * w)
    ry_px = max(6.0, 0.22 * bh * h)
    fx = 1.0 - np.clip(np.abs(xx - cx_px) / rx_px, 0, 1)
    fy = 1.0 - np.clip(np.abs(yy - cy_px) / ry_px, 0, 1)
    falloff = np.clip(fx * fy, 0, 1) ** 1.5
    shift = (amount / 100.0) * 0.018 * bh * h   # у пікселях кадру
    map_y = yy + falloff * shift                # беремо сірник зНИЗУ → контент їде ВГОРУ
    out = cv2.remap(_to_uint8(running), xx, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT).astype(np.float32)
    zone = falloff > 0.04   # уся зона спадання (борода/шея під підборіддям теж беруть участь)
    alpha = (zone & (np.abs(out - running).mean(axis=2) > 0.8)).astype(np.uint8)
    return out, alpha


def _apply_eyes(running, skin, amount, box=None):
    """ТІНІ ПІД ОЧАМИ (нове у 1.5.0): підсвітка темних кіл під очами.
    Зони під очами беруться з пропорцій рамки обличчя (без лендмарків —
    стабільно для будь-якого ракурсу): два еліпси під очима. Яскравіша
    ціль: тіньові пікселі (нижчі за локальну медіану) підтягуються до
    медіани навколишньої шкіри. amount 0..100 (дефолт 0 = вимкнено)."""
    if amount <= 0:
        return running, np.zeros(skin.shape, np.uint8)
    h, w = skin.shape[:2]
    zone = np.zeros((h, w), dtype=np.uint8)
    if box is not None:
        bx, by, bw, bh = box
        ey0, ey1 = by + 0.42 * bh, by + 0.60 * bh      # смуга під очима
        lx0, lx1 = bx + 0.06 * bw, bx + 0.34 * bw      # ліве око
        rx0, rx1 = bx + 0.66 * bw, bx + 0.94 * bw      # праве око
        for (px0, px1) in ((lx0, lx1), (rx0, rx1)):
            a0, a1 = max(0, int(px0 * w)), min(w, int(px1 * w))
            b0, b1 = max(0, int(ey0 * h)), min(h, int(ey1 * h))
            if a1 - a0 > 4 and b1 - b0 > 4:
                zone[b0:b1, a0:a1] = 255
    else:
        return running, np.zeros(skin.shape, np.uint8)   # зони можливі лише для обличчя
    zone = (zone > 0) & (skin > 0)
    if not zone.any():
        return running, np.zeros(skin.shape, np.uint8)
    L, _, _ = _lab(running)
    medL = cv2.medianBlur(L.astype(np.uint8), 15).astype(np.float32)
    dark = (L < medL - 3.0) & zone
    if not dark.any():
        return running, np.zeros(skin.shape, np.uint8)
    lift = np.clip((medL - L) / 255.0, 0, 1) * (amount / 100.0) * 0.9
    out = running * (1 + lift[..., None] * (dark[..., None] > 0))
    out = np.where(zone[..., None] > 0, out, running)
    alpha = (dark & (np.abs(out - running).mean(axis=2) > 1.0))
    return out, alpha.astype(np.uint8)


def _beard_score(running, box):
    """Оцінка «бороди/щетини»: порівнюємо яскравість нижньої третини обличчя
    з яскравістю верху (еталон шкіри). Щетина = помітно темніші пікселі в
    нижній третині. >0.22 → ймовірно чоловік. Не залежить від маски шкіри
    (борода в неї не потрапляє — тому попередня версія завжди давала 0)."""
    h, w = running.shape[:2]
    bx, by, bw, bh = box
    ux0, ux1 = max(0, int((bx + 0.25 * bw) * w)), min(w, int((bx + 0.75 * bw) * w))
    uy0, uy1 = max(0, int((by + 0.15 * bh) * h)), min(h, int((by + 0.45 * bh) * h))
    if ux1 - ux0 < 8 or uy1 - uy0 < 8:
        return 0.0
    L, a, _ = _lab(running)
    refL = float(np.median(L[uy0:uy1, ux0:ux1]))
    if refL < 20:
        return 0.0   # обличчя майже чорне — оцінка неможлива
    lx0, lx1 = max(0, int((bx + 0.10 * bw) * w)), min(w, int((bx + 0.90 * bw) * w))
    # 1.6.8 (п.2.6): 0.62..0.92 bh — не зачіпаємо тінь ПІД підборіддям (була
    # хибна «борода» у жінок у темному ключі) і губи.
    ly0, ly1 = max(0, int((by + 0.62 * bh) * h)), min(h, int((by + 0.92 * bh) * h))
    if lx1 - lx0 < 8 or ly1 - ly0 < 8:
        return 0.0
    low = L[ly0:ly1, lx0:lx1]
    return float((low < refL * 0.72).mean())


def _beard_protect(alpha, box, feather_k=25):
    """ЗАНУЛЮє альфу ефекту в зоні щетини/бороди (нижні 42% обличчя):
    згладжування/плями/зморшки НЕ розмивають щетину. Гаусове розмиття
    маски дає м'який перехід по краю зони."""
    h, w = alpha.shape[:2]
    bx, by, bw, bh = box
    prot = np.zeros((h, w), dtype=np.float32)
    px0, px1 = max(0, int((bx + 0.08 * bw) * w)), min(w, int((bx + 0.92 * bw) * w))
    py0, py1 = max(0, int((by + 0.58 * bh) * h)), min(h, int((by + 1.06 * bh) * h))
    if px1 - px0 > 4 and py1 - py0 > 4:
        prot[py0:py1, px0:px1] = 1.0
        prot = cv2.GaussianBlur(prot, (feather_k * 2 + 1, feather_k * 2 + 1), 0)
    return alpha.astype(np.float32) * (1.0 - prot)


def retouch_pipeline(pixels, width, height, faces_in, params, skin_ref=None, person_token=None, subject="auto"):
    p = {}
    for k in EFFECT_DEFAULTS:
        try:
            p[k] = max(0, min(100, float(params.get(k, EFFECT_DEFAULTS[k]))))
        except Exception:
            p[k] = EFFECT_DEFAULTS[k]
    expected = width * height * 3
    if len(pixels) != expected:
        raise ValueError(f"Розмір даних не збігається: {len(pixels)} замість {expected}")
    arr = np.frombuffer(bytes(pixels), dtype=np.uint8).reshape((height, width, 3)).astype(np.float32)
    box = None; kind = "face"
    for f in (faces_in or []):
        try:
            x, y, w, h = float(f["x"]), float(f["y"]), float(f["w"]), float(f["h"])
            if 0 <= x <= 1 and 0 <= y <= 1 and w > 0.01 and h > 0.01:
                box = (x, y, w, h); kind = f.get("kind", "face"); break
        except Exception:
            pass
    skin = _skin_mask(arr, box, kind)
    new_skin_ref = skin_ref
    if skin.any():
        ycrcb = cv2.cvtColor(_to_uint8(arr), cv2.COLOR_RGB2YCrCb).astype(np.float32)
        m = skin > 0
        if m.any():
            new_skin_ref = {"Cr": round(float(np.median(ycrcb[:, :, 1][m]))),
                            "Cb": round(float(np.median(ycrcb[:, :, 2][m])))}
    base = arr.copy()
    # ---------- ПРОФІЛЬ ХТО НА ФОТО (нове у 1.5.0) ----------
    # Авто: оцінюємо бороду/щетину на пікселях. Чоловік: щетину НЕ розмивати
    # (захищена зона), зморшки пом'якшити наполовину але ЗАЛИШИТИ. Дитина:
    # зморшок/dodge&burn немає, прищі й тон сильніше, текстуру берегти.
    guess = None
    if box is not None and kind == "face" and skin.any():
        bs = _beard_score(base, box)
        if bs > 0.22:
            guess = {"subject": "man", "beard": round(bs, 2)}
    if subject == "auto" and guess:
        subject_eff = guess["subject"]
        log(f"ПРОФІЛЬ: авто → {subject_eff} (борода/щетина {guess['beard']:.0%})")
    elif subject == "auto":
        subject_eff = "woman"
        log("ПРОФІЛЬ: авто → woman (щетину не виявлено)")
    else:
        subject_eff = subject
        log(f"ПРОФІЛЬ: задано вручну → {subject_eff}")
    if subject_eff == "man":
        p["wrinkles"] = p["wrinkles"] * 0.5      # менші, але ЛИШАЮТЬСЯ
        p["smoothing"] = p["smoothing"] * 0.85
        p["texture"] = max(p["texture"], 92.0)
        log("ПРОФІЛЬ man: зморшки ×0.5 (лишаються), згладжування ×0.85, текстура ≥92, щетина захищена")
    elif subject_eff == "child":
        p["wrinkles"] = 0.0                       # у дітей зморшок немає
        p["dodge"] = 0.0; p["burn"] = 0.0
        p["blemish"] = min(100.0, p["blemish"] * 1.25)
        p["redness"] = min(100.0, p["redness"] * 1.15)
        p["eyes"] = p["eyes"] * 0.7
        p["texture"] = max(p["texture"], 95.0)
        p["smoothing"] = p["smoothing"] * 0.9
        log("ПРОФІЛЬ child: без зморшок і dodge/burn, прищі ×1.25, тон ×1.15, текстура ≥95")
    else:
        log("ПРОФІЛЬ woman: повна сила ефектів, тіні під очами активні")
    layers = []
    spots_total = 0

    def step(eid, out, alpha):
        """Шар ефекту: ПІКСЕЛІ = оригінал + ТІЛЬКИ цей ефект; альфа = де змінено.
        Обрізаємо до bounding box альфи — економимо трафік і пам'ять UXP.
        Усі шари в режимі normal (вміст уже скомпонований), opacity керує силою."""
        m = alpha > 0
        if not bool(m.any()):
            return
        ys, xs = np.where(m)
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        layers.append({
            "id": eid, "blend": "normal",
            "left": x0, "top": y0,
            "width": x1 - x0, "height": y1 - y0,
            "pixels": _layer_bytes(out[y0:y1, x0:x1], alpha[y0:y1, x0:x1]),
        })

    # КОЖЕН ефект рахується від ОРИГІНАЛУ: шар містить лише свій ефект, тож
    # повзунки (opacity шарів) працюють незалежно один від одного.
    # ПОРЯДОК ШАРІВ = професійний порядок ретуші: очистка → тон (частотне
    # розділення) → тіні під очима → зморшки → світло (dodge/burn) → тон шкіри
    # → різкість ОСТАННЯ (джерела: tryretouchlab.com, clippingexpertasia.com).
    # Порядок у стосу Photoshop знизу-вгору = зворотний виклику step().
    protect_beard = (subject_eff == "man" and box is not None and kind == "face")
    if protect_beard:
        log("ПРОФІЛЬ man: зона щетини захищена від згладжування/плям/зморшок")
    o, a = _apply_chin(base, skin, p["chin"], box); step("chin", o, a)
    o, a = _apply_sharpen(base, skin, p["sharp"]); step("sharpen", o, a)
    o, a = _apply_redness(base, skin, p["redness"]); step("redness", o, a)
    o, a = _apply_burn(base, skin, p["burn"]); step("burn", o, a)
    o, a = _apply_dodge(base, skin, p["dodge"]); step("dodge", o, a)
    o, a = _apply_volume(base, skin, p["volume"], box); step("volume", o, a)
    o, a = _apply_wrinkles(base, skin, p["wrinkles"])
    if protect_beard: a = _beard_protect(a, box)
    step("wrinkles", o, a)
    o, a = _apply_eyes(base, skin, p["eyes"], box); step("eyes", o, a)
    o, a = _apply_eyeglow(base, skin, p["eyeGlow"], box); step("eyeGlow", o, a)
    o, a = _apply_teeth(base, skin, p["teeth"], box); step("teeth", o, a)
    o, a = _apply_blemish(base, skin, p["blemish"])
    if protect_beard: a = _beard_protect(a, box)
    if a.any(): spots_total += int(cv2.connectedComponents((a > 0).astype(np.uint8))[0] - 1)
    step("blemish", o, a)
    o, a = _apply_mattify(base, skin, p["mattify"]); step("mattify", o, a)
    o, a = _apply_smoothing(base, skin, p["smoothing"], p["texture"])
    if protect_beard: a = _beard_protect(a, box)
    step("smoothing", o, a)
    o, a = _apply_moles(base, skin, p["moles"])
    if a.any(): spots_total += int(cv2.connectedComponents((a > 0).astype(np.uint8))[0] - 1)
    step("moles", o, a)
    step("hair", base, np.zeros(skin.shape, np.uint8))  # заглушка (допилюємо): порожня альфа → не потрапить у відповідь
    return layers, spots_total, new_skin_ref, {"subject": subject_eff, "beard": (guess or {}).get("beard")}


def auto_preset_reply(data):
    """АВТО-ПРЕСЕТ під кадр (як у референсі «Авто: підбирати пресет під кадр»):
    темність фону (середня яскравість прев'ю) + площі/висоти обличчя
    (нормалізовані w*h, h, y) → ближній/середній/дальній план і темний ключ.

    2.0.35: «дальній план» = у кадрі є верх голови і пальці ніг (повної
    постать). Такий кадр майже завжди має маленьке обличчя, що стоїть
    блиску до верху кадру і не сягає нижче середини — це саме та
    ознака, яку розвідка робить з нормалізованих рамок обличчя."""
    import base64
    depth = "medium"
    try:
        area = 0.0
        height = 0.0
        top = 1.0
        for f in (data.get("faces") or []):
            w = float(f.get("w") or f.get("width") or 0)
            h = float(f.get("h") or f.get("height") or 0)
            y = float(f.get("y") if f.get("y") is not None else (f.get("top") or 0))
            area = max(area, w * h)
            height = max(height, h)
            top = min(top, y)
        if area >= 0.10 or height >= 0.35:
            depth = "close"
        elif height >= 0.18:
            depth = "medium"
        elif top < 0.40 and top + height <= 0.60:
            # Обличчя маленьке й ближче до верху кадру, а не перекриває
            # середину — верх голови в кадрі, тіло й пальці ніг нижче.
            depth = "far"
        elif area >= 0.035:
            depth = "medium"
        else:
            depth = "far"
    except Exception:
        pass
    dark = None
    try:
        buf = base64.b64decode(data.get("jpeg") or "")
        if buf and np is not None and cv2 is not None:
            arr = np.frombuffer(buf, dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
            if img is not None:
                if max(img.shape[0], img.shape[1]) > 12000:   # 1.6.8 (п.1.2): jpeg-бомба
                    raise ValueError("зображення завелике")
                h0, w0 = img.shape[:2]
                small = cv2.resize(img, (160, max(1, int(160 * h0 / max(1, w0)))))
                dark = float(small.mean()) < 78.0
    except Exception:
        dark = None
    labels = {"close": "Ближній план", "medium": "Середній план", "far": "Дальній план"}
    if dark is None:
        preset = depth
        return {"ok": True, "preset": preset, "label": labels[depth],
                "reason": "яскравість кадру невідома — стандартний пресет"}
    preset = ("dark-" if dark else "") + depth
    reason = ("темний фон" if dark else "світлий фон") + {
        "close": " · обличчя крупним планом",
        "medium": " · середній план",
        "far": " · дальній план",
    }[depth]
    if dark:
        labels = {"close": "Темний ключ · ближній план", "medium": "Темний ключ · середній план",
                  "far": "Темний ключ · дальній план"}
    return {"ok": True, "preset": preset, "label": labels[depth], "reason": reason}


def mask_pixels_reply(payload):
    """Лише alpha з PNG маски: [u32 width][u32 height][width*height bytes].

    Колірне зелене overlay не читаємо. Фото не передається і не пишеться на диск:
    плагін бере справжні пікселі документа через Photoshop Imaging API.
    """
    if np is None or cv2 is None:
        raise ValueError("Для читання маски потрібні numpy та OpenCV у середовищі рушія")
    width, height = int(payload["width"]), int(payload["height"])
    if width < 1 or height < 1 or width * height > 40_000_000:
        raise ValueError("Маска перевищує ліміт 40 Мп")
    raw = base64.b64decode(payload["mask"], validate=True)
    if len(raw) < 33 or raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[12:16] != b"IHDR":
        raise ValueError("Очікується PNG маски")
    if struct.unpack(">II", raw[16:24]) != (width, height):
        raise ValueError("Розмір PNG не відповідає масці вибраної людини")
    mask = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE)
    if mask is None or mask.shape != (height, width) or not mask.any():
        raise ValueError("Маска порожня або пошкоджена")
    return struct.pack("<II", width, height) + mask.tobytes()


class BoundedHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, *args, **kwargs):
        self.slots = threading.BoundedSemaphore(16)
        super().__init__(*args, **kwargs)
    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.slots.release()
            raise
    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


class Handler(BaseHTTPRequestHandler):
    server_version = "RetouchStudioLocalEngine/2.0.35"
    # HTTP/1.1 із keep-alive: без цього другий запит підряд від UXP fetch
    # падає з «Network request failed» (з'єднання вже закрито сервером).
    protocol_version = "HTTP/1.1"

    timeout = 30   # 1.6.8 (п.1.2): обірваний запит не тримає сокет (і обчислення) вічно

    def _security_check(self):
        # 1.6.8 (п.1.2): Host-allowlist (захист від DNS rebinding) + відсіч
        # браузерних запитів (CSRF через no-cors: CORS-фільтр не блокує SEND).
        # UXP-панель не шле Origin/Sec-Fetch-* — її це не зачіпає.
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in ("localhost:8765", "127.0.0.1:8765", ""):
            self.close_connection = True
            self._json(403, {"ok": False, "error": "дозволені тільки localhost-запити"})
            return False
        if "Origin" in self.headers or "Sec-Fetch-Site" in self.headers:
            self.close_connection = True
            self._json(403, {"ok": False, "error": "браузерні запити не приймаються (тільки панель Photoshop)"})
            return False
        return True

    def _cors(self):
        # 1.6.7: Access-Control-Allow-Origin: * ВИДАЛЕНО.
        # Раніше БУДЬ-ЯКИЙ сайт у браузері міг зробити fetch на 127.0.0.1:8765
        # і прочитати відповіді рушія (зокрема /last_preview.bmp = фото).
        # UXP-панелі CORS не потрібен (мережевий стек нативний) — все працює як працювало.
        pass

    def _json(self, code, payload):
        encoded_began = time.perf_counter()
        body = json.dumps(payload, ensure_ascii=False, default=lambda o: float(o)).encode("utf-8")
        encoded_ms = (time.perf_counter()-encoded_began)*1000
        self.send_response(code)
        if self.path.startswith("/workflow/"):
            self.send_header("X-RS-response_json", str(round(encoded_ms, 3)))
            for label, attribute in (("body_read", "_workflow_body_ms"), ("request_json", "_workflow_json_ms")):
                measured = getattr(self, attribute, None)
                if measured is not None:
                    self.send_header("X-RS-" + label, str(round(measured, 3)))
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?")[0]
        if not self._security_check():
            return
        if path == "/health":
            self._json(200, {
                "ok": True,
                "service": "retouch-studio-local-engine",
                "version": ENGINE_VERSION,
                "engine_build": ENGINE_BUILD,
                "engine_dir": ENGINE_DIR,
                "pid": os.getpid(),
                # Живий HTTP-порт ще не означає завершення запуску/визначення пристрою.
                "ready": DEVICE_READY and np is not None and cv2 is not None,
                "startup_state": "ready" if DEVICE_READY and np is not None and cv2 is not None else "starting",
                "workflow_device": "CPU / CUDA",  # BiRefNet/ONNX CPU; SAM/Sapiens2 short-lived CUDA child
                "skin_models": ["sapiens2_1b", "sapiens2_04b"],
                "retouch_modes": ["soft_local", "abpn", "soft"],
                "retouch_scope": "experimental_frontal_face_native",
                "retouch_photoshop_validated": False,
                "model_idle_unload_sec": MODEL_IDLE_UNLOAD_SEC,
                "model_execution": "sequential_process_exit_before_next_job",
                "startup_error": None if np is not None and cv2 is not None else "Відсутні numpy / OpenCV у середовищі рушія",

                "device": DEVICE_INFO,
                "model": model_info(),
                "extras": {
                    "blaze_full": bool(find_model_file("blaze_face_full_range*.tflite")),
                    "blaze_short": bool(find_model_file("blaze_face_short_range*.tflite")),
                    "yunet": bool(find_model_file("*yunet*.onnx")),
                },
                "dump_available": os.path.isfile(DUMP_PATH),
                "last_diag": last_diag,
            })
        elif path == "/settings":
            self._json(200, handle_settings("GET", b""))
        elif path == "/last_preview.bmp" and DEBUG_DUMP:
            try:
                with open(DUMP_PATH, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/bmp")
                self.send_header("Content-Length", str(len(data)))
                self._cors()
                self.end_headers()
                self.wfile.write(data)
            except Exception as error:
                self._json(404, {"ok": False, "error": f"Дампу ще немає: {error}"})
        else:
            self._json(404, {"ok": False, "error": f"Невідомий шлях {path}"})

    MAX_BODY = 64 * 1024 * 1024   # 1.6.7: ліміт тіла запиту (захист від сміттєвих запитів)

    def _drain(self, length):
        # The body has already been bounded and read once. Never drain an untrusted size.
        return

    def do_POST(self):
        self._workflow_body_ms = None
        self._workflow_json_ms = None
        path = self.path.split("?")[0]
        if not self._security_check():
            return
        values = self.headers.get_all("Content-Length", [])
        limit = 16384 if path == "/settings" else self.MAX_BODY
        if "Transfer-Encoding" in self.headers or len(values) != 1 or not re.fullmatch(r"[0-9]{1,12}", values[0].strip()):
            self.close_connection = True
            self._json(400, {"ok": False, "error": "Невірний Content-Length або Transfer-Encoding"})
            return
        length = int(values[0])
        if length > limit:
            self.close_connection = True
            self._json(413, {"ok": False, "error": "Запит перевищує ліміт"})
            return
        # Absolute read deadline: trickled bytes cannot keep a request alive forever.
        body_began = time.perf_counter()
        end = time.monotonic() + 30
        chunks, remaining = [], length
        try:
            while remaining:
                seconds = end - time.monotonic()
                if seconds <= 0:
                    raise TimeoutError()
                self.connection.settimeout(seconds)
                part = self.rfile.read1(min(65536, remaining))
                if not part:
                    raise ValueError("Обрізане тіло запиту")
                chunks.append(part)
                remaining -= len(part)
            self._request_body = b"".join(chunks)
            self._workflow_body_ms = (time.perf_counter()-body_began)*1000
        except (OSError, ValueError, TimeoutError):
            self._workflow_body_ms = (time.perf_counter()-body_began)*1000
            self.close_connection = True
            self._json(400, {"ok": False, "error": "Не отримано повне тіло запиту за 30 с"})
            return
        finally:
            self.connection.settimeout(self.timeout)
        if path == "/workflow/retouch_config":
            try:
                from retouch_runtime import configure
                self._json(200, configure(json.loads(self._request_body.decode("utf-8"))))
            except (ValueError, TypeError, OSError) as error:
                self._json(400, {"ok": False, "error": str(error)})
            return
        if path == "/workflow/mask_pixels":
            try:
                if length <= 0 or length > self.MAX_BODY:
                    raise ValueError("Невірний розмір маски")
                payload = json.loads(self._request_body.decode("utf-8"))
                body = mask_pixels_reply(payload)
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self._cors()
                self.end_headers()
                self.wfile.write(body)
            except (ValueError, TypeError, KeyError) as error:
                self._json(400, {"ok": False, "error": str(error)})
            except Exception as error:
                log("ПОМИЛКА читання маски:", type(error).__name__)
                self._json(500, {"ok": False, "error": "Не вдалося прочитати маску для шару"})
            return
        if path in ("/workflow/photo_chunk", "/workflow/start", "/workflow/poll", "/workflow/release", "/workflow/photo_status"):
            try:
                from people_workflow import JOBS, PhotoMissingError
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0 or length > self.MAX_BODY:
                    raise ValueError("Невірний розмір запиту")
                json_began = time.perf_counter()
                try:
                    data = json.loads(self._request_body.decode("utf-8"))
                finally:
                    self._workflow_json_ms = (time.perf_counter()-json_began)*1000
                if not isinstance(data, dict):
                    raise ValueError("Очікується об'єкт JSON")
                if path.endswith("/photo_chunk"):
                    self._json(200, JOBS.upload_photo_chunk(data))
                    return
                if path.endswith("/release"):
                    self._json(200, JOBS.release(data.get("job_id"), data.get("photo_id")))
                    return
                if path.endswith("/photo_status"):
                    self._json(200, JOBS.photo_status(data.get("photo_id")))
                    return
                result = JOBS.start(data) if path.endswith("/start") else JOBS.poll(data.get("job_id"))
                self._json(200, result)
            except PhotoMissingError:
                self._json(409, {"ok": False, "error": "Фото відсутнє в пам’яті рушія", "code": "PHOTO_MISSING"})
            except (ValueError, TypeError) as error:
                self._json(400, {"ok": False, "error": str(error)})
            except Exception as error:
                log("ПОМИЛКА workflow:", type(error).__name__)
                self._json(500, {"ok": False, "error": "Помилка нового процесу"})
            return
        if path == "/retouch-skin":
            self._handle_retouch()   # 1.6.8: лок ВНУТРІ після читання тіла (подвійний лок = дедлок)
            return
        if path == "/settings":
            try:
                if length > 16384:
                    self._drain(length)
                    self._json(413, {"ok": False, "error": "налаштування надто великі (ліміт 16 КБ)"})
                    return
                raw = self._request_body if length else b""
                self._json(200, handle_settings("POST", raw))
            except (ValueError, TypeError) as error:
                self._json(400, {"ok": False, "error": str(error)})
            except Exception as error:
                log("ПОМИЛКА /settings:", repr(error))
                self._json(500, {"ok": False, "error": str(error)})
            return
        if path == "/auto_preset":
            try:
                raw = self._request_body if length else b"{}"
                data = json.loads(raw.decode("utf-8", "replace"))
                self._json(200, auto_preset_reply(data))
            except Exception as error:
                log("ПОМИЛКА /auto_preset:", repr(error))
                self._json(500, {"ok": False, "error": str(error)})
            return
        if path != "/detect":
            self._drain(length)
            self._json(404, {"ok": False, "error": f"Невідомий шлях {path}"})
            return
        try:
            raw = self._request_body
            log(f"POST /detect · Content-Type={self.headers.get('Content-Type')} · {length} байт тіла")
            payload = json.loads(raw.decode("utf-8", "replace"))
            width = int(payload["width"])
            height = int(payload["height"])
            if not (1 <= width <= 12000 and 1 <= height <= 12000):
                self._json(400, {"ok": False, "error": f"нереальний розмір {width}×{height} (детектор, ліміт 12000)"})
                return
            pixels = base64.b64decode(payload["pixels"], validate=False)
            log(f"Розшифровано: {width}×{height}, {len(pixels)} байт пікселів (очікувалось {width*height*3})")
            with MODEL_RESOURCES.use():
                faces, detector, attempts, elapsed_ms = detect_faces(pixels, width, height)
            last_diag["count"] = len(faces)
            last_diag["detector"] = detector
            last_diag["elapsed_ms"] = elapsed_ms
            self._json(200, {
                "ok": True,
                "engine_version": ENGINE_VERSION,
                "faces": faces,
                "count": len(faces),
                "detector": detector,
                "attempts": attempts,
                "width": width,
                "height": height,
                "elapsed_ms": elapsed_ms,
                "dump": os.path.basename(DUMP_PATH),
            })
        except Exception as error:
            log("ПОМИЛКА /detect:", repr(error))
            self._json(500, {"ok": False, "error": str(error)})

    def _handle_retouch(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self._request_body
            log(f"POST /retouch-skin · {length} байт тіла")
            payload = json.loads(raw.decode("utf-8", "replace"))
            width = int(payload["width"])
            height = int(payload["height"])
            if not (1 <= width <= 12000 and 1 <= height <= 12000):
                self._json(400, {"ok": False, "error": f"нереальний розмір {width}×{height} (ліміт 12000×12000)"})
                return
            pixels = base64.b64decode(payload["pixels"], validate=False)
            faces_in = payload.get("faces") or []
            params = payload.get("params") or {}
            skin_ref = payload.get("skin_ref")
            person_token = payload.get("person_token")
            subject = payload.get("subject") or "auto"
            log(f"РЕТУШ {ENGINE_BUILD}: {width}×{height}, облич: {len(faces_in)}, "
                f"хто: {subject}, "
                f"параметри: " + ", ".join(f"{k}={params.get(k, EFFECT_DEFAULTS[k])}" for k in EFFECT_DEFAULTS))
            t0 = time.time()
            # 1.6.8 (п.1.2): лок ТІЛЬКИ навколо обчислення — тіло вже прочитане,
            # тож обірваний запит більше не тримає конвеєр назавжди.
            with MODEL_RESOURCES.use():
                layers, spots, new_skin_ref, subject_info = retouch_pipeline(pixels, width, height, faces_in, params, skin_ref, person_token, subject)
            elapsed = int((time.time() - t0) * 1000)
            log(f"РЕТУШ: {len(layers)} шарів, {spots} дефектів, {elapsed} мс")
            if int(payload.get("contract") or 1) >= 2:
                # БІНАРНИЙ ВІДПОВІДЬ (contract 2): без base64 і без JSON-рядків із
                # пікселями — у 2.7 раза менше пам'яті на обох сторонах.
                # Формат: [магія "RS02"][u32 довжина meta][meta JSON utf8][сирі RGBA шари по черзі]
                meta_layers = []
                blobs = []
                offset = 0
                for L in layers:
                    pix = base64.b64decode(L["pixels"])
                    meta_layers.append({
                        "id": L["id"], "blend": L["blend"],
                        "left": L["left"], "top": L["top"],
                        "width": L["width"], "height": L["height"],
                        "offset": offset, "length": len(pix),
                    })
                    blobs.append(pix)
                    offset += len(pix)
                meta = {
                    "ok": True, "contract": 2, "engine_version": ENGINE_VERSION,
                    "width": width, "height": height, "layers": meta_layers,
                    "spots": spots, "skin_ref": new_skin_ref, "elapsed_ms": elapsed,
                    "subject": subject_info["subject"],
                }
                mb = json.dumps(meta, ensure_ascii=False).encode("utf-8")
                body = struct.pack("<4sII", b"RS02", len(mb), len(blobs)) + mb + b"".join(blobs)
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(body)))
                self._cors()
                self.end_headers()
                self.wfile.write(body)
            else:
                self._json(200, {
                    "ok": True,
                    "contract": 1,
                    "engine_version": ENGINE_VERSION,
                    "width": width,
                    "height": height,
                    "layers": layers,
                    "spots": spots,
                    "skin_ref": new_skin_ref,
                    "subject": subject_info["subject"],
                    "elapsed_ms": elapsed,
                })
        except Exception as error:
            log("ПОМИЛКА /retouch-skin:", repr(error))
            self._json(500, {"ok": False, "error": str(error)})

    def log_message(self, fmt, *args):
        # HTTP-запити (в т.ч. опитування панелі кожні 4 с) — тільки в консоль,
        # щоб engine_log.txt залишався чистим журналом подій і збоїв.
        print("[local-engine] %s - %s" % (self.address_string(), fmt % args), flush=True)


def main():
    log(f"Запуск локального рушія Retouch Studio {ENGINE_BUILD} · python {sys.version.split()[0]}")
    info = model_info()
    if "size" in info:
        log(f"Модель (тільки читання): {info['path']} · {info['size']} байт · sha1 {info['sha1_8']} · "
            f"{'ОФІЦІЙНИЙ РОЗМІР' if info['matches_official_size'] else 'розмір відрізняється від офіційного'}")
    else:
        log(f"Модель недоступна: {info.get('error')}")
    extras = {
        "blaze_full": find_model_file("blaze_face_full_range*.tflite"),
        "blaze_short": find_model_file("blaze_face_short_range*.tflite"),
        "yunet": find_model_file("*yunet*.onnx"),
    }
    log(f"Запасні детектори: blaze_full={'є' if extras['blaze_full'] else 'НЕМАЄ'}, "
        f"blaze_short={'є' if extras['blaze_short'] else 'НЕМАЄ'}, "
        f"yunet={'є' if extras['yunet'] else 'немає (опційно)'}")
    try:
        import cv2
        log("OpenCV: встановлений — YuNet активний")
    except Exception:
        log("OpenCV: не встановлений — YuNet пропускається (це нормально, blaze_full приймає профілі)")
    if FAKE_MODE:
        log("УВАГА: RS_FAKE_FACES=1 — тестовий режим без mediapipe")
    # Журнал не має рости нескінченно: понад ~300 КБ — починаємо заново.
    try:
        if os.path.isfile(LOG_PATH) and os.path.getsize(LOG_PATH) > 300_000:
            open(LOG_PATH, "w", encoding="utf-8").close()
    except Exception:
        pass
    # Порт могли зайняти залишкова копія рушія або запущена паралельно —
    # чекаємо до ~60 с, виходимо одразу якщо там вже живий здоровий рушій.
    server, already = _open_server()
    waited = 0
    while server is None and not already and waited < 60:
        time.sleep(2); waited += 2
        server, already = _open_server(quiet=(waited > 10))
    if already:
        log("Друга копія зупиняється: на порту вже працює живий рушій (це нормально).")
        return
    if server is None:
        log(f"НЕ ВДАЛОСЬ відкрити порт {PORT} за 60 с. Що робити: перевір, чи не висить"
            " друга копія рушія (диспетчер задач → python), і перезапусти START bat.")
        return
    try:
        threading.Thread(target=model_idle_unloader, daemon=True).start()
        log(f"Модель автоматично вигружається після {MODEL_IDLE_UNLOAD_SEC} c простою (економія пам'яті).")
    except Exception as e:
        log("Не вдалось запустити вивантаження моделі:", repr(e))
    def sweep_workflow():
        from people_workflow import JOBS
        while True:
            time.sleep(60)
            JOBS.sweep()
    threading.Thread(target=sweep_workflow, daemon=True).start()
    threading.Thread(target=detect_device, daemon=True).start()   # GPU/CPU для чіпа панелі
    log(f"Local face-preview engine listening on http://{HOST}:{PORT}")
    # САМОЗЦІЛЕННЯ: неочікуваний збій serve_forever більше НЕ вбиває рушій —
    # закриваємо сокет, чекаємо секунду, відкриваємо порт знову і працюємо.
    while True:
        try:
            server.serve_forever()
            break
        except KeyboardInterrupt:
            log("Зупинено (Ctrl+C або закриття вікна).")
            break
        except Exception as e:
            log(f"ЗБІЙ сервера: {e!r} — перезапускаюсь за 1 с…")
            try:
                server.server_close()
            except Exception:
                pass
            time.sleep(1)
            server, already = _open_server()
            waited = 0
            while server is None and not already and waited < 60:
                time.sleep(2); waited += 2
                server, already = _open_server(quiet=(waited > 10))
            if already:
                log("Порт підхопила інша жива копія — ця зупиняється.")
                return
            if server is None:
                log("Не вдалось перевідкрити порт після збою — рушій зупиняється.")
                return
            log("Рушій знову слухає порт.")


if __name__ == "__main__":
    main()
