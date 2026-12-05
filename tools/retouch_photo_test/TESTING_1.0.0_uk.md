# Перевірки Photo Test 1.0.0

Це дослідницький пакет тільки для погодженого оригіналу й обличчя мами. Не встановлює Photoshop-оновлення.

У sandbox перевіряються контракти (не реальна нейромережа): downloader/hash/cache/no-overwrite, точний RGB reference, захист від іншого кадру, native ROI composition, zero strength, незмінність ділянок поза alpha/ROI, відсутність EXIF у нових PNG, порядок дочірніх процесів/зупинка на ненадійному parsing, відсутність хибного підтвердження exit, parent-death monitor, детермінована структура ZIP без фото/ваг.

Посилання на реальне попереднє свідчення користувача: `Retouch Weights Check 1.0.0 / RESULT.txt`: generator SHA-256 збігся, 136 tensors strict load, CUDA FP32 forward 512×512 на RTX 5060 Ti — 2894.8 мс, max allocated 653.3 MiB / reserved 792.0 MiB, дочірній процес завершився. Це **синтетичний** запуск generator, не перевірка якості фото чи BiSeNet.

Для цього нового пакета **не виконувалися в sandbox**: реальні parsing weights, PyTorch/BiSeNet forward, реальні ABPN weights, Windows PowerShell/GUI, Photoshop. Потрібний локальний запуск і перевірка PNG при 100%; `quality_validated` та `photoshop_tested` у TXT залишаються false навіть при технічному успіху.

Правила безпеки: чужі процеси/файли не видаляються; існуючий engine listener блокує модель; тільки власний `.part` очищається при невдалому завантаженні; всі модельні процеси offline та послідовні. Результати з фото зберігаються тільки в новій власній `results/<id>`, оригінал не змінюється. Модельний worker стежить за батьківським процесом і завершується при його закритті.

Результат фінального прогону: **19 нових Python-тестів**, повна регресія **413 passed, 2 skipped, 10 subtests passed**, усі **24 JS-файли** та legacy HTTP smoke успішні. Нові тести не підміняють реального inference/візуального огляду.
