# Перевірки Retouch Studio 2.0.20

Виконано перед публікацією:
- `.venv/bin/python scripts/test_core.py`: **123 pytest passed, 10 subtests passed
  (7.04 с)**; усі **13 Node.js** перевірок та ізольований HTTP smoke успішні.
- Окремий `SAM31_Safe_Test/self_test.py`: **25 tests OK**.
- Python compileall, `node --check`, `pip check`, `git diff --check` успішні.
- Усі 4 PowerShell-файли розібрані tree-sitter-powershell без ERROR/missing вузлів;
  це перевірка граматики, не виконання у Windows.
- Захищені Retouch_Lasso / Retouch_Model_Test / SAM31_Safe_Test — порожній diff.
- 8 нових pytest перевірок: наявність і побайтова відповідність 7 файлів запуску
  в ZIP та вкладеному CCX; відсутність локальних логів/VBS/settings у пакеті.
- CRC ZIP/CCX та повторне детерміноване пакування перевіряються перед публікацією.

Нові перевірки: реальний JS цикл 750 мс / 150 с з фальшивим часом,
готовність пізніше 45 с, відсутній сервер, повільний health, довга ініціалізація,
помилка запуску й несумісна версія. Перевірка власного service у відповіді HTTP,
UXP shell wiring, відмова/рядкова помилка shell, подвійне натискання,
повернення кнопки після зупинки, UTF-16 VBS/cmd quoting з українськими літерами,
пробілами та &/!/дужками, тихий журнал, mutex/stop/crash-limit source contracts.
Попередні регресії масок/ласо/налаштувань збережені.

Межі: Linux/CPU/mock. Немає Windows/Photoshop/WSH/реального SAM inference.
Source-contract та синтетичні тести не доводять виконання VBS у Windows або
правильність рук. PowerShell grammar parse — не виконання Windows-команд.

Ручна перевірка у Windows після оновлення:
1. STOP старого рушія → всі файли local_engine → REGISTER_START_BUTTON без admin → CCX.
2. Кнопка Photoshop → прихований запуск → готовність, версія 2.0.20.
3. Повторні натискання/дві панелі не створюють другу копію сервера.
4. STOP_LOCAL_ENGINE.bat → після перевірки кнопка повертається → повторний старт.
5. Якщо збій — журнал панелі, engine_launcher.log і engine_log.txt, не фото.
Повна інструкція оновлення — ЗМІНИ_2.0.20_uk.md.
