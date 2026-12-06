# Photo Test1.3.1: відмова guard та збереження діагностики

## Встановлена проблема

У реальному Windows запуску1.3.0 preflight/download пройшли, parser виконав inference та записав SKIN_CONFIDENCE, але потім отримано `face_guard_skipped`. Розширення під очима було вимкнене; ретуш/detector/inpainting/softening не запускалися. Face guard error спрацьовував ДО запису `local_model_guard`, `parser_guard`, BEFORE/PROTECTION/PARSING_LABELS. Отже, причина guard губилася. Це помилка diagnostic control flow, а не доказ поломки ваг/CUDA.

Приватний 16-bit confidence PNG перевірено окремо: лише294пікселі на всій512x512карті мають p(skin)>=.95 (перевірено також межі похибки PNG quantization). Будь-яка class1 connected component не може мати512таких seeds. Це доводить невиконання необхідної умови, але без19-class probabilities НЕ встановлює, чи раніша перевірка layout/missing features також могла не пройти. Зображення confidence не є фінальною effect mask: чорний ніс/шия в class1 map сам по собі не означає, що extended-zone mask їх виключає.

У новій підтвердженій ROI обличчя займає менше місця в512x512 input, ніж у вдалому попередньому запуску. Крім масштабу, поточний preprocessing розтягує несquare ROI до512x512. Це можливі чинники confidence/layout зміни, НЕ доведена єдина причина. Порада до наступної проби: щільна рамка голови, як у вдалому запуску, без плечей і довгої шиї. Це не обіцянка гарантованого проходження та не ручне доповнення skin mask.

## Зміни1.3.1

- Винесено numpy/Pillow finalization у `finish_parsing`, доступний тестам безTorch.
- Обидва guard reports і optional legacy-intersection guard зберігаються ДО error. Записуються native ROI dimensions/aspect ratio, чесна назва current transform, component boxes/centers для layout evidence, count strong skin на всій карті.
- BEFORE/PROTECTION/PARSING_LABELS/SKIN_CONFIDENCE створюються навіть якщо guard відхилений. Порожній green overlay при відмові CPU не є дозволом або fallback-маскою.
- Повідомлення називає провалений guard/reason та actual/min seed counts, missing classes або layout error.
- `allowance.npy`/`model_allowance.npy` створюються тільки після проходження ВСІХ необхідних gate. Помилка й далі зупиняє наступні етапи.
- Пороги .95/512/.5-.95, feature guards, mask algorithm, neural consent, CPU filter1.3.0, послідовність процесів і cache НЕ послаблено/не змінено. Немає автоматичного retry, acceptance uncertain skin або пропуску neural gate.

## Чого це НЕ виправляє

Цей patch виправляє втрату інформації при відмові, а НЕ робить поточну невпевнену маску дозволеною. З тією самою ROI parser закономірно може знову відмовити. Немає доказу усунення потреби в кращому parser coverage, і це не ready all-skin/Photoshop retouch. Новий eye refinement лишається default-off та не пройшов actual-mask visual QA.

## Перевірки

Synthetic probabilities з294strong seeds відтворюють rejection без зниження порогів, але тепер усі evidence/PNG зберігаються, жодного usable .npy немає. Окремі CPU/model/legacy-intersection failures, empty intersection, layout/missing feature messages та successful mask flow перевіряються безTorch. Parent fail-stop та sequential child-exit contracts збережені.

Windows PowerShell target5.1/BOM та BAT CRLF перевіряються пакувальником. Microsoft PS/WinForms/Torch/CUDA у sandbox немає; доступна grammar check не видається за Windows execution. Приватні confidence PNG/TXT та будь-які фото не включені в Git/ZIP. Старі ZIP/плагін2.0.35/середовища/SAM/Sapiens/маски/ласо/transfer/undo не змінено. Ваги/ліцензії ті самі, див.README та історичний TESTING1.3.0.

Підсумок перевірок: **535 passed, 2 skipped, 10 subtests passed**, усі24JS contracts та legacy HTTP smoke успішні. Targeted photo/foundation148passed. Python AST/encoding/symbol checks та доступна PowerShell grammar check пройдені; реальний Windows1.3.1 не запускався.
