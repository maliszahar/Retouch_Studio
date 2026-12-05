# Photo Test 1.0.3 — semantic support окремо від confidence

## Діагноз реального 1.0.2

CPU parsing успішний (342.8 ms), усі потрібні feature components/geometry пройшли. Серед semantic skin лише 2067 пікселів мали posterior >=0.95; підсумковий guard повернув `empty_protected_face_skin`. Ретушування на CUDA не запускалося. BEFORE і PROTECTION не є результатами ABPN.

Бінарний posterior-поріг дає розрізнені islands, які MinFilter(9) може знищити, навіть якщо semantic face-skin зв'язна. Попередні тести з p(skin)=1 майже всюди цього не виявляли. Це недолік нашої перевірки, не доказ несправності BiSeNet або generator.

## Нова побудова alpha

1. Перевірити probability tensor, feature components і евристичну геометрію так само, як у 1.0.2.
2. Взяти тільки найбільшу 4-зв'язну semantic skin-компоненту. Вимагати >=512 strong seed-пікселів p(skin)>=0.95 САМЕ в ній. Strong island поза обличчям не дозволяє його ретушувати.
3. Виключити feature boxes із 6px запасом і 4px border, потім erosion 4px + inward feather. Ця структурна маска не залежить від sparse confidence threshold; жодного dilation/hole-fill немає.
4. Окремий confidence weight: `t=clip((p(skin)-0.5)/0.45,0,1); w=t*t*(3-2*t)`. Згладити separable 5-tap kernel [1,4,6,4,1]/16, обрізати результат зверху початковою вагою. Помножити структурну alpha на w.
5. Native bilinear projection обрізати nearest hard support та nearest confidence cap. Для p<=0.5, інших semantic classes, features і від'єднаних islands alpha нульова, також після resize. Поза effect alpha композиція лишає оригінальні RGB побітово незмінними.

**Поріг 0.95 більше не застосовується до КОЖНОГО пікселя дозволу**, лише до strong seeds. Середня впевненість тепер зменшує силу ефекту замість просторового розбиття маски. Це зміна експериментальної політики, не калібрування posterior і не гарантія якості/повноти coverage. Старий invariant «для p(skin)=0.7 немає ефекту» навмисно замінено перевірками attenuation та p<=0.5 hard exclusion. Захист рис, erosion та ізоляція не вимикаються.

## Діагностика й приватність

До guard записується `SKIN_CONFIDENCE.png`: реальне grayscale-зображення uint16=round(p(skin)*65535), 512×512. Воно viewable, без EXIF/ICC/імені джерела; квантова похибка <=1/65535. Це не checkpoint/npz, не прихований tensor dump і не фотографія. Карта все одно містить приватну структуру обличчя — лишається локально, доки користувач сам не прикріпить її.

TXT містить semantic/main-component/strong-seed/after-boxes/after-erosion/weighted площі, суму alpha та quantiles p(skin). Допоміжні ваги не змінюються; нових залежностей немає. Старі ZIP/плагін/SAM/Sapiens не змінені.

## Межі перевірки

Додано regression для sparse strong seeds на суцільній moderately-confident skin: старий threshold+erosion дає 0, нова маска лишається всередині semantic skin зі зменшеною alpha. Додатково перевірено strong seed island поза обличчям, exclusion від'єднаної шкіри, монотонне attenuation, low-confidence holes і native projection, loss-bounded PNG roundtrip/metadata/no-overwrite/invalid probabilities.

Окремо в приватному локальному експерименті використано надані argmax labels і **ШТУЧНІ**, не модельні, skin posteriors (0.8 з 2067 sparse seeds 0.98). Старе erosion порога дає 0, новий алгоритм — непорожню alpha лише в semantic skin. Це демонстрація типу збою та просторових виключень, **НЕ повторний BiSeNet inference і НЕ перевірка фактичної alpha на цьому фото**. Приватні зображення/розмітка не входять до пакета/тестових fixtures.

Спроба отримати офіційний ONNX у sandbox заблокована мережевим доступом до release assets; знайдений git blob виявився лише LFS pointer із тим самим очікуваним SHA. Справжніх probability maps у наданих 1.0.2 файлах немає, Torch/CUDA у sandbox не виконувалися. Повний реальний photo retouch/coverage/пори/родимки/Photoshop усе ще потребують оцінки. `quality_validated=false`, `photoshop_tested=false` збережено.

Підсумок локальних перевірок: **442 passed, 2 skipped, 10 subtests passed** у повному Python suite; усі 24 JS-файли й legacy HTTP smoke успішні. Окремо foundation + photo probe: **93 passed** (64 foundation + 29 photo probe). Це contract/regression tests, не Torch/CUDA або Photoshop QA.
