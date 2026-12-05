# Реальне свідчення: generator checkpoint виконався на ПК користувача

Джерело: наданий користувачем `RESULT.txt` від **Retouch Weights Check 1.0.0**. Це результат **його Windows/RTX**, не inference у sandbox. Ваги залишилися на його ПК; передавати `.pt`/ZIP через Arena не потрібно.

## Підтверджено звітом

- `status: success`, `stage: done`, `child_exit_confirmed: true`.
- Python 3.12.10, NumPy 1.26.4, Torch 2.10.0+cu128, CUDA runtime 12.8.
- NVIDIA GeForce RTX 5060 Ti, total 16283.8 MiB.
- `pytorch_model.pt`: **53 646 276 bytes**, SHA-256 **760d0c0b95c4e0a692165677fe2b82dbdf8fbbd4a3780ca966599c627b082993** — збіг із дослідженим candidate pointer.
- `generator`: **136 tensors**, strict checkpoint load успішний.
- FP32 forward на **синтетичному RGB 512×512**: **2894.8 ms**. Це не час на реальному повнорозмірному фото й не steady-state benchmark.
- Peak CUDA allocated **653.3 MiB**, reserved **792.0 MiB**; wall **10643.2 ms**.
- Blend-map min/max/mean/std: 0.1533580 / 0.8680726 / 0.4999492 / 0.0179545.
- Побітові synthetic перевірки: zero strength, поза effect alpha, сусід, захищена ділянка; native16 preserved — true.

Файл, який користувач завантажував зі сторінки ModelScope за нашою інструкцією, має очікуваний SHA. Сам текст звіту не є незалежним криптографічним підтвердженням історії завантаження/умов, не ліцензує модель і не доводить якість.

## Що НЕ підтверджено

`photos_used: false`, `quality_validated: false`, `photoshop_tested: false`.

Не тестувалися реальні обличчя/пори/родимки/борода, BiSeNet checkpoint, повний ModelScope local-inpainting pipeline, Photoshop native16 round-trip/шари/undo або інтегрований per-person worker.

## Наступний локальний quality probe

Користувач явно вибрав **маму** на раніше наданому `0Q5A0942 копия.jpg`. Підготовлений окремий **Retouch Photo Test 1.0.0**:

- Перевіряє точну native RGB-тотожність погодженого фото. Геометрія `[1360,1140,1980,1880]` перевірена візуально на ньому; інші кадри відхиляються. Це калібрування одного фото, **не готовий універсальний face detector**.
- CPU BiSeNet parsing → confirmed child exit → CUDA ABPN blend-map → confirmed exit.
- Native crop BEFORE, 35%, 70%, overlay дозволеної області; незмінність решти кадру перевіряється побітово. Дитина поза ROI.
- Ваги/оригінал не перезаписуються, пакетів не встановлює; допоміжний checkpoint завантажується окремо за явним підтвердженням користувача.
- Синтетичні контракти нового пакета пройшли, але реальні PNG та parsing/GPU запуск цього фото ще очікуються. Не оголошувати quality winner або готовність плагіна до їх перегляду.
