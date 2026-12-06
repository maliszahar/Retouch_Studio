# Retouch Photo Test 1.4.1

Експериментальна ретуш вибраної голови/шиї: окреме **ненейромережеве CPU-пом'якшення** текстури/дрібних темних ліній + optional neural local defects за згодою. Це не готова all-body ретуш і не інтеграція Photoshop. Оригінали та плагін2.0.35 не змінюються.

## Нове1.4.1: збереження робочого контексту

Тепер початкова рамка береться з останнього успішного локального запуску ТОГО САМОГО фото (SHA + розмір), якщо такий знайдено. **Залиште стару папку1.3.1 з results поряд із1.4.1. У вікні перевірте потрібну людину й підтвердьте знайдену рамку без перемальовування.** Для іншої людини її можна змінити.

Пошук read-only у поточній і сусідніх папках тесту, без обходу всього диска. Чужі фото, відмови, неповні/пошкоджені звіти та symlinks не використовуються. Історія НЕ є автоматичною згодою: потрібне нове підтвердження, потім новий parser inference і всі guards. Порогів .95/512 не знижено; це не гарантія проходження або виправлення якості parser. Якщо історії немає, буде звичайна початкова рамка.

У надісланому запуску1.4.0 було479strong seeds, тому до нової eye geometry/ретуші виконання не дійшло. Менша рамка не обов'язково краща: більше не радимо щоразу звужувати її навмання.

## Успадковано з1.4.0: маска біля повік

- Прибрано дозволений проміжок між оком і бровою: paired eye/brow convex envelope + незмінний disk6 захищає верхню повіку/макіяж. Діє для CPU і neural masks незалежно від checkbox. Це евристика, не гарантія розпізнавання всіх вій/повік.
- Дозволена шкіра під очима йде за нижнім контуром ока по колонках, а не за низом bounding box. Повертається лише додаткова erosion band, class1 p>=.8; all-feature margin6 та зовнішній силует збережені.
- Windows checkbox recovery тепер типово УВІМКНЕНИЙ; можна вимкнути. Neural correction не отримує нових дозволених ділянок. CLI вмикає recovery тільки явним `--refine-eye-skin`.
- Перевірка native alpha блокує будь-яке попадання в hard features. Старі diagnostic guard reports/PNG при відмові збережені; пороги .95/512 НЕ знижено.
- На ваших діагностичних PNG перевірено геометрію: відома верхня зелена смужка закрита, нижня дозволена смуга розширена. CPU replay виконано з консервативною alpha, без нової neural inference/local synthesis. Повний Windows1.4.1 ще не перевірений, якість ретуші не схвалена.

Успадковано швидкий ненейромережевий separable CPU filterv2, незалежні texture/fine-lines90/75 та optional neural defects за окремою згодою. Нових ваг або залежностей немає.

## Що реально перевірено

На тому самому приватному RGB crop з тією самою консервативною маскою старий CPU filter тривав приблизно19.4с, новий приблизно1.0с у sandbox. Це час ОДНОГО filter call, не Windows benchmark повного тесту. CPU PNG порівняно: ефект трохи сильніший, але складки біля виключених ділянок очей ще лишаються. Це не підтвердження готової якості. Попередній повний Windows1.2.1 працював; У реальному Windows1.3.0 інша, ширша по висоті рамка отримала guard skip (на confidence map лише294strong seeds проти потрібних512); eye refinement був вимкнений. Windows1.3.1 успішно виконав усі stages; Windows1.4.0 на іншій ROI зупинився на479/512seeds ДО eye guard; повний Windows1.4.1 ще не перевірений. Нову eye geometry перевірено на діагностичних PNG, не на новому19-class forward. `quality_validated=false`, `photoshop_tested=false`.

## Запуск Windows

1. Розпакуйте нову папку `Retouch_Photo_Test_1.4.1` поруч із наявною `Retouch_Photo_Test_1.3.1`, де збережено `results`. Не поверх плагіна або старого тесту.
2. Закрийте Photoshop/Skin Compare/інші AI-тести, зупиніть рушій через `STOP_LOCAL_ENGINE.bat`.
3. Запустіть `START_PHOTO_TEST.bat` (Windows PowerShell5.1). Виберіть наявний `pytorch_model.pt`. Нічого перевстановлювати не треба.
4. Параметри0..100: текстура90, дрібні темні лінії75. Виходи35%/70% застосовують загальну силу один раз від оригіналу. Зміна двох параметрів перераховує оператор, не лише opacity. Checkbox під очима типово увімкнений для перевіреної на PNG нової геометрії; його можна вимкнути. Це не гарантія захисту всіх вій/повік при помилкових semantic labels.
5. Окремо дозвольте або відхиліть local neural synthesis. "Ні" означає без local checkpoint/detector/inpainting. "Так" може змінити identity marks. Пороги детектора не знижено.
6. Виберіть локальне RGB/sRGB фото, підтвердьте рамку голови/шиї потрібної людини, без сусідніх людей. ROI128x128..4Мп, повне фото до40Мп. Це вибір рамки, не face recognition або визначення віку/статі. SHA фото перевіряється перед етапами.
7. Результати зберігаються у новій папці `results`. Для оцінки: `RESULT.txt`, `BEFORE.png`, `MOTHER_35.png`, `MOTHER_70.png`, `SOFTEN_70.png`, `PROTECTION.png`; для local також `DEFECTS.png`. При проблемі нової маски додатково `PARSING_LABELS.png`/`SKIN_CONFIDENCE.png`. `.npy`, ваги, ZIP у чат не потрібні.

## Результати та послідовність

- `BEFORE.png`: native crop оригіналу.
- `PROTECTION.png`: зелене позначає дозвіл CPU softening, не гарантовано правильну сегментацію. Face/nose/connected ears-neck усередині підтвердженої ROI; очі/брови/губи/рот/волосся/окуляри/прикраси/фон виключені. Руки/ноги/тіло поки не підключені до accepted person/skin masks. Новий тест їх не замінює.
- `SOFTEN_35/70.png`: лише CPU stage.
- `MOTHER_35/70.png`: CPU після consented local target, інакше дорівнює SOFTEN. Старий ABPN blend не є входом цього фільтра.
- `LOCAL_35/70.png`, `DEFECTS.png`: optional local corrections, червоне не є доведеними дефектами.
- `BLEND_35/70.png`: ABPN tone/blend лише reference, без прихованого gain.
- `FULL_70.png`: повне фото, поза ROI RGB побітово незмінні.
- `RESULT.txt`: execution status, параметри, algorithm, `neural:false` для CPU, filter/save timings, bitwise checks. Success не означає прийняту якість.
- `.npy`: локальні службові float дані, не для завантаження в чат.

CPU parser -> CUDA blend reference -> optional CUDA detector -> optional CUDA inpainting -> CPU softening. Кожен етап окремий короткоживучий процес, попередній завершується перед наступним. Кеш незалежний; тест не лишає моделі у VRAM. Float targets збережено до single final quantization, alpha/global strength не множаться двічі. Колір/shape не змінюються навмисно, проте природність потребує візуальної оцінки.

## Середовище і ваги

Нових pip-залежностей/ваг для CPU softening немає. Runtime наявного Skin Compare1.0.0 використовується без інсталяцій. Кеш `D:\model AI fotoshop\retouch_photo_test_1.0.0` збережено. SAM/Sapiens та плагін2.0.35 не перебудовуються.

- BiSeNet parser (~55МБ): https://github.com/yakhyo/face-parsing , код MIT, CelebAMask-HQ має окремі умови. `resnet18.pt`: 55361505bytes, SHA256 `18c44e06b77e47da86fe2b48fac78e0ccbd0b5241c829f9487ebf7fd4a6389e6`.
- Generator: `pytorch_model.pt`, 53646276bytes, SHA256 `760d0c0b95c4e0a692165677fe2b82dbdf8fbbd4a3780ca966599c627b082993`.
- Local, тільки за згодою: `joint_20210926.pth`, 227618450bytes, SHA256 `c9e1388b19d9334c90db08308c86de208f535920ee381ae8a9cb63484a78351a`. Використовуються наявні ваги поруч із generator/у кеші або вибір файла. Pinned mirror https://github.com/aoguai/skin-retouching-onnxruntime/raw/36bf4aa9b334957806b65f8eaf7a319aedd45dd3/joint_20210926.pth .
- Original model card: https://modelscope.cn/models/damo/cv_unet_skin_retouching_torch/summary . ModelScope code Apache-2.0 не дорівнює ліцензії ваг. Офіційне походження/умови ваг напряму не підтверджені в sandbox; SHA mirror засвідчує байти, не права/еквівалентність. Використовуйте за умовами джерел. Наявні файли з невірним hash не перезаписуються.

Фото/EXIF/GPS/приватних звітів/ваг у ZIP немає. Нові PNG без EXIF/GPS, upload немає. Untagged RGB трактується як sRGB; AdobeRGB/ProPhoto/CMYK мовчки не конвертуються. Старі ZIP/оригінали не перезаписуються. Докладні перевірки/обмеження: `TESTING_1.4.1_uk.md`.
