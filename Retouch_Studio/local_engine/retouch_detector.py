"""Pinned OpenCV face-geometry proposal, loaded without native filename I/O.

OpenCV's Windows filename loader may fail on Cyrillic paths even when Python
can read the XML. Read with pathlib, verify bytes, then parse FileStorage MEMORY.
No temp files, downloads, runtime installs or writes to cv2/site-packages.
"""
import hashlib
from pathlib import Path

CASCADE_NAME = 'haarcascade_frontalface_default.xml'
CASCADE_PATH = Path(__file__).with_name('retouch_detection') / CASCADE_NAME
CASCADE_SIZE = 930127
CASCADE_SHA256 = '0f7d4527844eb514d4a4948e822da90fbb16a34a0bbbbc6adc6498747a5aafb0'
SOURCE_COMMIT = '31b0eeea0b44b370fd0712312df4214d4ae1b158'


def load_cascade(path=CASCADE_PATH):
    file = Path(path)
    try:
        if file.is_symlink() or file.stat().st_size != CASCADE_SIZE:
            raise ValueError('Некоректний розмір або посилання замість XML детектора')
        data = file.read_bytes()
    except OSError as error:
        raise ValueError('Неповне оновлення Retouch Lab: немає комплектного XML детектора. Розпакуй повний ZIP у нову папку; середовища Python не перевстановлюй.') from error
    if len(data) != CASCADE_SIZE or hashlib.sha256(data).hexdigest() != CASCADE_SHA256:
        raise ValueError('SHA-256 комплектного XML детектора не збігається. Розпакуй повний ZIP; cv2 та наявні моделі не змінюй.')
    import cv2
    storage = None
    try:
        # The string is the XML CONTENT, never a Windows/Cyrillic filename.
        storage = cv2.FileStorage(data.decode('utf-8'), cv2.FILE_STORAGE_READ | cv2.FILE_STORAGE_MEMORY)
        if not storage.isOpened(): raise ValueError('OpenCV не прочитав XML детектора з пам\'яті')
        cascade = cv2.CascadeClassifier()
        if not cascade.read(storage.getFirstTopLevelNode()) or cascade.empty():
            raise ValueError('OpenCV не ініціалізував комплектний детектор із пам\'яті')
        return cascade
    except cv2.error as error:
        raise ValueError('OpenCV не підтримав завантаження комплектного XML із пам\'яті; початковий шлях до файлу не передавався в OpenCV') from error
    finally:
        if storage is not None: storage.release()
