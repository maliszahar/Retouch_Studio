# Photo Test1.4.1: повтор успішної рамки без підбирання навмання

## Реальна відмова1.4.0

Windows запуск зупинився ДО нової eye geometry та ретуші: `insufficient_confident_face_skin`,479strong seeds при необхідних512. Усі три guards відхилені через ту саму умову. BEFORE і PROTECTION однакові, бо allowance нульова. Це не доказ несправності нового eye envelope: до нього виконання не дійшло.

Менша/щільніша рамка НЕ гарантує більшої впевненості. Crop context і nonuniform resize512 впливають на parser input нелінійно. Порада щоразу звужувати рамку була недостатньою. Пороги .95/512 не знижені для обходу цієї відмови.

## Зміна1.4.1

Перед вікном підтвердження відшукується останній успішний RESULT того самого точного файла фото (SHA256 + oriented dimensions), з підтвердженою ROI, successful parser guard і confirmed child exits. Використовується ЛИШЕ як початкова рамка. Вікно показує це явно; користувач мусить перевірити людину й натиснути підтвердження. Для іншої людини рамку можна перемалювати. Скасування й зміна файла блокують моделі як раніше.

Пошук локальний, read-only: `results/*/RESULT.txt` поточної папки тесту та сусідніх `Retouch_Photo_Test_*`, з підтримкою одного додаткового рівня ZIP extraction. Лімітовано кількість папок/звітів, глибину й розмір файла256KiB. Symlinks, oversized/malformed JSON, чужі SHA/розміри, failed/incomplete reports, failed parse guards та invalid ROI пропускаються. Не сканується рекурсивно диск і не читаються фото інших людей; у новий RESULT не додаються локальні шляхи до історії. Старі папки/звіти/моделі не змінюються.

Для користувача: залишити стару папку1.3.1 із `results` поряд із новою1.4.1, вибрати те саме фото; якщо знайдена правильна успішна рамка, підтвердити її БЕЗ нового малювання. Якщо папки були перенесені/видалені або SHA інший, історія може не знайтися: вікно покаже звичайну початкову рамку, не вигадану успішну.

Повторний parser inference і ВСІ поточні guards виконуються заново. Історія не є маскою, кешем inference, дозволом synthesis або гарантією прийняття. Не обходимо перевірки, не робимо прихований fallback і не домальовуємо skin mask руками. Початкова рамка не є face recognition і не визначає, що це та сама людина; тому потрібне явне підтвердження.

## Перевірки

Синтетичні success/failure history reports, newest valid selection, exact photo hash/size, missing/failed parser/child exits, invalid ROI, malformed/oversized JSON, directory/file symlinks, nested extraction folders, user confirmation/cancellation/source mutation. Preflight передає root саме встановленого тесту, не сканує довільне місце з output path.

Окремо приватний RESULT останнього успішного запуску прочитано через production validator/discovery: знайдена саме його ROI; пізніша відмова1.4.0 пропускається. У старих діагностичних PNG цієї успішної ROI853strong seeds, у новій відхиленій479. Це перевірка історії/раніше отриманих даних, НЕ новий BiSeNet forward або Windows1.4.1 execution.

Eye/brow envelope, contour-based under-eye recovery (BAT default on), native hard-feature isolation, CPUv2,90/75, consent, weights/runtime/cache, sequential children та quality_validated/photoshop_tested=false збережені. Нових runtime dependencies або ваг немає. Плагін2.0.35/SAM/Sapiens/accepted masks/ласо/transfer/undo/оригінали не змінені. Приватні фото/TXT/PNG не включені у Git/ZIP. Попередні ZIP не перезаписуються. PowerShell target5.1/BOM/BAT CRLF/quote guards збережені; реального Windows PowerShell/WinForms/Torch/CUDA у sandbox немає.


Підсумок: **571 passed, 2 skipped, 10 subtests passed**, усі24JS contracts та legacy HTTP smoke успішні; photo probe89passed. Після відновлення sandbox спочатку були collection/import failures через відсутні старі test dependencies (cv2/skimage/onnxruntime), потім дві archive exact-bytes перевірки виявили LF checkout замість уже приписаного .gitattributes CRLF для CONFIGURE_SKIN_MODELS.bat. Відновлено тільки локальне dev-середовище та prescribed checkout EOL; плагінний source content/ZIP не змінено, Git diff цього BAT порожній. Фінальний suite пройдено повністю, помилки не ігнорувалися. У ZIP і середовище користувача test dependencies не додаються.
