# Photo Test 1.1.0 — фактичний local forward, але локальний RGB8 no-op

Користувач надав успішний звіт 1.1.0 та PNG combined/local/blend/protection/defects. Приватні зображення/звіт/маски до репозиторію не включаються.

## Підтверджене виконання на ПК користувача

- Режим `abpn_local_and_blend_no_whitening`, local synthesis consent true.
- Parsing із semantic contours, не boxes: main skin 40789 pixels512-space, після feature contours34957, erosion26575, native allowed46568 (проти42013 у1.0.3). Прямокутні вирізи на наданому PROTECTION усунуто; contour protection ще не доводить повного coverage носа/шиї/тіла.
- DetectionUNet: strict63tensors, CUDA RTX5060Ti, 15 native detector pixels (0.03221% дозволених), ~5867ms load/run/save, peak439.2MiB.
- RetouchingNet: strict76tensors, CUDA, один tile, outside-holes bitwise true, ~5356.5ms load/run/save, peak372.1MiB.
- Blend baseline:3810.3ms; combined5574.2ms (обидва включають load/save). Generator peak653.3MiB allocated/792reserved.
- Усі model-child exits і zero/outside-alpha/outside-ROI checks успішні за звітом. `quality_validated=false` та `photoshop_tested=false` залишаються правильними.

## Незалежне порівняння PNG

Порівняно з попереднім BEFORE того самого незміненого джерела/ROI; розмір усіх crops620×740. Без resize/re-encoding.

| Файл | Changed pixels vs BEFORE | Max channel delta RGB8 | Mean absolute channel delta |
|---|---:|---:|---:|
| LOCAL_70 | 0 | 0 | 0 |
| BLEND_70 | 27901 | 6 | 0.038089945 |
| combined MOTHER_70 | 27899 | 6 | 0.038087765 |

Combined vs blend-only: **13pixels, максимум1/255**. Local RGB8 output побітово дорівнює BEFORE, попри фактичний inpainting forward. На DEFECTS видно лише дрібні точки; detector не пропонує загальне пом'якшення текстури.

Це не failure завантаження ваг/strict compatibility/CUDA або pipeline ordering. **Це недостатній видимий результат цього підходу на цьому кадрі.** Не послаблювати detector thresholds заради чисел і не множити blend-map необмеженим gain, не оголошувати модель переможцем.

## Виявлений дефект точності й межі висновку

У1.1.0 local target та blend target округлювалися в uint8 до final allowance/strength. Подвійне округлення може стерти або завищити корекції біля 1LSB. У1.1.1 це виправлено normalized float target + single final native quantization. Combined adapter input — uint16, field застосовується до початкового float local target. Додано raw delta/no-visible-change reporting.

У наданих файлах немає raw local target і точних float holes/allowance, тому **не можна довести, що саме округлення спричинило весь actual local no-op**. Навіть після precision fix detector support лишається15pixels: це не зробить модель глобальним ретушером шкіри. Новий запуск того самого кадру лише заради доказу «сильнішого ефекту» не потрібен; покращення не обіцяне.

Для вибору наступного алгоритму треба розрізняти точкові дефекти та бажане загальне пом'якшення текстури/дрібних складок. Успіх blemish detector на чистому фото не має штучно створювати зміну всюди. Наявний second candidate RetouchFormer усе ще без виявленої LICENSE у перевіреному офіційному repo, тому його код/ваги не додано як нібито дозволені. Перевірений MIT metadata іншого VRetouchEr repo не є дозволом на RetouchFormer і не доказом придатності video-мережі до still image; нового кандидата без port/rights/inference не оголошено готовим.

Плагін2.0.35, accepted masks, SAM/Sapiens/ласо та старі пакети незмінні. Це face experiment, не Photoshop integration і не підтвердження пор/родимок/complete-skin coverage.
