# Photo Test 1.3.0: перевірки та межі

## Що змінено

- CPU softening: `masked_separable_bilateral_v2`. Тільки bounding box дозволеної шкіри, без зменшення роздільності. Симетрична separable bilateral approximation: усереднення horizontal-vertical і vertical-horizontal порядків, guide завжди від оригіналу. Це не побітово тотожний повному 2-D bilateral фільтр. Історичний backend доступний як `algorithm='bilateral_v1'` для порівняння.
- Окремий fine-lines параметр тепер містить позитивний fine residual та two-sided coherent dark-ridge response: яскравіші дозволені семпли з обох боків і продовження лінії вздовж дотичної. Одинарний світлотіньовий перепад не є ridge. Освітлення capped, high-contrast guard окремий. Це НЕ навчений wrinkle detector; родимки/веснянки/борода/тату не гарантовано збережені.
- Маска: **окремий експеримент, типово ВИМКНЕНИЙ**. `--refine-eye-skin` лише разом із `--skin-softening`. Зберігає всі semantic feature exclusions і disk6; не звужує основний захист очей. Повертає тільки шкіру, втрачену додатковою ерозією4, під нижнім краєм semantic eye component у band18. Умови: main connected skin, class1, p>=.8, eroded outer silhouette, за межами всіх захищених feature margins. Не розширює hairline/губи/зовнішній контур. Це semantic-eye+margin heuristic, НЕ детектор вій/повік. Без реального parser-output visual QA не вважати безпечність або корисність доведеною.
- Neural face-model allowance лишається legacy face-only, обмежена перетином з CPU allowance. Зміни під очима не відкривають нову область neural synthesis. Consent, thresholds, SHA/strict weights_only, послідовність дочірніх процесів і незалежний кеш збережено.
- У RESULT додано `pure_filter_ms` і `local_filter_ms`, окремо від часу stage/save. Не змішувати швидкість одного фільтра із загальним Windows workflow.

## Реальне CPU-порівняння

Використано надісланий користувачем native RGB crop та консервативну нижню межу alpha, виведену з округленого PROTECTION overlay (інтервал +/- .501, запас1e-6). Це НЕ точна вихідна alpha, НЕ новий parser inference, НЕ візуальна перевірка нового eye refinement, НЕ local neural target. Порівняння V1/V2 використовує однаковий оригінал, однакову маску, texture90/fine-lines75, однаковий final composite70. Приватні PNG/маска/числовий звіт не включені у Git/ZIP.

Повний старий CPU filter: близько19.4с; новий: близько1.0с у тому самому sandbox (одне фінальне вимірювання кожного після розробки, без гарантій для Windows). Це приблизно19x для одного filter call, не обіцянка прискорення всього Windows pipeline у19разів. За попереднім реальним RESULT найбільший час займали два filter calls у CPU stage. Новий розмір ROI/профіль/нейромережі можуть змінити загальний час.

Реальні V2 PNG прочитано/порівняно з оригіналом та V1. У дозволеній шкірі ефект трохи сильніший, але складки біля виключеної зони очей залишаються. Не оголошувати загальну якість схваленою або all-skin goal виконаною. Новий backend не замінює вирішення покриття. Поза відновленою support RGB побітово незмінний. Не порівнювати V2 CPU-only із попереднім MOTHER як нібито повністю однакові pipelines: MOTHER містив додатковий neural local target.

## Перевірки

- Native8/native16, zero strength, immutable original/mask, empty/invalid mask/параметри, float local target, single final alpha/quantization, DC/strong dark mark та protected-neighbor isolation.
- Sparse disconnected support/cropped processing, symmetric axis-order/transpose/reflection, окрема реакція texture/fine-lines, невідомий backend fail-closed.
- Ridge: відхилення простого lighting step та ізольованої точки, відповідь на довгу темну лінію, відсутність читання protected pixels.
- Eye refinement: лише opt-in extended mode, hard feature margin6 незмінний, additional skin тільки в under-eye band, low-confidence skin не відкривається, відсутні очі fail-closed, neural allowance незмінна.
- CLI propagation/validation/default-off і реальний CPU stage/render з mocked photo loader, без моделей/Photoshop.
- Launcher target: Windows PowerShell5.1 (`powershell.exe` у BAT), UTF-8 BOM; BAT CRLF. У sandbox Microsoft PowerShell/WinForms немає. Доступна tree-sitter grammar перевірка не видається за Windows execution. Пакувальник блокує smart quotes, типографські тире та приховані Unicode у launcher до відкриття ZIP.

## Ще не перевірено

Повний Windows1.3.0 UI/parser/neural+CPU workflow; реальна розширена маска під очима; збереження identity marks; Photoshop; all-body coverage. `quality_validated=false`, `photoshop_tested=false` залишаються правильними. Експеримент eye refinement типово вимкнений саме через відсутню перевірку на фото, а не видається за готове вирішення проблеми.

## Безпека/походження

Плагін2.0.35, SAM/Sapiens, існуючі runtime/моделі/accepted masks/ласо/transfer/undo не змінено. Нових runtime-залежностей або ваг для CPU filter немає. ModelScope Apache-2.0 code та face-parsing MIT code ліцензії у ZIP; умови ваг/датасетів окремі. Фото/приватних звітів/ваг у ZIP немає. Джерела та SHA у README. Старі ZIP не перезаписуються.

Фінальна regression перевірка: **527 passed, 2 skipped, 10 subtests passed**, усі24JS contracts та legacy HTTP smoke успішні. Targeted retouch subset164tests (texture24). Нейромережевий inference у sandbox не запускався (немає Torch/CUDA; official ONNX asset download через GitHub API перенаправляється на недоступний host і завершується EOF). Невдале завантаження не видається за перевірку parser mask.
