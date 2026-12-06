# Photo Test 1.1.1 — точність без удаваного quality success

Реальний звіт 1.1.0 підтвердив GPU detector/inpainting strict loads (63/76 tensors), один inpainting tile, завершення кожного процесу й ізоляцію. Detector знайшов 15 native pixels із дозволених 46568. LOCAL_70 побітово тотожний BEFORE, combined vs blend-only має лише 13 pixels з delta 1/255. Це незалежно перевірено на прикріплених PNG. Contour mask спрацювала, але потрібного visible local effect немає. Докладніше: research/retouch/PHOTO_QA_1.1.0_uk.md.

Виявлено інженерний недолік: local target і blend target квантувалися в RGB8 ДО allowance/strength. Це могло як прибрати малу реальну корекцію, так і завищити іншу через подвійне округлення. Без raw local target неможливо приписати саме цьому весь no-op у фактичному звіті; 15 detected pixels у будь-якому разі не є coverage усієї шкіри.

1.1.1:

- `inpaint_defects(return_unit=True)` повертає normalized float32. Нативний uint8/16 API лишився default для інших callers. Поза holes float target точно дорівнює normalized source; при no defects модель не завантажується.
- Нові `blend_unit` / `composite_unit` зберігають float target до одного фінального округлення у вихідну бітність. Нульова сила та пікселі поза allowance лишаються побітово незмінними; старі production-facing integer API не змінено.
- Combined generator отримує full-range uint16 adapter input, щоб не відкидати sub-8-bit local changes. Його field застосовується до початкового float local target, не до округленої копії. Це не повністю float input adapter: є явно задокументоване uint16 округлення лише на вході generator, не RGB8 target quantization.
- Local TXT містить raw max delta в одиницях RGB8, кількість pixels понад пів-LSB, output_effect для requested70 та explicit no-visible-effect notice у загальному звіті. Execution status success не прирівнюється до quality_validated.
- Риси/маска/пороги .35/.5/max20%/окрема згода на синтез/weights_only/strict/no-overwrite/cache/послідовні короткоживучі процеси лишаються.

Нові regressions: приклад корекції 1.49/255, яку старе округлення стирало після alpha×strength, але одноразове округлення зберігає; float blend без early round; zero/outside-alpha invariants у uint8/uint16; invalid float ranges; no-holes float no-model; наскрізний mocked local→combined із float target та uint16 input adapter. Це contract tests, не новий реальний GPU forward.

Походження архітектур: ModelScope commit d5e038e15ac9166ba23091c07265b165b8b5543e (Apache-2.0 код), mirror joint checkpoint pointer на commit36bf4aa9b334957806b65f8eaf7a319aedd45dd3 (227618450 bytes, SHA256 c9e1388b19d9334c90db08308c86de208f535920ee381ae8a9cb63484a78351a). Умови ваг окремі; SHA не доводить офіційне походження/права. Нових ваг/залежностей/приватних fixtures немає. Новий local stage виконувався лише у користувача у 1.1.0; actual 1.1.1 на фото/Windows ще не перевірено. Якості/Photoshop integration не схвалено. Старі ZIP і плагін 2.0.35 не перезаписано.

Регресія: **478 passed, 2 skipped, 10 subtests passed** у повному suite, усі24JS/legacy HTTP smoke успішні; retouch subset129tests. Нова перевірка no-visible-effect notice не прирівнює execution success до прийняття якості.
