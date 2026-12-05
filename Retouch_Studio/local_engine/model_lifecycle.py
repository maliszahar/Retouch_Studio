"""2.0.35: one model lease, immediate child release, 60 s idle persistent caches.

RAM photo/mask/undo buffers are NOT models and must not be cleared by this policy.
No process enumeration, driver reset, other applications or environments touched.
"""
from contextlib import contextmanager
import threading
import time

IDLE_SECONDS = 60


class ModelLifecycle:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.RLock()
        self.last_used = clock()
        self.releasers = []
        self.busy = 0
        self.clean = False
        self.blocked = False

    def quarantine(self):
        # Fail closed if an owned model process could not be confirmed dead.
        with self.lock: self.blocked = True

    def register(self, release):
        with self.lock:
            if release not in self.releasers: self.releasers.append(release)

    def _release(self):
        for release in self.releasers: release()
        self.clean = True

    @contextmanager
    def use(self, release_before=False, check=None):
        # Cancellation/deadline stays effective while another model owns the lock.
        while not self.lock.acquire(timeout=.1):
            if check: check()
        try:
            if check: check()
            if self.blocked: raise RuntimeError("Завершення попередньої моделі не підтверджено. Нові моделі заблоковано; зупиніть і перезапустіть рушій.")
            if release_before and not self.busy: self._release()
            self.busy += 1
            if not release_before: self.clean = False
            try: yield
            finally:
                self.busy -= 1
                self.last_used = self.clock()  # idle starts AFTER inference, not before
        finally: self.lock.release()

    def release_idle(self):
        if not self.lock.acquire(blocking=False): return False
        try:
            if self.clean or self.busy or self.clock()-self.last_used < IDLE_SECONDS: return False
            self._release()
            return True
        finally: self.lock.release()


MODELS = ModelLifecycle()
