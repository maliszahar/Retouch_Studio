"""Experimental per-person compositing. No models, I/O, filtering or mask edits.

Not wired to the released plugin until real-checkpoint/Photoshop validation.
Only full-range RGB uint8/uint16 is supported. A caller must supply native RGB,
not the JPEG used for segmentation. Masks stay in original pixel coordinates.
"""
from dataclasses import dataclass
import hashlib
import math

import numpy as np

MAX_PIXELS = 40_000_000
ALGORITHM = "abpn_blend_only_v1"


def _rgb(value):
    arr = np.asarray(value)
    if (arr.ndim != 3 or arr.shape[2] != 3 or arr.dtype not in (np.uint8, np.uint16)
            or not arr.shape[0] or not arr.shape[1] or arr.shape[0]*arr.shape[1] > MAX_PIXELS):
        raise ValueError("Потрібен native RGB uint8/uint16 (повний діапазон), до 40 Мп")
    return arr


def _unit(value, shape, name):
    arr = np.asarray(value)
    if arr.shape != shape or arr.dtype.kind not in "bfu":
        raise ValueError("Некоректна форма/тип: " + name)
    if arr.dtype == np.uint8:
        arr = arr.astype(np.float32)/255
    elif arr.dtype.kind == "u":
        raise ValueError("Alpha — uint8 або float 0..1: " + name)
    if not np.isfinite(arr).all() or (arr < 0).any() or (arr > 1).any():
        raise ValueError("Некоректний діапазон: " + name)
    return arr.astype(np.float32, copy=False)


def strength(value):
    if isinstance(value, (bool, str)):
        raise ValueError("Сила має бути числом 0..1")
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError("Сила має бути числом 0..1") from None
    if not math.isfinite(result) or not 0 <= result <= 1:
        raise ValueError("Сила має бути числом 0..1")
    return result


def crop_bounds(bounds, shape):
    if (not isinstance(bounds, (tuple, list)) or len(bounds) != 4
            or any(type(v) is not int for v in bounds)):
        raise ValueError("ROI — чотири цілі координати x0,y0,x1,y1")
    x0, y0, x1, y1 = bounds
    if not (0 <= x0 < x1 <= shape[1] and 0 <= y0 < y1 <= shape[0]):
        raise ValueError("ROI поза оригіналом")
    return x0, y0, x1, y1


def fingerprint(array):
    arr = np.asarray(array)
    digest = hashlib.sha256()
    digest.update(str((arr.shape, arr.dtype.str)).encode("ascii"))
    digest.update(np.ascontiguousarray(arr).tobytes())
    return digest.hexdigest()


def _freeze(value):
    # bytes-backed storage cannot be made writable, unlike setflags(False).
    arr = np.ascontiguousarray(value)
    return np.frombuffer(arr.tobytes(), dtype=arr.dtype).reshape(arr.shape)


def effect_alpha(person, skin, safe_face, bounds, others=()):
    """Intersect accepted ownership with skin and conservative facial allowance.

    safe_face is 0 outside reliably parsed FACE SKIN (not a body skin guess).
    It includes feature/uncertainty protection; no automatic coverage expansion.
    Any nonzero ownership of a neighbour is excluded, even at soft boundaries.
    The skin mask already contains person alpha: use min, NOT alpha squared.
    """
    shape = np.asarray(person).shape
    if len(shape) != 2 or not all(shape) or shape[0]*shape[1] > MAX_PIXELS:
        raise ValueError("Некоректна alpha людини")
    p = _unit(person, shape, "людина")
    s = _unit(skin, shape, "шкіра")
    safe = _unit(safe_face, shape, "захист обличчя")
    x0, y0, x1, y1 = crop_bounds(bounds, shape)
    alpha = np.zeros(shape, dtype=np.float32)
    alpha[y0:y1, x0:x1] = np.minimum(p[y0:y1, x0:x1], s[y0:y1, x0:x1])*safe[y0:y1, x0:x1]
    for other in others:
        alpha[_unit(other, shape, "сусідня людина") > 0] = 0
    return alpha


def blend_rgb(original, blend_map):
    """ABPN blend formula at native depth. Not a blemish inpainting model.

    No whitening or 512px image substitution. The model's RGB field must already
    be projected to this ROI. Use float64 to avoid losing 16-bit rounding detail.
    """
    source = _rgb(original)
    field = _unit(blend_map, source.shape, "blend-map RGB")
    maximum = np.iinfo(source.dtype).max
    rgb = source.astype(np.float64)/maximum
    m = field.astype(np.float64)
    return np.rint(np.clip((1-2*m)*rgb*rgb + 2*m*rgb, 0, 1)*maximum).astype(source.dtype)


def composite(original, corrected, alpha, amount):
    source = _rgb(original)
    target = _rgb(corrected)
    if source.shape != target.shape or source.dtype != target.dtype:
        raise ValueError("Результат має іншу геометрію або глибину")
    a = _unit(alpha, source.shape[:2], "effect alpha")
    amount = strength(amount)
    out = source.copy()
    # Explicit bitwise no-op; do not quantize/re-encode or run a model at zero.
    if amount == 0:
        return out
    # Work in bounded row strips, and copy only pixels allowed by alpha.
    for y in range(0, source.shape[0], 256):
        sl = slice(y, y+256)
        active = a[sl] > 0
        if not active.any():
            continue
        src = source[sl][active].astype(np.float64)
        dst = target[sl][active].astype(np.float64)
        mixed = np.rint(src + a[sl][active, None]*amount*(dst-src))
        out[sl][active] = np.clip(mixed, 0, np.iinfo(source.dtype).max).astype(source.dtype)
    return out


@dataclass(frozen=True)
class Basis:
    """Every input that can invalidate a cached neural result (strength excluded)."""
    document: str
    source_revision: str
    person_id: int
    person_mask: str
    skin_mask: str
    protection: str
    neighbours: tuple
    roi: tuple
    model: str
    profile: str
    algorithm: str = ALGORITHM

    @classmethod
    def capture(cls, document, revision, person_id, person, skin, safe, others, roi, model, profile):
        if (not isinstance(document, str) or not document or not isinstance(revision, str) or not revision
                or type(person_id) is not int or person_id < 1 or not model or not profile):
            raise ValueError("Неповна прив'язка результату до оригіналу/людини/моделі/профілю")
        bounds = crop_bounds(roi, np.asarray(person).shape)
        # Includes neighbours because a later ownership transfer changes protection.
        return cls(document, revision, person_id, fingerprint(person), fingerprint(skin), fingerprint(safe),
                   tuple(fingerprint(x) for x in others), bounds, model, profile)


class FaceResult:
    """Immutable ROI cache survives model unload. Slider never feeds output back."""
    def __init__(self, basis, original, corrected, alpha):
        source = _rgb(original)
        target = _rgb(corrected)
        x0, y0, x1, y1 = crop_bounds(basis.roi, source.shape[:2])
        if target.shape != source[y0:y1, x0:x1].shape or target.dtype != source.dtype:
            raise ValueError("Некоректний native ROI результат")
        a = _unit(alpha, source.shape[:2], "effect alpha")
        outside = a.copy()
        outside[y0:y1, x0:x1] = 0
        if outside.any():
            raise ValueError("Effect alpha виходить за face ROI")
        self.basis = basis
        self._original = _freeze(source[y0:y1, x0:x1])
        self._corrected = _freeze(target)
        self._alpha = _freeze(a[y0:y1, x0:x1])

    def render_roi(self, current_basis, amount):
        if self.basis != current_basis:
            raise ValueError("Застарілий результат: змінився оригінал, маски, людина або модель")
        return composite(self._original, self._corrected, self._alpha, amount)


def blend_unit(rgb_unit, blend_map):
    """Unquantized ABPN formula. Internal normalized RGB, NOT an image export.

    Keep the model result in float until final native composition. In particular
    do not round a sub-LSB correction before multiplying by allowance/strength.
    """
    rgb=np.asarray(rgb_unit)
    if rgb.ndim!=3 or rgb.shape[2]!=3 or rgb.dtype.kind!='f':
        raise ValueError('Потрібен normalized float RGB')
    _unit(rgb,rgb.shape,'normalized source RGB')
    field=_unit(blend_map,rgb.shape,'blend-map RGB')
    rgb=rgb.astype(np.float64)
    m=field.astype(np.float64)
    return np.clip((1-2*m)*rgb*rgb+2*m*rgb,0,1)


def composite_unit(original, corrected_unit, alpha, amount):
    """One final quantization; same bitwise isolation as composite()."""
    source=_rgb(original)
    target=np.asarray(corrected_unit)
    if target.shape!=source.shape or target.dtype.kind!='f':
        raise ValueError('Результат має бути normalized float RGB тієї самої геометрії')
    _unit(target,source.shape,'normalized corrected RGB')
    a=_unit(alpha,source.shape[:2],'effect alpha')
    amount=strength(amount);out=source.copy()
    if amount==0:return out
    maximum=np.iinfo(source.dtype).max
    for y in range(0,source.shape[0],256):
        sl=slice(y,y+256);active=a[sl]>0
        if not active.any():continue
        src=source[sl][active].astype(np.float64)
        dst=target[sl][active].astype(np.float64)*maximum
        mixed=np.rint(src+a[sl][active,None]*amount*(dst-src))
        out[sl][active]=np.clip(mixed,0,maximum).astype(source.dtype)
    return out
