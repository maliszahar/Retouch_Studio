# Перевірки Retouch Studio 2.0.23

Перед публікацією виконано:
- `.venv/bin/python scripts/test_core.py`: **129 passed, 10 subtests passed
  (7.62 с)**, усі **16 Node.js** перевірок та ізольований HTTP smoke успішні.
- Окремий SAM31 Safe Test self_test.py: **25 tests OK**.
- Python compileall, node --check, pip check, git diff --check успішні.
- Граматика 4 PowerShell-файлів без ERROR; захищені Lasso / Model Test /
  SAM31 Safe Test — порожній diff.
- Окремі audit/cleanup source contracts: **9 + 11 tests OK**.
- Новий panel_lifecycle.js збігається з вихідним файлом у ZIP та CCX;
  перевірено CRC і повторне детерміноване пакування за SHA-256.
- Дві архівні регресії підтвердили однаковість серверного runtime 2.0.21/2.0.22
  і поточного після нормалізації тільки номера версії. Випадкові старі build
  не приймаються, перевірки власного service/ready/error не послаблені.

Новий test_panel_lifecycle_2023.js:
- ready до show та show до ready: перший показ без другого кліку/2,5 с;
- hook повертає undefined, навіть коли open/activate promises зависли;
- повторні show/load не дублюють відкриття; hide скасовує відкладений show;
- помилка запуску рушія не закриває UI, немає unhandled rejection;
- реальні bootPanel/activatePanelEngine/entrypoints.setup з main.js у VM;
- show до/після boot відкриває UI один раз, навіть при ще hidden DOM;
- пізній load не повертає міні-картку; повторний hide/show не скидає сеанс;
- ready/несумісність для явного allowlist та невідомої/2.0.20 версії;
- verbose health щоразу друкує обидві версії і шлях рушія.

Дві архівні pytest регресії порівнюють server.py та 8 runtime-модулів SAM/workflow
з 2.0.21 та 2.0.22, нормалізуючи тільки точні рядки номера збірки. Це обґрунтовує
явну сумісність UI-only версій, не відкриває доступ довільним старим серверам.
panel_lifecycle.js перевіряється як обов’язковий файл ZIP та вкладеного CCX.
Попередні тести відсутності відкриття від фото/focus/20-секундного таймера збережені.

Межі: Linux/CPU/mock, не фактичний Photoshop/Windows/WSH/SAM GPU.
Native show у тесті — сигнал хоста, не доказ фізичного натискання миші.
Немає недокументованих полів data для вгадування startup/user click.

На ПК: встановити тільки CCX 2.0.23 при рушії 2.0.21/2.0.22 → закрити/відкрити
панель значком → робочий простір без другої кнопки → версії в журналі → маски.
Перевірити наступний старт Photoshop окремо: чи хост сам відновлює нативну панель.
