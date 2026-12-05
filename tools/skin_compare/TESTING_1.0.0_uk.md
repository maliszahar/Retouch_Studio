# Retouch Skin Compare 1.0.0 — межі перевірки

Дата підготовки: 2026-12-03. Це окремий дослідний пакет, не release Photoshop-плагіна.

## Виконано в Linux sandbox

- `python tools/skin_compare/self_test.py`: **20/20** контрактних тестів на синтетичних даних.
- Перевірки: рівно три кандидати; власні папки; відмова від невідомої папки/симлінків/path traversal; exclusive JSON/mask output; immutable revision/hash manifest; LFS SHA-256 і Git blob SHA-1; skip правильних файлів; bad download не стає моделлю; race не перезаписує файл; 29-класова карта; offline socket denial; subprocess protocol/nonzero exit; timeout/cancel; alpha clipping/native size; відмова від кольорового overlay замість alpha; незмінний RGB/alpha; ImageNet RGB448 normalization; BAT CRLF/код завершення; відокремлений інсталятор.
- Усі Python-файли пакета синтаксично компілюються.
- `uv pip compile` для **Windows x86_64 / Python 3.12 / binary-only** успішно розв’язав **61 пакет** через PyPI. Повний набір версій зафіксовано в `constraints.txt`.
- Важлива межа: для цього metadata-resolution `torch==2.10.0` / `torchvision==0.25.0` бралися з PyPI. Інсталятор навмисно ставить **офіційну пару +cu128** з індексу PyTorch, потім встановлює залежності з constraints та запускає `pip check`/CUDA smoke. Завантаження official CUDA wheel, реальна Windows-інсталяція й завантаження DLL тут **не перевірені**.
- API звірені з кодом PyraFuse commit `69846d706215f14129963ab3cf9a41f377ad9aa9`, PyPI wheel 1.2.0; Transformers tag `v5.26.0` (Sapiens2 segmentation model/processor).
- ZIP створюється за явним allowlist; runtime, фото, маски результатів, токени й ваги в нього не потрапляють. Повторна збірка має однаковий SHA-256.

## Ще НЕ виконано

- Немає завантажених checkpoint PyraFuse Base / Sapiens2 SEG 0.4B / 1B у цьому середовищі. Немає доказу доступності публічного download на момент запуску користувачем.
- Фактичні checkpoint revisions, config/id2label, EMA, model-loading key match перевіряються на ПК користувача й у разі невідповідності дають явну помилку, а не маску випадково ініціалізованої моделі.
- Windows BAT/PowerShell/Tk GUI та NVIDIA RTX 5060 Ti 16 GB ще не пройшли end-to-end тест.
- Немає виміряної точності на пальцях/стопах/одязі, фактичного VRAM або часу цих трьох моделей. Це буде результат локального запуску, а не припущення.
- Не перевірені юридична придатність до комерційного плагіна чи сумісність Sapiens2 biometric restrictions із запланованим використанням.

## Критерій наступного рішення

На однакових оригіналах порівняти пропуски та false positives (кисті/пальці/стопи/живіт/краї одягу), окремо врахувати точність вхідної alpha людини. Швидкість/VRAM — технічні обмеження, не мірило точності. Відсутність помилок або більша площа маски не доводить перевагу.

До цього рішення `Retouch_Studio` 2.0.34, моделі SAM, lasso, original RGB/cutout, transfer/undo й старі ZIP не змінюються.
