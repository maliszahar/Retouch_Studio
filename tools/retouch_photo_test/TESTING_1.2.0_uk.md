# Photo Test 1.2.0 — explicit skin texture/fine-line softening

## Узгоджена мета і метод

Користувач явно вибрав помітне пом’якшення текстури/дрібних зморшок по всій шкірі разом із локальними дефектами. Правило записано в AGENTS.md, повторного питання про цей вибір не потрібно.

Нова обробка — **ненейромережева**, не сильніша ABPN і не новий AI checkpoint. Існуючий server._apply_smoothing було переглянуто: він працює в RGB8, Gaussian + highpass retention і майже зберігає текстуру при90–95%. Замість імпорту HTTP/legacy engine з залежностями й профілями додано автономний `retouch_texture.py`: normalized float, двомасштабне mask-normalized bilateral mean із range guidance від незмінного source, незалежні texture/fine-lines controls. Жодного автоматичного вибору віку/статі.

Просторові sigma=1.6/4×native scale (min ROI side/512, clamp.5…2), range sigma=.035/.065. Семпли тільки всередині allowance support. Accumulation використовує різниці від center RGB: constant color зберігається точно, без drift/whitening. Texture зменшує high-frequency residual, fine-lines додає capped positive relief тільки темного mid-band. Contrast guard зменшує втручання у сильні деталі, але **не розпізнає гарантовано родимки/бороду/тату**. Це не навчений wrinkle detector. Немає face reshaping/whitening/sharpening або пошуку вигаданих blemishes.

Алгоритм повертає target, не strength-applied output. Final native composition один раз застосовує alpha×global strength від оригіналу. Обидва operator controls впливають на різні обчислення, не є копіями opacity. Values0/0 лишають consented local target без фільтра. Source, masks і сусідні люди не змінюються. Підтримуються uint8/uint16 на рівні operator; photo probe лишається RGB8/sRGB. ROI<=4Мп.

## Зони / neural isolation

`face_allowance(...include_skin_zones=True)` — явний режим нового probe; legacy/default policy незмінена. Найбільша connected semantic skin component із classes1/7/8/10/14 (face/ears/nose/neck), required features/geometry та >=512 strong class1 seeds лишаються. Soft confidence використовує sum цих skin classes; p<=.5 не відкривається. Protected contours2/3/4/5/6/9/11/12/13/15, round6px margin + erosion4 + inward feather. Різке прямокутне вирізання не повертається. Неконектовані neck islands не включаються. Не заявляти whole-body coverage: область строго обмежена approved head/neck ROI.

Окрема `model_allowance.npy` = intersection legacy face-only alpha та extended skin alpha. Detector/inpainting/blend не застосовуються на нову шию; local float target поза фінальною allowance має точно дорівнювати normalized source. Новий MOTHER — softening(local target) або softening(original), **без** ABPN tone gain. BLEND лишається окремим reference. No-visible-local notice не заперечує успішного окремого CPU softening.

Порядок: preflight/consent → parser download (local download тільки за synthesis consent) → CPU parse/exit → CUDA blend-reference/exit → optional CUDA detector/exit → optional CUDA inpainting/exit → CPU soften/exit (models_loaded=false). Softening без local consent не запускає local weights download/detector/inpainting. SHA/ROI передаються soften так само, як моделям. Windows BAT обирає новий режим явно; GUI дає texture/fine-lines0…100 (90/75 defaults). Нових pip packages/ваг для CPU stage немає.

## Ваги / provenance

Попередні BiSeNet та ModelScope adapters/джерела/ліцензії/strict weights_only loading не змінено. ModelScope source d5e038e15ac9166ba23091c07265b165b8b5543e, Apache-2.0 код (у ZIP). Local mirror checkpoint227618450bytes SHA c9e1388b19d9334c90db08308c86de208f535920ee381ae8a9cb63484a78351a, mirror commit36bf4aa9b334957806b65f8eaf7a319aedd45dd3. Умови ваг окремі; офіційні права/тотожність mirror напряму не підтверджені. Local synthesis потребує окремої згоди через identity-mark risk. Ваги/фото не поширюються в ZIP.

## Перевірки й реальний CPU preview

Нові regressions: visible texture attenuation на шумній skin fixture, separate fine-line relief, no-op0/0, zero-strength/outside-alpha/source immutability у uint8/uint16, exact constant-color DC, protected-neighbor sample isolation, high-contrast detail retention, invalid ranges/local leaks; nose/connected-neck coverage та exclusion eyes/lips/hair/necklace/disconnected islands, missing-feature fail closed; order/mode/consent/approved SHA for soften; full output/ROI invariants.

На приватному BEFORE користувача виконано **реальне CPU-пом’якшення**, не neural inference. Для preview alpha отримано як консервативну нижню межу, сумісну з RGB8-rounding на наданому PROTECTION1.1.0: overlay=round(source+.45*alpha*(green-source)). Перетин channel intervals із +/-0.501 (із запасом на float32 arithmetic) і віднімання1e-6 дають alpha_lower<=actual alpha за контрактом overlay; це не відновлення probabilities і не розширення маски заради результату. Pixels із незмінним overlay явно мають0. Цей preview використовує попередню face-only маску, не нове nose/neck coverage. Raw local target не надано, тому preview — **тільки softening**, не combined neural result. Приватні файли лишаються в ignored artifacts; до Git не додаються.

Повний Windows1.2.0/parser zones/neural+softening pipeline на фото ще не виконувався. Контрактні тести не є visual QA. Немає Photoshоp integration або гарантії пор/родимок/всього тіла. quality_validated=false/photoshop_tested=false збережено. Плагін2.0.35, accepted person/skin masks/SAM/Sapiens/ласо, старі ZIP та середовища незмінні.


## Підсумок локальної перевірки

**499 passed, 2 skipped, 10 subtests passed**, усі24JS та legacy HTTP smoke успішні. Retouch subset:150passed, новий module включений до pytest.ini.

CPU preview (тільки попередня face mask, не нове покриття): при35% змінено23110pixels, max channel delta4/255; при70% —36863pixels, max7/255. Поза консервативною маскою RGB точно незмінні. Числа — не оцінка природності чи доказ збереження всіх пор/родимок; користувач має оцінити зображення. Runtime на цьому620×740crop — приблизно4s у sandbox, не Windows benchmark. Локальний model raw target не включено в preview.
