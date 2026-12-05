# Перевірки Retouch Weights Check 1.0.0

Пакет — окремий checkpoint/CUDA smoke test із TXT-результатом. Не оновлює плагін 2.0.35, не містить ваг і не заявляє якість ретуші.

Виконано в Linux sandbox:

- `python -m pytest -q tests/test_retouch_weights_check.py`: **17 passed**.
- `python scripts/test_core.py`: **394 passed, 2 skipped, 10 subtests passed**, усі **24 JS-файли** та legacy HTTP smoke успішні.
- Перевірені synthetic hash match/mismatch, відмова від SAM/system Python, offline sockets, відмова при запущеному рушії, crash/malformed/oversized reply, timeout із реальним kill/wait тестового дочірнього процесу, блокування при непідтвердженому завершенні.
- Перевірена детермінована збірка ZIP, CRLF BAT, UTF-8 BOM PowerShell, точні розміри/SHA-256 вкладених файлів; немає ваг/середовищ/інсталяторів.
- Наявні ZIP/CCX 2.0.35 не перебудовувалися й залишилися побітово незмінними.

**Не виконано тут:** реальний `pytorch_model.pt`, Torch forward, Windows PowerShell/file picker, RTX GPU або Photoshop. Fake-child тести не видаються за inference. Фактичні перевірки checkpoint/CUDA виконаються на ПК користувача; результат буде тільки в `RESULT.txt`. Успіх тесту не є візуальною перевіркою моделі на обличчі.

Пакет повторно використовує наявний Skin Compare interpreter read-only (без pip, модифікації пакетів або оновлень). Це окремий короткоживучий процес, не інтеграція ретуші в модельний сеанс SAM/Sapiens. Перед тестом користувач закриває інші модельні додатки та зупиняє рушій; зайнятий відомий порт рушія блокує inference. Сторонні програми тест не зупиняє.
