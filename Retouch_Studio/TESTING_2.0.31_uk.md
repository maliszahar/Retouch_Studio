# Перевірки 2.0.31

Новий test_window_2031.py: запит Windows state=zoomed до остаточного layout; альтернативний WM hint; обидва непідтримувані запити не закривають редактор; немає примусового state=normal або borderless fullscreen. Оригінальний App._first_fit виконується через AST без Tk на горизонтальному, вертикальному та квадратному фото: реальний canvas, правильний масштаб і всі кути всередині області. Перевірено точний модуль у ZIP і порядок запуску. Наявний mock повного worker.edit тепер вимагає state=zoomed, зберігає оригінальні гарантії маски/виходу/відсутності файлів.

Основний прогін: `.venv/bin/python scripts/test_core.py` після пакування. Окремо — SAM31 Safe Test, audit, cleanup, compileall, node --check, pip check, повторне детерміноване пакування та побайтове порівняння захищених файлів і попередніх ZIP.

SAM не модифікувався. Перевірено офіційний multiplex image_size=1008 на pin 31cb7e624e4fe95301b1be1d4e809111593d2e45 і PIL resize у io_utils.py, а також локальний thumbnail 2048 та INTER_NEAREST при поверненні масок. Не є доказом причини кожного недоліку конкретної маски.

Не виконано: реальний Tk/Windows/Photoshop, multi-monitor/DPI/taskbar та GPU/SAM inference. Після встановлення вручну перевірити вікно розгорнуте, фото цілком, бічна панель/верхні кнопки доступні, колесо не скидається, звичайне ласо й блакитне передавання працюють. Standalone Retouch_Lasso/Retouch_Model_Test не змінені.

Виконано: 241 pytest-тест + 10 підперевірок, 21 JS-контракт та HTTP smoke пройдено. Окремо 25 SAM31 Safe Test, 9 audit, 11 cleanup, compileall, node --check і pip check — успішно. 118 захищених файлів/старих ZIP незмінні. 8 SAM/runtime/composition-модулів та 3 модулі ласо (motion/preview/transfer) збігаються з 2.0.30 після нормалізації номера версії. Повторне пакування детерміноване.
