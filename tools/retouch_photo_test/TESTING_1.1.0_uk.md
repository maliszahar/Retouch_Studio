# Photo Test 1.1.0 — contours / detector / inpainting / combined

## Зміна після фактичного QA 1.0.3

1.0.3 успішно виконав blend-only на фото, але RGB8 delta була максимум 2/255 при 35% та 4/255 при 70%; PROTECTION мав прямокутні вирізи. Це не було прийняттям якості. 1.1.0 не підміняє виправлення множенням сили або звичайним smoothing-фільтром.

### Контури замість boxes

Hard protection = semantic labels 2,3,4,5,10,11,12,13, заповнення тільки замкнених holes, Euclidean disk margin radius 6. Жодного bounding rectangle як effect exclusion. Геометричний feature guard, largest semantic skin component, strong seeds та confidence weighting 1.0.3 збережено. Після contours виконуються erosion 4px + inward feather, native hard support/weight cap. Кути колишніх eye rectangles стають дозволеною шкірою лише якщо вони поза реальним контуром/запасом; внутрішні skin holes у рисах залишаються виключені.

### Локальні нейромережі

Першоджерело коду: `modelscope/modelscope` commit `d5e038e15ac9166ba23091c07265b165b8b5543e`, Apache-2.0 (ліцензія в ZIP):

| Файл upstream | Git blob |
|---|---|
| detection_model/detection_unet_in.py | c0be1a52edd06409c14a75639165ff2ec0f209bc |
| detection_model/detection_module.py | 5db9c44c893b73613cde1137390b13991d7066fa |
| inpainting_model/inpainting_unet.py | dd220dd6aaeb1d47f1e9ea59c9b31a88464a003e |
| inpainting_model/gconv.py | 8b3eb2fcbd3dbe379bd5eef128d6323d1fa965bc |
| skin_retouching_pipeline.py | 79dc7699ced57974357e762e0726a17601aab34c |
| utils.py (перегляд normalization/patch contract, не імпортується) | eb0da6b946f285444989a1b3ed2be23e87fdbab7 |

Архітектури vendor з локальними imports і без training-only weights_init. Власний orchestration `retouch_local.py` відтворює RGB [-1,1], detector 768×768 bilinear align_corners=True, sigmoid + native nearest, upstream thresholds .35/.5, keep=1-hole, native zero-padded 512px tiles із 32px контекстом (вхід 576×576), masked-input + hole*prediction, відкидання контексту при збиранні. `einops`/ModelScope/TensorFlow не потрібні.

Upstream RetouchingNet.train не повертає self, тому eval() навмисно **не chain-иться**. Кожен процес завантажує `weights_only=True`, перевіряє SHA/розмір, вибирає тільки потрібний state dict, відкидає інший до інстанціювання мережі й виконує strict=True load. Жодних custom CUDA extensions або CPU fallback. Detector/inpainting/generator — окремі процеси; один patch на CUDA за раз. За відсутності holes inpainting не створюється.

Відмінності від stock local stage: detector holes обмежено hard face allowance ДО inpainting; broad mask >20% дозволеної шкіри відхиляється; пікселі поза holes копіюються з оригіналу точно; фінальна face alpha/strength застосовується від незмінного оригіналу. Combined generator отримує local-corrected ROI, не повторно змішаний результат повзунка. Local ROI обмежено 4 Мп.

### Згода / ваги / outputs

Local synthesis — окремий opt-in (`--allow-local-synthesis`, Windows dialog default No). Без нього немає local download/detector/inpainting. Згода попереджає про можливий вплив на родимки/веснянки; identity_marks_preserved=false. Немає гарантії їх захисту й немає прихованого дозволу через загальну згоду на parser. Користувач окремо погоджується з використанням джерела ваг; невідомі офіційні умови не оголошено дозволом/Apache для checkpoint.

Старий parser cache зберігається. Додатковий joint checkpoint — 227618450 bytes, SHA256 c9e1388b19d9334c90db08308c86de208f535920ee381ae8a9cb63484a78351a, pinned mirror 36bf4aa9b334957806b65f8eaf7a319aedd45dd3. SHA засвідчує mirror pointer, не офіційне походження/права. Можна вибрати вже наявний файл; джерело лише читається, невідповідний кеш не перезаписується. В ZIP немає ваг або приватних зображень. Streaming download має size cap, SHA, atomic no-overwrite publication і cleanup лише власного random .part. Source SHA/ROI передаються й перевіряються для кожного модельного процесу. Cancel preflight не запускає download/model.

Нові окремі comparison PNG: BLEND_35/70, LOCAL_35/70, MOTHER_35/70 (combined), DEFECTS (red proposed holes). За opt-out MOTHER залишається явно blend-only. Всі режими мають zero/outside-alpha/outside-ROI checks; local додатково outside-holes exact. Успіх execution не є quality acceptance. `.npy` — лише внутрішні файли, не потрібні для завантаження в чат.

## Перевірки та межі

Додані regressions: круглий не квадратний margin, skin corners колишнього ellipse-eye box, enclosed holes/open concavities, consent-before-I/O/model, checkpoint/cache/hash/no-overwrite, normalized tiling через шви й неповні native tiles, upstream thresholds, broad-mask rejection, no-defects no-model, invalid output ranges, strict one-network loading/nonchainable eval, model-stage ordering/SHA/ROI propagation, stop-before-inpainting on detector error, independent comparison outputs and byte-level isolation.

Ці тести математичні/контрактні та з mock loaders. **Фактичного local checkpoint у sandbox немає; реальний DetectionUNet/RetouchingNet forward із вагами та якість на фото не перевірені. Windows dialog тут не виконувався.** Попередній parser/blend user execution не є доказом нового local stage. Немає Photoshоp integration/QA або переможця серед моделей. Ніс/шия/body coverage не оголошено виправленими; цей пакет — face experiment.


## Підсумок перевірок

**468 passed, 2 skipped, 10 subtests passed** у повному Python suite; усі **24 JS-файли** та legacy HTTP smoke успішні. Новий local test module включено в pytest.ini, не лише запущено вручну. Окремий retouch subset: **119 passed**.

Приватна geometry-only перевірка на наданих argmax labels: structural support після erosion зріс із 23914 (boxes) до 26575 (contours) пікселів у 512-space. Для цього локального порівняння posterior штучно встановлено 1: це доказ зміни геометрії/покриття, **не** фактичний повторний parsing, не нова alpha з реальними ймовірностями і не оцінка якості local-моделей. Приватних fixtures у репозиторії немає.
