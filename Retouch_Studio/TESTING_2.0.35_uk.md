# Перевірки 2.0.35

## Виконано в Linux sandbox

- Повний `scripts/test_core.py`: **332 pytest passed + 10 subtests**, **2 skipped** (опціональні реальні старі ONNX checkpoint відсутні), **23 JS-контрактні сценарії**, окремий HTTP smoke `/health`, RS02 та `/auto_preset` — успішно.
- Із них **30 focused tests** `test_sapiens_2035.py`: дві точні ревізії, 1B default, read-only існуючий Compare venv, відмова від SAM/невідомого venv, SHA/revision mismatch, безпечні шляхи, label contract, native soft-alpha clipping, строгий поріг, cyan тільки у display, offline socket denial, shape/protocol, explicit model selection, timeout/reaping, fail-closed quarantine невідомого стану процесу, 60 с від завершення роботи, відсутність unload під час активної обробки, закриття FaceLandmarker/FaceDetector/YuNet, пакування.
- Чотири перевірки wiring inference використовують **синтетичні logits і mock Torch/Transformers**, не реальну нейромережу. Перевіряють передачу того самого оригінального RGB усього кадру, розміри/параметри processor, FP16/local-only loading, alpha clipping, відмову від missing checkpoint keys і відсутність файлів фото.
- Два справжні допоміжні Python-процеси із синтетичним результатом запускаються конкурентно через міст: підтверджено, що другий стартує тільки після завершення першого, навіть якщо перший уже надрукував JSON, але ще не вийшов. Це перевірка процесного нагляду, **не GPU inference**.
- Скасування/timeout silent child завершує й reap-ить його; наступний запит може виконатися. Якщо смерть дочірнього процесу підтвердити не вдалося, наступні моделі блокуються до перезапуску рушія — без ризикового паралельного запуску.
- JS-тест реальних panel event handlers із mock HTTP перевіряє default 1B, explicit 0.4B, блокування selector під час запиту, назву поточної маски, незмінність accepted person mask/профілю/оригінального cutout, існуюче ласо, відмови/Cancel/stale result.
- Окремі незмінені self-tests: **Skin Compare 20/20**, **SAM31 Safe Test 25/25**. Після відновлення CRLF для BAT у Linux checkout (відповідно до наявного `.gitattributes`) перевірки BAT теж успішні; вихідний ZIP Skin Compare не змінено.
- Перевірено **142 попередні захищені файли**: standalone Lasso / Model Test / SAM31 Safe Test / Skin Compare, SAM-модулі й старі ZIP/CCX не змінені. Для текстових BAT враховується нормалізація CRLF Git, решта коду/старі архіви незмінні.
- Python syntax compile та JS syntax check пройшли. Поточні ZIP/CCX перевіряються через `ZipFile.testzip`; тести перевіряють точну відповідність упакованих модулів вихідним файлам і відсутність приватних фото, локальних конфігів, runtime або ваг. Повторна збірка детермінована.

## Підтверджено вашим попереднім BAT-звітом, але не є тестом нового плагіна

`report-2.json`: Sapiens2 1B і 0.4B успішно виконалися на RTX 5060 Ti / torch 2.10.0+cu128 / Transformers 5.26.0. Ревізії зафіксовані в коді інтеграції. Це обґрунтовує повторне використання вже встановленого середовища та ваг. Час, VRAM та якість **нового повного плагінного циклу** з цього звіту не виводяться.

## Ще НЕ виконано

Повний end-to-end цикл у Windows/Photoshop: SAM → завершення його процесу → Sapiens2 1B/0.4B → preview → повторний запуск, а також спостереження WDDM VRAM та legacy idle-unload на реальному ПК. У sandbox немає Windows/RTX/Photoshop і ваг цих моделей. Відсутність runtime-помилок у синтетичних тестах не є гарантією цього циклу.

Приватні фото, результати й `report-2.json` не включені до Git або архівів. Інтеграція не додає ретушування або автоматичного захисту очей/брів/бороди й не змінює прийняті SAM-маски чи правила ownership.
