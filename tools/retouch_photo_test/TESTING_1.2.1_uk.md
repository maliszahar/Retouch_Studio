# Photo Test 1.2.1 — Windows PowerShell apostrophe fix

## Реальна помилка

Користувач отримав `Unexpected token 'якшення'` у start_photo_test.ps1:23/34 при старті 1.2.0. Windows PowerShell розпізнає U+2018/U+2019 як single-quote delimiters, тому типографський апостроф усередині ASCII single-quoted українського рядка закривав його завчасно. Це наша помилка launcher, не weights/CUDA/runtime. Скрипт не дійшов до inference.

## Виправлення

У всіх п'яти рядках launcher, де були такі апострофи (шість символів), використано ASCII apostrophe, екранований подвоєнням усередині single-quoted string: `Пом''якшення`, `пов''язану`. Інші рядки перевірено. UTF-8 BOM збережено, BAT пакується з CRLF. Номер пакета/PS/BAT/Python/receipt узгоджено1.2.1. Старий ZIP1.2.0 не перезаписується.

Пакувальник відхиляє будь-які smart-quote characters U+2018/U+2019/U+201C/U+201D у launcher. Payload валідується ДО відкриття/перезапису вихідного ZIP, щоб помилка не знищувала наявний пакет. Regression tests перевіряють конкретні escaped phrases, усі чотири delimiter characters, archive bytes та no-overwrite-on-invalid-payload.

## Синтаксична перевірка

У sandbox використано tree-sitter0.27.0 + tree-sitter-powershell0.26.4 ТІЛЬКИ як dev tooling. Ця grammar сама не відтворює Windows smart-quote behavior; тому перед перевіркою типографські quote delimiters нормалізовано в ASCII відповідно до PowerShell semantics. На launcher1.2.0 це відтворює syntax errors, на виправленому launcher їх немає. Це додаткова grammar-перевірка, **не виконання Microsoft Windows PowerShell/WinForms**. Нові залежності у ZIP/середовище користувача не додаються. Always-on packaging regression не потребує tree-sitter.

## Незмінена функціональність і межі

CPU skin softening `masked_bilateral_multiscale_v1` явно ненейромережеве, texture/fine-lines controls90/75 за замовчуванням, outputs35/70, optional consented neural local defects, окремі face model/extended nose-neck allowances, float targets та single final quantization збережені. Thresholds/моделі/кеш/джерела/strict weights_only/no-overwrite download/послідовні короткоживучі процеси не змінено.

ModelScope code d5e038e15ac9166ba23091c07265b165b8b5543e Apache-2.0; умови ваг окремі, mirror hash не доводить офіційне походження/права. Ліцензії коду у ZIP, ваг/фото/приватних даних у ньому немає. Плагін2.0.35/SAM/Sapiens/accepted masks/ласо/оригінали не змінено. Перевстановлення не потрібне.

499 попередніх regression tests не виявляли цей Windows parse error: BOM/archive/source checks недостатні без guard для smart delimiters. Нові тести закривають саме цю прогалину, не видаються за UI execution. Повний Windows1.2.1 workflow/розширене покриття носа-шиї/якість нового режиму на фото ще не виконані; `quality_validated=false`, `photoshop_tested=false` правильні.

Підсумок: **504 passed, 2 skipped, 10 subtests passed** у повному Python suite; усі24JS та legacy HTTP smoke успішні. Photo probe module: **50 passed**. Це не замінює фактичний Windows UI run.
