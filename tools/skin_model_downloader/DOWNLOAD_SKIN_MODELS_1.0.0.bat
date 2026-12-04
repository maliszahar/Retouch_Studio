@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
set "RS_SKIN_DOWNLOADER=%~f0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$s=[IO.File]::ReadAllText($env:RS_SKIN_DOWNLOADER,[Text.Encoding]::UTF8);$m='# POWERSHELL_PAYLOAD';$i=$s.LastIndexOf($m);if($i -lt 0){exit 1};& ([ScriptBlock]::Create($s.Substring($i+$m.Length)))"
set "RS_SKIN_EXIT=%ERRORLEVEL%"
echo.
pause
exit /b %RS_SKIN_EXIT%
# POWERSHELL_PAYLOAD
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Target = 'D:\model AI fotoshop'
$Files = @(
    [PSCustomObject]@{ Name = 'skin_deeplabv3plus_large_1366.onnx'; Bytes = 18842623; SHA256 = 'a029ad09c8ee74e3cab17bd58c79c2e28d0bb45b03a0de8dd3614bebe6ef84b3'; URL = 'https://github.com/Kazuhito00/Skin-Clothes-Hair-Segmentation-using-SMP/raw/043fc08bf0ed845b36485a115085104c6459cbc4/02.model/DeepLabV3Plus%28timm-mobilenetv3_large_100%29_1366_4.71M_0.8606/best_model_simplifier.onnx' },
    [PSCustomObject]@{ Name = 'skin_deeplabv3plus_small_1366.onnx'; Bytes = 8671872; SHA256 = 'ccdbbc56bb6b6fc665e2d51dfda31c58707229e271b3753aa2b446c720d73324'; URL = 'https://github.com/Kazuhito00/Skin-Clothes-Hair-Segmentation-using-SMP/raw/043fc08bf0ed845b36485a115085104c6459cbc4/02.model/DeepLabV3Plus%28timm-mobilenetv3_small_100%29_1366_2.16M_0.8297/best_model_simplifier.onnx' },
    [PSCustomObject]@{ Name = 'skin_deeplabv3plus_LICENSE_MIT.txt'; Bytes = 1074; SHA256 = '7b4083825d2303f6af578909d409290f222f3b7cf287258e00c04cf79ec48dd0'; URL = 'https://github.com/Kazuhito00/Skin-Clothes-Hair-Segmentation-using-SMP/raw/043fc08bf0ed845b36485a115085104c6459cbc4/LICENSE' }
)

function Test-VerifiedFile($Path, $Spec) {
    if (-not (Test-Path -LiteralPath $Path)) { return $false }
    $item = Get-Item -LiteralPath $Path
    if ($item.PSIsContainer -or $item.Length -ne $Spec.Bytes) {
        throw "Файл уже існує, але має інший розмір. Його НЕ змінено: $Path"
    }
    $hash = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($hash -ne $Spec.SHA256) {
        throw "Файл уже існує, але SHA-256 інший. Його НЕ змінено: $Path"
    }
    return $true
}

try {
    Write-Host 'Завантаження моделей шкіри 1.0.0' -ForegroundColor Cyan
    Write-Host "Папка: $Target"
    Write-Host 'Наявні моделі не видаляються й не перезаписуються.'
    if (-not [IO.Directory]::Exists('D:\')) { throw 'Диск D: недоступний.' }
    if (-not [IO.Directory]::Exists($Target)) {
        if (Test-Path -LiteralPath $Target) { throw "Замість папки існує інший об’єкт: $Target" }
        [void][IO.Directory]::CreateDirectory($Target)
    }

    # Check ALL existing destinations before making any network request.
    foreach ($spec in $Files) {
        $path = Join-Path $Target $spec.Name
        [void](Test-VerifiedFile $path $spec)
    }
    foreach ($spec in $Files) {
        $path = Join-Path $Target $spec.Name
        if (Test-VerifiedFile $path $spec) {
            Write-Host "Уже перевірено, пропускаю: $($spec.Name)" -ForegroundColor Green
            continue
        }
        $partial = Join-Path $Target ($spec.Name + '.' + [Guid]::NewGuid().ToString('N') + '.part')
        # Claim our own unique temporary name; never overwrite another file.
        $stream = [IO.File]::Open($partial, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
        $stream.Dispose()
        Write-Host "Завантажую: $($spec.Name) ($($spec.Bytes) байт)..."
        try {
            Invoke-WebRequest -Uri $spec.URL -OutFile $partial -UseBasicParsing -TimeoutSec 300 -MaximumRedirection 8 -UserAgent 'RetouchSkinModelDownloader/1.0.0'
            $item = Get-Item -LiteralPath $partial
            if ($item.Length -ne $spec.Bytes) { throw 'Отримано неправильний розмір: це може бути сторінка помилки або неповне завантаження.' }
            $hash = (Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash.ToLowerInvariant()
            if ($hash -ne $spec.SHA256) { throw 'SHA-256 не збігається. Файл не буде встановлено як модель.' }
            # The two-argument .NET Move refuses an existing destination.
            [IO.File]::Move($partial, $path)
            [void](Test-VerifiedFile $path $spec)
            Write-Host "Готово, SHA-256 перевірено: $($spec.Name)" -ForegroundColor Green
        } catch {
            Write-Host "Завантаження не завершено. Тимчасовий файл (не готова модель): $partial" -ForegroundColor Yellow
            throw
        }
    }
    foreach ($spec in $Files) {
        if (-not (Test-VerifiedFile (Join-Path $Target $spec.Name) $spec)) { throw "Немає готового файлу: $($spec.Name)" }
    }
    Write-Host ''
    Write-Host 'УСПІХ: Large, Small і MIT-ліцензію завантажено та перевірено.' -ForegroundColor Green
    Write-Host "Результат: $Target"
    Write-Host 'Це тільки ваги. Плагін 2.0.32 не змінено; виділення шкіри ще не підключене.'
    exit 0
} catch {
    Write-Host ''
    Write-Host ('ПОМИЛКА: ' + $_.Exception.Message) -ForegroundColor Red
    Write-Host 'Готові та старі моделі залишено без змін. У разі мережевої помилки запустіть BAT ще раз.'
    exit 1
}
