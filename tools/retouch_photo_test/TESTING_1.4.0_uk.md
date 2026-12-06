# Photo Test1.4.0: верхня повіка та вигнутий контур під оком

## Зміна маски

Причина зеленої смужки над верхньою повікою: semantic eye class описує переважно саме око, а не всю шкіру/макіяж між оком і бровою. Окремі disk6 навколо eye/brow components могли залишати дозволений діагональний проміжок, якщо брова й око зміщені по x. Просте зменшення або збільшення загальної ерозії не розв'язує ці дві різні задачі.

1. Новий `periocular_regions` зіставляє головні eye/brow components за x, будує convex envelope кожної пари й додає його до всіх старих semantic exclusions перед незмінним disk6. Це додаткове виключення, не bounding box усього обличчя. Воно діє і для CPU, і для neural face allowance, незалежно від checkbox.
2. Under-eye band іде під нижнім контуром semantic eye у кожній колонці, а не під найнижчою точкою bounding box. Це повертає частину шкіри біля вигнутих кутів ока, яку старий rectangle-bottom test пропускав.
3. Recovery повертає тільки додатково еродовану смугу: main connected skin, class1 p>=.8, band18, збережені all-feature disk6 та erosion зовнішнього силуету. Confidence gates .95/512 та ваги .5..95 НЕ послаблено.
4. Native alpha додатково перевіряється на нуль у nearest-проекції ВСІХ hard features. Будь-який leak є skip, не мовчазним відкриттям. Вироджений eye/brow hull також дає пояснений skip.
5. Windows checkbox recovery тепер УВІМКНЕНИЙ типово, його можна вимкнути. Python CLI як і раніше потребує явного `--refine-eye-skin`; BAT передає його відповідно до checkbox. Основний upper-lid guard вимкнути цим checkbox не можна.
6. Neural face mask перетинається з НЕрозширеною CPU mask та expanded CPU mask, тому нова under-eye смуга дозволена тільки CPU. Neural synthesis permissions не розширюються. Upper-lid guard може лише звузити їх.

Це геометрична евристика над семантичними компонентами, НЕ навчений детектор вій/повік. Помилкова сегментація поза envelope або інше обличчя все ще потребують перевірки. Не заявляти гарантований захист вій за одним прикладом.

## Перевірка на реальних діагностичних PNG

Користувач надіслав native PARSING_LABELS та16-bit class1 SKIN_CONFIDENCE з останнього успішного Windows запуску. Native labels, зменшені nearest до512 і знову збільшені до native, збігаються ПОБІТОВО з надісланим PNG; component boxes усіх7required classes збігаються з RESULT, count strong skin853 також збігається. Отже, semantic geometry відновлено без вигадування класів і без нового neural inference.

Повного19-class posterior та raw neural local target немає. Для приватного replay використано:
- нижню межу p1 з урахуванням16-bit quantization;
- консервативну нижню межу старої alpha з rounded PROTECTION overlay;
- незмінену стару нижню alpha лише там, де projected semantic geometry не змінилася;
- у зміненій зоні p1 як нижню межу sum дозволених зон, із тими самими монотонними confidence/feather/projection операціями.

Не можна підміняти p_zone=p1 по всьому фото: тоді помилково закриються ніс/шия. Така помилка у приватному preview була виявлена й виправлена до фінальної перевірки; production path продовжує використовувати повні реальні probabilities. Не робити з часткового replay нову inference-маску для pipeline.

Реальні нові overlay/CPU PNG прочитано й порівняно. Відома зелена смужка над верхньою повікою закрита; під нижнім контуром додана дозволена смуга. У replay2272native pixels старої support закрито,1261додано. Ці counts не є оцінкою якості. Hard upper-lid area та всі pixels поза support у CPU output побітово рівні оригіналу. Зморшки ще видно; не заявляти повну ретуш, гарантію природності або якісний прорив за зміною маски.

Це справжня CPU обробка приватного crop з консервативною replay-alpha, але НЕ новий BiSeNet forward, НЕ повний MOTHER(neural+CPU), НЕ фактичний запуск Windows1.4.0. Фото/маски/replay-код із приватними шляхами/приватний числовий звіт не включені в Git або ZIP.

## Автоматичні перевірки

Старі native8/native16/zero-strength/single-alpha/float local target/protected-neighbor/source immutability/sequential models/fail-stop/package checks збережені.

Додано regression для реальної форми дефекту: зсунуті по x brow/eye залишають дозволену шкіру у старому gap, новий envelope її закриває, але не весь прямокутник. Окремо curved-eye corners, hard feature isolation у кількох native shapes і з recovery on/off, invalid labels та degenerate hull fail-closed.

PowerShell targetWindows5.1, UTF-8 BOM, BAT CRLF, ASCII quotes/escaped apostrophes, guards проти smart quotes/hidden Unicode збережені. Microsoft PowerShell/WinForms/Torch/CUDA у sandbox немає; доступна grammar check не є Windows execution. quality_validated=false/photoshop_tested=false залишаються.

## Незмінні межі

CPU filterv2/параметри90/75/local neural consent/thresholds/weights/cache/runtime не змінено. Нових runtime dependencies або ваг немає. Плагін2.0.35/SAM/Sapiens/accepted person masks/ласо/transfer/undo/оригінальний RGB не змінено. Це ще head/neck test однієї підтвердженої людини, не all-body/Photoshop. Старі ZIP не перезаписуються. Ліцензії коду та окремі умови ваг ті самі, див.README.

Фінальна regression перевірка: **549 passed, 2 skipped, 10 subtests passed**, усі24JS contracts та legacy HTTP smoke успішні. Targeted foundation/photo/texture:186passed. Приватний semantic replay виконано повторно після фінального refactor.
