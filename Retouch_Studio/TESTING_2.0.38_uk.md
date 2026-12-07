# Перевірка Retouch Lab 2.0.38

## Відтворена причина з журналу

У 2.0.37 retouch_prepare викликав CascadeClassifier з native filename із cv2.data.haarcascades. У користувача цей шлях містить кирилицю. OpenCV повідомив Can't open file, після чого наш текст помилково стверджував, що детектора немає. Журнал підтверджує успішну шкіру Sapiens2 та запуск prepare, але НЕ запуск parser/inpainting/ретуші.

Тепер Python читає pinned bundled XML, перевіряє розмір/SHA-256 та передає його ВМІСТ у cv2.FileStorage(READ | MEMORY). Порожній CascadeClassifier.read читає FileNode. Жоден filename не передається у native OpenCV. Не змінюються cv2/data/site-packages, ваги ретуші, середовища чи прийняті маски.

## Нові автоматичні перевірки

10 Python-тестів включено до scripts/test_core.py:

- Реальний cv2 4.11.0 успішно читає XML із двох шляхів з кирилицею/пробілами; spy забороняє будь-які аргументи шляху у CascadeClassifier.
- Відсутній/недоступний cv2.data не впливає на комплектний детектор.
- Реальний classifier працює після FileStorage.release на синтетичному blank; це не тест якості розпізнавання обличчя.
- Відсутній, обрізаний чи змінений XML відхиляється ДО native parsing; відсутній файл пояснюється неповним ZIP, а не відсутністю моделі у чужому runtime.
- FileStorage звільняється також при помилці isOpened/read.
- Окремий реальний Python child читає XML зі шляху з кирилицею без повідомлення FileStorage::Impl::open.
- Справжній retouch_prepare з реальним комплектним OpenCV detector на blank доходить до відмови через нуль облич, а не падає на шляху runtime. Лише перевірку checkpoint замінено stub, neural inference не заявляється.
- Source guard забороняє повернення до cv2.data.haarcascades у worker.

JavaScript-тест додатково звіряє RS_PERF.v з manifest.version. Пакування також перевіряє цей номер та SHA-256 комплектного XML до створення ZIP/CCX.

Повна регресія: 603 passed, 2 skipped, 10 subtests passed; 26 JavaScript-файлів і окремий HTTP smoke пройдено. Нові 10 Python-тестів включені у цей підсумок.

## Регресії й межі

Повний scripts/test_core.py запускає поточні pytest, усі JavaScript-контракти та HTTP smoke. ZIP/CCX перевіряються на точну відповідність джерелам, збереження попередніх архівів і відсутність фото, приватних звітів, середовищ, локальних конфігурацій та великих retouch checkpoint. Виняток явний: стандартний OpenCV detector XML входить разом із незміненою ліцензією й описом джерела.

Змінені Python/JavaScript/JSON перевірено на синтаксис; додані рядки - на ASCII-лапки та приховані символи. Наявні PowerShell launcher мають лише ASCII-зміну версії, ціль Windows PowerShell 5.1. Grammar parse не є виконанням Windows.

Photoshop, Windows і Torch/CUDA тут недоступні. Показаний обхід не використовує native filename API OpenCV, але реальний запуск на Windows користувача, розпізнавання його фото та остаточна якість ретуші НЕ перевірені. Пороги face guard не послаблено, heuristic-head fallback не додано, тіло не називається готовим.
