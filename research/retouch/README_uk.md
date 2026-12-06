# Пошук моделей для ретушування — 2026-12-03

## Рішення цього етапу

Для **першої окремої перевірки** обрати ModelScope skin-retouching на основі ідеї ABPN: порівняти його blend-map вирівнювання, локальне усунення дефектів та їх поєднання. Другий кандидат — RetouchFormer, але спочатку потрібні уточнення прав на код/ваги та перевірка сумісності. BiSeNet face parsing — допоміжний кандидат для масок захисту обличчя, **не третій ретушер**.

Це пріоритет інженерної перевірки, **не доведений рейтинг якості**. Ваги нових кандидатів не завантажувалися, inference не виконувався, Windows/RTX/Photoshop не тестувалися. Розмір checkpoint не є вимірюванням VRAM. Поточний плагін 2.0.35, SAM/Sapiens2/ласо/шари та робочі середовища не змінено.

Користувач дозволив розглядати некомерційні моделі для особистого використання. Це не робить відсутню ліцензію дозволом і не скасовує інші прямі обмеження. Публічність GitHub/Hugging Face також не дає автоматичного права копіювати чи розповсюджувати ваги.

Точні commits, metadata checkpoint та стан перевірки: `candidates_2026-12-03.json`.

## 1. ModelScope skin retouching / ABPN — перший практичний кандидат

Перевірено код офіційного `modelscope/modelscope` commit `d5e038e15ac9166ba23091c07265b165b8b5543e`, файл `modelscope/pipelines/cv/skin_retouching_pipeline.py`. Самі автори ABPN посилаються на ModelScope як на опубліковане застосування їхньої ідеї blend layers для шкіри. Не слід плутати їхній CRHD-3K **cloth** dataset із ліцензією ваг для шкіри.

В офіційному pipeline є окремі етапи:

- UNet, що прогнозує поле корекції на face ROI 512×512. Поле масштабується назад до ROI й застосовується до вихідних пікселів; це не просто підміна оригіналу збільшеною 512-картинкою.
- Окремий детектор локальних дефектів та inpainting-мережа. Inpainting **синтезує вміст**, тому не можна обіцяти незмінність родимок чи текстури без тестів і захисних масок.
- Whitening: у stock pipeline увімкнений. Для нашої природної ретуші його треба **явно вимкнути**, а не переносити default 0.8.

Математика blend-map етапу, переказана з офіційного коду: для RGB, нормованого до 0–1, поле `m` і сила `s` дають `m_s = clamp(0.5 + s*(m-0.5),0,1)`; корекція `F(I,m_s) = (1-2*m_s)*I² + 2*m_s*I`. При нульовій силі це алгебраїчно I, але в реалізації потрібен **явний zero-strength fast path** для побітового no-op без похибки float/квантування.

Чому варто почати тут: можна розділити прибирання дефектів і загальне вирівнювання, перевіряти їх незалежно, контролювати силу, не починати з LLM/дифузійної перебудови обличчя. Це аргумент з архітектури, а не виміряна перевага.

Є стороння ONNXRuntime-адаптація `aoguai/skin-retouching-onnxruntime`, переглянута на commit `36bf4aa9b334957806b65f8eaf7a319aedd45dd3`. Її не слід рахувати іншою нейромережею. Перевірено лише Git LFS pointers: `pytorch_model.pt` — 53 646 276 байт; `joint_20210926.pth` — 227 618 450 байт. Реальні ваги не отримані, їхню тотожність офіційному розповсюдженню не підтверджено. Дзеркало посилається на Apache-2.0 у model card; оригінальні умови ваг ще потрібно перевірити безпосередньо.

Не встановлювати весь ModelScope/TensorFlow в середовище SAM або Skin Compare. Для проби потрібен мінімальний ізольований адаптер; експорт ONNX має пройти числове порівняння з оригінальним PyTorch до будь-яких заяв про еквівалентність.

## 2. RetouchFormer — релевантний, але не готовий Windows-пакет

Офіційний repo `Davidcoach/RetouchFormer_AAAI_24`, commit `1a40a2eb594cadb33de2ca812d020f62e496df3c`. Переглянуто README, `img_retouching.py`, `requirements.txt`, dataset loader, GPEN/op-файли та дерево репозиторію.

Автор описує модель як локалізацію дефектів із синтезом чистої шкіри. Актуальний README **вже містить Hugging Face посилання** на `Davidscut/RetouchFormer/gen_best.pth`, поряд із резервним Baidu. Твердження старих пошукових snippets «тільки Baidu» застаріло. Наявність посилання не доводить, що checkpoint вдалося завантажити або що він має придатні умови використання.

Технічні перешкоди:

- Старий requirements містить Torch 1.13.1 / torchvision 0.14.1, DeepSpeed, bitsandbytes та великий супутній стек. Його не можна запускати поверх сучасного робочого CUDA 12.8 середовища RTX 5060 Ti. Це також не доводить, що вся ця залежність потрібна inference.
- GPEN-style op-файли містять custom C++/CUDA з Linux-only завантаженням, **але також мають native PyTorch fallback для інших платформ**. Переглянуто обидва `fused_act.py` і `upfirdn2d.py`. Тому вимога компілятора CUDA на Windows не встановлена; потрібна перевірка фактичного native шляху на сучасному Torch, а не автоматична відмова від моделі чи видалення імпортів.
- Офіційний entrypoint використовує `torch.load` без явного `weights_only=True`. Для нашого тесту неприпустиме виконання довільного pickle-коду з checkpoint.
- У переглянутому дереві не знайдено окремого LICENSE/LICENCE. Тому умови коду, включно зі сторонніми компонентами, і ваг позначені **не з’ясованими**, а не «безкоштовні, значить можна все».
- Номінальний масштаб — 512; доказу збереження пор на 24-мегапіксельному оригіналі немає.

Навчальний dataset для перевірки готової моделі завантажувати не потрібно. README містить інструкції навчання; вони не є необхідними кроками доступу до inference.

## 3. BiSeNet face parsing — захист деталей обличчя

Переглянуто `yakhyo/face-parsing` commit `86a034bcc954bbf97d06c06ad644dff159676417`, ONNX inference та LICENSE. Є 19-класова розмітка обличчя, RGB/ImageNet 512×512. GitHub release API для тега `weights` повідомляє розміри й SHA-256 для ResNet18/34 ONNX; значення збережені в JSON. Файли ще не завантажені й не виконані.

Модель потрібна для окремих масок очей, брів, губ, окулярів і волосся. Це не гарантований захист на профілі/перекриттях і **не окремий детектор бороди**. Потрібні правильна прив’язка обличчя до вибраної людини, координатне перетворення до оригіналу й консервативний режим при ненадійній розмітці. Код MIT; походження навчальних даних/умови ваг перевіряються окремо. Не потрібні face recognition, автоматичне визначення статі чи віку.

## Резерв: RetouchGPT

Офіційний repo `Davidcoach/RetouchGPT`, commit `add61317ed210f26bc395a02fe660580f7b87ccb`: текстово керована ретуш, додатковий LLM і checkpoint через Baidu у поточному README. Repo має MIT LICENSE, але це не автоматична ліцензія на всі додаткові ваги. Не обирати першою ітерацією без доказу потрібності цієї складності; VRAM/час не виміряні.

DiffRetouch/PPR10K — інший акцент: стиль, колір, експозиція фотографії. Не підміняти ними локальне прибирання прищів. Так само не підміняти ретуш генеративною реставрацією чи заміною обличчя.

## Для тіла — окрема перевірка, не перенесення назви

Наявні Sapiens2-маски відкритої шкіри допомагають обмежувати ефект, але не доводять придатність face retoucher для живота, кистей або ніг. Перший контрольований варіант для тіла — окреме м’яке вирівнювання низькочастотного тону зі збереженням високочастотного залишку, як **не нейромережевий baseline**, а не готова гарантовано краща ретуш. Локальне видалення дефектів тіла треба перевіряти окремо. Не запускати face generator на всій людині з обіцянкою, що він навчений для всіх зон.

## Контракт майбутнього ізольованого тесту

Порівняти на тих самих зонах оригінального RGB: baseline без нейромережі, ABPN blend-map, ABPN локальні дефекти, ABPN разом; RetouchFormer додати після вирішення його blockers. Не оголошувати ці режими різними незалежними моделями. Зберігати поточні person/skin masks лише як обмеження, не змінювати їх задля красивішого результату.

Обов’язкові перевірки: нульова сила побітово дорівнює оригіналу; поза effect alpha немає жодних змін; сусідня людина незмінна; очі/брови/губи/волосся/борода захищені відповідно до доступної розмітки; родимки/веснянки не видаляються без окремого вибору; пори й природні складки оцінюються при 100%; немає зміни геометрії або небажаного вибілювання; мале/профільне/перекрите обличчя не обробляється мовчки ненадійною маскою. Недостатня впевненість має дати явний статус, а не хибний «готово».

Для неруйнівної композиції: `C = I + A*s*(R-I)`, де I — незмінний оригінал, R — результат відповідного етапу, A — обмеження вибраної людини/зони із захистом. Перевіряти, щоб повторний рух повзунка не подавав уже згладжений результат повторно. Силу моделей порівнювати візуально, а не вважати «0.5» однаковим ефектом у всіх методів.

Окремі результати для кожної людини/зони, stable ID, stale-result guards, native coordinates, undo. Моделі послідовно в короткоживучих процесах; завершення процесу до наступного запуску; 60 с idle для решти кешованих моделей. Фото й маски не скидати через unload. До успішної проби не випускати новий плагін і не замінювати працюючу 2.0.35.

## Першоджерела

- https://github.com/modelscope/modelscope/blob/d5e038e15ac9166ba23091c07265b165b8b5543e/modelscope/pipelines/cv/skin_retouching_pipeline.py
- https://github.com/youngLBW/CRHD-3K/blob/80176defe4a0d243fc737a6acb3ca2426ddddbc7/README.md
- https://github.com/aoguai/skin-retouching-onnxruntime/tree/36bf4aa9b334957806b65f8eaf7a319aedd45dd3
- https://github.com/Davidcoach/RetouchFormer_AAAI_24/tree/1a40a2eb594cadb33de2ca812d020f62e496df3c
- https://github.com/Davidcoach/RetouchGPT/tree/add61317ed210f26bc395a02fe660580f7b87ccb
- https://github.com/yakhyo/face-parsing/tree/86a034bcc954bbf97d06c06ad644dff159676417
- https://github.com/yakhyo/face-parsing/releases/tag/weights


## Оновлення після реального звіту користувача

Початковий стан «жодного inference» вище є історичним. Тепер надано успішний **Retouch Weights Check 1.0.0 / RESULT.txt** із Windows користувача: очікуваний SHA generator, 136 tensors strict load, FP32 synthetic 512×512 forward на RTX 5060 Ti за 2894.8 ms, процес завершився. Ваги не завантажувалися до sandbox. Це ще не якість на фото й не Photoshop-тест. Деталі та межі свідчення — `VALIDATION_GPU_uk.md`.

Користувач вибрав маму для першого фото-тесту. Пакет `tools/retouch_photo_test` робить контрольований локальний probe тільки для точно погодженого оригіналу, з CPU parsing / exit / CUDA retouch / exit, двома силами та PNG/TXT для перегляду. Немає загального face detector, готового per-person Photoshop-етапу чи доведеного захисту родимок/бороди. Плагін/моделі SAM/Sapiens не замінюються.


### Локальне фото: виправлення шляху тестування

Звіт Photo Test 1.0.0 зупинився на `wrong_photo` до моделей; візуального результату ще немає. Спроба повернути еталон через тимчасове sandbox-посилання дала 502 / sandbox not found. Це не проблема CUDA й не підстава публікувати приватне фото у GitHub. **Photo Test 1.0.1** замінює вимогу конкретної копії на локальне вікно вибору/підтвердження голови мами. Після згоди обидва модельні процеси перевіряють SHA локального джерела й явно обрану native рамку. До згоди моделі не запускаються; cancel не запускає downloader. Завантажувати фото з чату більше не потрібно. Немає автоматичної ідентифікації обличчя або зміни прийнятих масок людей. Код/протокол перевірені; Windows/Tk/BiSeNet/ABPN visual QA ще очікується.


### Photo Test 1.0.2: feature presence не дорівнює дозволу на ретуш

Користувач успішно пройшов локальний Windows/Tk вибір у 1.0.1 та реальний CPU BiSeNet parsing (strict checkpoint, 285.5 ms). Наступний guard хибно відхилив класи 2/3/5 через поріг posterior >=0.9, хоча на наданій argmax-розмітці всі потрібні риси є. CUDA photo-retouch **не запускався**. Тому немає результату ABPN на фото або візуально підтвердженої якості.

1.0.2 розділяє наявність рис (зв'язні semantic-компоненти + евристична геометрія) та дозвіл ефекту (як і раніше, лише skin posterior >=0.95). Додатково захищено повні feature boxes з запасом перед erosion/feather. Відсутні/уривчасті риси та неправдоподібна геометрія лишаються explicit skip; це не калібрований face/pose detector. На приватній argmax-розмітці користувача геометрія проходить, але початкових ймовірностей у sandbox немає, тому повний gate/alpha на цьому фото не перевірені. Повторний запуск 1.0.2 потрібен для фото-результату. ZIP не містить приватних даних, кеш parser та старі пакети/плагін незмінні. Регресія: 432 passed, 2 skipped, 10 subtests + 24 JS/HTTP; нові тести слабких feature posteriors/skin threshold/components/layout/hard boxes/native projection. Деталі: `tools/retouch_photo_test/TESTING_1.0.2_uk.md`.


### Photo Test 1.0.3: розрізнені confidence islands не є semantic support

У реальному звіті 1.0.2 CPU BiSeNet успішний (342.8 ms), feature presence/geometry успішні, strong skin p>=0.95 — 2067 пікселів. Наступний guard повернув `empty_protected_face_skin`: жорсткий confidence threshold + виключення + erosion обнулили alpha. ABPN на фото знову **не запускався**. Попередні p(skin)=1 fixtures не відтворювали цього типу дефекту.

1.0.3 розділяє структурний semantic support та confidence weight. Erosion/inward feather застосовуються до найбільшої зв'язної semantic skin-компоненти з feature box exclusions. Вимога >=512 strong p>=0.95 seeds у ній збережена, але **0.95 більше не є per-pixel дозволом**: p<=0.5 дає 0, між 0.5 та 0.95 — smoothstep attenuation, зі згладжуванням лише вниз. Немає dilation/hole-fill/цілої ROI як fallback. Впевненість моделей не вважається каліброваною; це зміна експериментальної політики. Пікселі поза alpha/ROI лишаються побітово незмінними, прийняті person/skin masks не змінюються.

Новий локальний `SKIN_CONFIDENCE.png` (16-bit grayscale p(skin), 512×512, без EXIF) та проміжні площі/quantiles у TXT дають змогу відрізнити semantic/feature/erosion/confidence failure. Це viewable probability image, не checkpoint/tensor upload. Користувач вирішує, чи прикріпляти його; автоматичного upload немає.

У sandbox відтворено тип збою на синтетичних sparse strong seeds та окремо на приватній реальній argmax-геометрії з **штучними** posteriors. Це **не повний повторний parsing**: release-weights download недоступний через мережу, git blob — лише LFS pointer; фактичних probability maps у наданих файлах немає. Якість ABPN/coverage на фото/Photoshop не підтверджені. Окремий 1.0.3 ZIP не змінює старі пакети/плагін/кеш parser/середовища. Регресія: 442 passed, 2 skipped, 10 subtests + 24 JS/HTTP. Деталі: `tools/retouch_photo_test/TESTING_1.0.3_uk.md`.


### Отримано реальний photo-retouch результат 1.0.3

CPU parsing та CUDA ABPN blend-only на фото користувача нарешті успішні; усі exit/isolation checks пройдені. Отримано PNG до/35%/70%/protection. Незалежний RGB8 diff: максимальна зміна каналу лише 2/255 при 35% і 4/255 при 70%, у 90% змінених пікселів — не більше 1/255. Візуально ефект дуже слабкий; protection має прямокутні виключення, шия/ніс не покриті поточною політикою. **Execution success не є quality acceptance**: blend-only у поточному вигляді до плагіна не інтегруємо. Деталі/числа/межі: [PHOTO_QA_1.0.3_uk.md](PHOTO_QA_1.0.3_uk.md). Приватні фото не публікуються; нового ZIP для цього висновку немає.


### Photo Test 1.1.0: реалізовано контурний захист і local-stage adapter

Після QA користувач прямо попросив виконувати виправлення без проміжних зупинок на плані; необхідні уточнення ставити лише якщо вони блокують роботу. Це зафіксовано в кореневому `AGENTS.md` разом зі standing constraints.

Feature boxes замінено hole-filled semantic contours + disk radius 6; erosion/feather/geometry/confidence policy збережено. У приватному geometry-only порівнянні (штучні posteriors=1) structural support 512-space збільшився з 23914 до 26575 без відкриття рис. Ніс/шия/body не оголошено готовими.

Додано `retouch_local.py` та мінімальні Apache-2.0 vendor-архітектури DetectionUNet/RetouchingNet із pinned ModelScope source. Реалізовано strict weights_only loading `joint_20210926.pth`, detector 768 RGB [-1,1], upstream .35/.5 policy, allowance-clipped holes, один 512px tile +32px context за раз, точний outside-hole restore, окремі detector/inpainting/generator child processes та independent BLEND/LOCAL/combined PNG. Broad defect support >20% allowed skin відхиляється; no-defects — явний no-op без inpainting load. Whitening/ModelScope/TensorFlow/dependency updates відсутні.

Local synthesis має **окрему** згоду (Windows default No) з попередженням про родимки/веснянки. Без неї немає local download або local inference. Read-only reuse вибраного/сусіднього checkpoint або consented ~228MB pinned mirror download із SHA, cap, no-overwrite і own-part cleanup. Офіційні умови ваг/тотожність mirror оригіналу напряму ще не підтверджені; Apache-2.0 code license не оголошено правами на ваги.

**Нові local checkpoint forward/Windows dialog/visual quality ще не виконані в sandbox.** Це реалізований ізольований кандидат, не визнаний переможець чи Photoshop integration. Регресії: 468 passed, 2 skipped, 10 subtests +24 JS/HTTP; retouch subset119. Окремий пакет `Retouch_Photo_Test_1.1.0.zip`; плагін 2.0.35, старі ZIP, SAM/Sapiens/маски не змінено. Інструкції й source provenance: `tools/retouch_photo_test/{README_uk.md,TESTING_1.1.0_uk.md}`.


### Фактичний 1.1.0: local мережі запустилися, visible local effect відсутній

Отримано real-user RESULT + PNG. Detection/inpainting strict63/76 tensors на CUDA успішні, один patch; detector support лише15pixels. LOCAL_70 побітово тотожний BEFORE; combined vs BLEND_70 — лише13pixels з delta1/255. Contours native support46568, прямокутні вирізи усунено. Це не weight/CUDA/ordering failure, але якість для інтеграції не прийнята. Деталі/числа: [PHOTO_QA_1.1.0_uk.md](PHOTO_QA_1.1.0_uk.md).

У1.1.1 виправлено передчасне RGB8 округлення до alpha/strength: float local targets та float blend/composition до фінального native rounding, з uint16 input adapter лише для combined generator. Старі integer API лишаються. Додано raw delta та явний no-visible-local-effect notice; threshold/support/моделі/маски не послаблюються. Raw actual local target не надано, тому весь фактичний no-op не можна приписати округленню, а15-pixel detector не стане від precision fix глобальним skin smoother. Новий запуск того самого кадру лише заради «видимої ретуші» не обіцяє користі. Регресія478passed/2skipped/10subtests+24JS/HTTP; retouch subset129. Окремий ZIP1.1.1 з тими самими вагами; плагін/старі ZIP/приватні фото не змінено/не опубліковано.


### Уточнена мета → Photo Test1.2.0: явний texture/fine-line етап

Користувач вибрав помітне пом’якшення текстури й дрібних зморшок по всій шкірі разом із прибиранням дефектів. Рішення записано в AGENTS.md — не перепитувати його знову.

Додано автономний **ненейромережевий** CPU operator `retouch_texture.py`: mask-normalized bilateral mean на двох native scales, attenuation fine residual та capped dark mid-band relief, high-contrast guard, float composition. Це не нова AI-модель, не AI fallback і не доведений wrinkle detector. Texture/fine-lines — незалежні0…100 controls у Windows launcher (90/75 defaults); outputs35/70 від незмінного source. Local defects залишаються окремою consented DetectionUNet/RetouchingNet моделлю; її пороги не знижено. Новий MOTHER=soften(local-corrected абоoriginal), BLEND лишається reference без прихованого gain. GPU моделі вивантажуються перед CPU soften.

Новий ЯВНИЙ mask mode додає connected nose/ears/neck до face skin у підтвердженій ROI. Eyes/brows/lips/hair/accessories/background виключені contour+round margin+erosion; geometry/strong-class1 seed gate збережені, confidence weighting — union skin probabilities. Окремий model_allowance є intersection legacy face-only та extended alpha: face neural models не переносяться на шию. Це **не whole-body Photoshop retouch**: руки/ноги/живіт потребують прийнятих Sapiens/person masks; вони не змінювалися.

На приватному source виконано справжній CPU preview з консервативним alpha_lower, отриманим із попереднього RGB8 PROTECTION за контрактом overlay. Немає повторного BiSeNet/local inference або вигаданої нової маски. Preview face-only, без невідомого raw local target і без нового nose/neck coverage. При70%36863changed pixels,max7/255; outside-alpha bitwise true. Приватні файли лишаються в ignored artifacts, не в Git/ZIP. Повний Windows1.2.0/нові zone probabilities/нейро+CPU результат на фото ще не виконані, quality_validated/photoshop_tested лишаютьсяfalse. Регресія499passed/2skipped/10subtests+24JS/HTTP, retouch subset150. Нових залежностей/ваг/змін плагіна2.0.35 немає. Інструкції/межі: tools/retouch_photo_test/README_uk.md та TESTING_1.2.0_uk.md.


### Photo Test1.2.1: виправлено Windows launcher parser error

Користувач отримав `Unexpected token якшення` у новому strength dialog1.2.0: U+2019 у single-quoted PowerShell рядку закривав його. Моделі не запускалися. У всіх5рядках/6апострофах launcher застосовано escaped ASCII quote (`Пом''якшення`, `пов''язану`); BOM/CRLF/алгоритм/ваги/кеш/середовища незмінні. Пакувальник тепер відхиляє всі4smart delimiters ДО відкриття вихідного ZIP; regressions перевіряють guard/no-overwrite/версію receipt. Додаткова dev-only tree-sitter grammar перевірка після нормалізації Windows smart-quote semantics відтворює старий failure і не має syntax errors на виправленому source. Це не Microsoft PS/WinForms execution; UI/якість1.2.1 ще очікуються. Регресія504passed/2skipped/10subtests+24JS/HTTP; photo module50passed. Окремий ZIP1.2.1, старий1.2.0 та плагін2.0.35 незмінні, перевстановлення не потрібне.


### Photo Test1.3.0: CPU speed, dark lines, opt-in under-eye band

Реалізовано symmetric separable bilateral approximation та authorized-support bounding box без ресайзу. Історичний full2D backend доступний для порівняння. Fine-lines незалежно додає positive fine residual та two-sided coherent dark-ridge relief; lighting steps/isolated point не приймаються за лінію в regression. Це ненейромережевий оператор, не гарантований identity-mark detector.

Реальний CPU-only preview на надісланому private crop з консервативною alpha lower bound із rounded overlay: старий filter близько19.4с, новий близько1.0с у тому самому sandbox. Це не full Windows benchmark. Поза support точні RGB, оригінал незмінний. PNG переглянуто: пом'якшення трохи сильніше, але складки біля виключеної eye-zone залишаються. Не оголошувати accepted quality/all-skin completion. Приватні фото/preview/report/alpha поза Git та ZIP; neural local target у цьому порівнянні не використовувався.

Окремий **DEFAULT-OFF** checkbox/CLI `--refine-eye-skin`: повертає лише додаткову erosion4 band нижче semantic eyes, зберігаючи усі feature exclusions disk6, main connected skin та outer erosion. Class1 p>=.8, band18, geometry gates залишені. Немає lash/eyelid detector. Справжня нова маска на фото не перевірена: sandbox безTorch/CUDA, спроба official ONNX asset через API завершилася EOF на redirect. Synthetic tests не підміняють цю прогалину. Neural allowance навмисно перетинається зі СТАРИМ CPU guard та новим, тому opt-in не розширює synthesis permissions. Реальна Windows1.3.0/Photoshop QA ще не виконана, quality_validated/photoshop_tested=false.

PowerShell target5.1/BOM, BAT CRLF, escaped ASCII apostrophes та package guard збережені; додано BOM/hiddenUnicode/типографські тире checks. Немає нових runtime deps/ваг. Інтеграція плагіна/SAM/Sapiens/ласо/masks/transfer/undo/idle unload не змінені. Старі ZIP не перезаписуються. Докладно: tools/retouch_photo_test/TESTING_1.3.0_uk.md.


### Photo Test1.3.1: guard skip evidence, без послаблення захисту

Реальний Windows1.3.0 зупинився на parse, eye refinement=false; CPU/нейронна ретуш не виконувалася. Надісланий private uint16 SKIN_CONFIDENCE має294p>=.95 на ВСІЙ карті; межі похибки quantization не змінюють цей count. Отже, вимога512strong seeds у face component не може виконатись. Без19-class probabilities не стверджуємо, що раніша layout/feature перевірка не могла теж відмовити. Нова вища ROI зменшує відносний face scale, а current preprocessing nonuniform resize до512; це можливі чинники, не доведена єдина причина. Не знижувати .95/512 blindly і не видавати grayscale class1 confidence за extended final allowance.

Виправлено конкретний diagnostic bug: face_guard_skipped кидався раніше запису parser_guard/local_model_guard та BEFORE/PROTECTION/PARSING_LABELS. Тепер numpy/Pillow finish_parsing зберігає всі потрібні guard reasons/counts/layout та diagnostic PNG ДО error. Usable CPU/model .npy лише після всіх gates. Actual inference timing відокремлено від finalization. Report містить ROI shape/aspect та чесний resize transform. Пороги/geometry/mask algorithm/consent/CPU filter1.3.0 не змінені; same uncertain input усе ще законно skip. Новий ZIP1.3.1 є diagnostic patch, не доказ вирішення coverage або якості.

535passed/2skipped/10subtests+24JS/HTTP, photo/foundation148passed. Synthetic294seed, CPU/model/legacy/empty-intersection fail-stop та success masks перевірено безTorch. Реальний Windows1.3.1 не виконаний, quality_validated/photoshop_tested=false. Усі private PNG/TXT поза Git/ZIP; старі ZIP/плагін/середовища/маски незмінні.


### Photo Test1.4.0: eye/brow envelope та contour-based under-eye band

Реальна проблема: semantic eye не описує всю верхню повіку/макіяж; окремі eye/brow disk margins залишали діагональну дозволену смужку. Новий paired convex envelope закриває цей проміжок у CPU та neural masks, незалежно від recovery. Band під оком тепер слідує per-column lower eye contour, не flat bbox bottom. Core disk6, outer erosion, p1>=.8 та global.95/512 gates збережені. Native hard-feature alpha перевіряється на нуль; invalid/degenerate geometry дає skip. Це heuristic, не trained lash detector.

Користувач надіслав labels/confidence з останнього успішного запуску. Private label PNG nearest512/native roundtrip побітово точний; component boxes усіх7required classes та853seeds збігаються з RESULT. Тому реальна semantic geometry перевірена без нового parser forward. Повні19probabilities/rawlocal target відсутні. Private CPU preview використовує консервативні p1/old-alpha lower bounds, не вигадує інші probabilities, не підміняє p_zone=p1 у незмінених носі/шиї. При geometry changes lower bound перерахована; при unchanged geometry стара нижня alpha збережена. Це PNG replay, не новий MOTHER/neural+CPU pipeline.

Новий overlay та CPU output переглянуто: відома верхня смужка закрита, нижня дозволена смуга розширена. Hard upper-lid pixels та outside-support RGB точні. Зморшки залишаються, quality winner/full retouch не оголошені. Windows checkbox recovery тепер типово on; CLI потребує явного flag. Neural permissions не розширюються (intersection із НЕрозширеною CPU mask збережений). Full Windows1.4.0/Photoshop ще не виконані. quality_validated/photoshop_tested=false.

549passed/2skipped/10subtests+24JS/HTTP, targeted186passed. Регресії shifted eye/brow gap, curved eye corners, native isolation, invalid/degenerate geometry; PS5.1/BOM/ASCII quotes/BAT CRLF/package guards збережені. Немає нових runtime deps/ваг. Старі ZIP/плагін/середовища/accepted masks/ласо/transfer/undo не змінені. Private PNG/replay/report поза Git/ZIP. Докладно: tools/retouch_photo_test/TESTING_1.4.0_uk.md.


### Photo Test1.4.1: історія успішних рамок, без обходу guard

Реальна1.4.0 зупинилася ДО eye envelope на479/512strong seeds у ще одній зміненій ROI; PROTECTION=BEFORE, ретуш не виконана. Менша рамка не монотонно покращує parser confidence; порада щоразу звужувати її була недостатньою. Пороги .95/512 не змінено.

Додано read-only bounded discovery останнього successful RESULT ТОГО САМОГО файла фото (exact SHA + oriented dimensions), у поточному та сусідніх versioned test/results folders, включно з nested extraction. Failed/incomplete/foreign-photo/symlink/oversized/malformed reports пропускаються. Initial ROI від успішного запуску лише показується у вікні: користувач знову підтверджує людину, може перемалювати для іншої або скасувати. Зміна source файла перевіряється. Новий parser і всі guards все одно виконуються; це не permission/model/mask cache або автоматичне прийняття. Без історії звичайний suggested ROI, не вигаданий успіх. Source paths історії не додаються до звіту.

Production history validator/discovery перевірено на приватних report9/10: попередня successful ROI вибрана, пізніша479seed відмова проігнорована. Confidence PNG intervals підтверджують853у старій та479у відхиленій ROI. Немає нового neural inference/Windows1.4.1 execution і гарантії прийняття; quality_validated/photoshop_tested=false. Private data поза Git/ZIP, моделі/runtime/плагін/SAM/Sapiens/accepted masks/ласо/undo не змінені.571passed/2skipped/10subtests+24JS/HTTP, photo89passed; докладно TESTING_1.4.1_uk.md.
