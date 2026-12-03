"""Тест 1.9.3: логіка ласо з коридором, пауза, безпека файлів, точна маска з 1_BEFORE, читання result.txt.
Синтетичні дані + маленьке справжнє фото scikit-image; Windows і фото користувачки НЕ перевірені."""
import subprocess
import sys
from pathlib import Path

folder = Path(__file__).resolve().parents[1] / "Retouch_Studio" / "ТЕСТ_ЛАСО_1.9.3"
r = subprocess.run([sys.executable, "-u", "selftest_lasso.py", "--quick"], cwd=folder, capture_output=True,
                   text=True, encoding="utf-8")
print(r.stdout[-3000:], r.stderr[-2000:])
assert r.returncode == 0 and "ALL OK" in r.stdout
