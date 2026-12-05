$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
$root = $PSScriptRoot
$resultDir = Join-Path $root ('results\' + (Get-Date -Format 'yyyyMMdd_HHmmss') + '_' + [guid]::NewGuid().ToString('N').Substring(0,8))
New-Item -ItemType Directory -Path $resultDir -Force | Out-Null
$report = Join-Path $resultDir 'RESULT.txt'
$rc = 1
$stage = 'preconditions'
function Test-SkinRuntime([string]$folder) {
    if (-not $folder) { return $false }
    $runtime = Join-Path $folder 'runtime'
    $owner = Join-Path $runtime '.skin_compare_owner'
    $cfg = Join-Path $runtime 'venv\pyvenv.cfg'
    $python = Join-Path $runtime 'venv\Scripts\python.exe'
    return ((Test-Path -LiteralPath $owner -PathType Leaf) -and
        ((Get-Content -LiteralPath $owner -Raw).Trim() -eq 'retouch-skin-compare-1.0.0') -and
        (Test-Path -LiteralPath $python -PathType Leaf) -and
        (Test-Path -LiteralPath $cfg -PathType Leaf) -and
        ((Get-Content -LiteralPath $cfg -Raw) -match 'include-system-site-packages\s*=\s*false'))
}
try {
    Write-Host 'Retouch Photo Test 1.0.0 — пробна AI-ретуш обличчя мами на погодженому фото.'
    Write-Host 'Пакети не встановлюються. Перше завантаження BiSeNet: близько 55 МБ з GitHub автора. Фото нікуди не надсилається.'
    $answer = [System.Windows.Forms.MessageBox]::Show(
        "Перед перевіркою закрийте Photoshop і вікно Skin Compare.`r`nЗупиніть локальний рушій через STOP_LOCAL_ENGINE.bat у папці плагіна.`r`nНе запускайте інші AI-тести одночасно.`r`n`r`nТест лише читає наявне середовище Skin Compare; нічого не встановлює.`r`nДодатково буде завантажено BiSeNet (~55 МБ) з GitHub yakhyo/face-parsing для дослідницького захисту очей/губ/брів.`r`nОпис і умови: https://github.com/yakhyo/face-parsing (код MIT, дані CelebAMask-HQ мають окремі умови).`r`nЗавантажувати й продовжити?",
        'Перевірка ваг ретуші', [System.Windows.Forms.MessageBoxButtons]::YesNo)
    if ($answer -ne [System.Windows.Forms.DialogResult]::Yes) { throw 'Перевірку скасовано. Моделі не запускалися.' }

    $stage = 'runtime_selection'
    $candidates = @($env:RS_SKIN_COMPARE_DIR, 'D:\Plugin Photoshop\Retouch_Skin_Compare_1.0.0',
        (Join-Path (Split-Path $root -Parent) 'Retouch_Skin_Compare_1.0.0'))
    $config = 'D:\Plugin Photoshop\Retouch_Studio\local_engine\sapiens_config.json'
    if (Test-Path -LiteralPath $config -PathType Leaf) {
        try { $candidates += (Get-Content -LiteralPath $config -Raw -Encoding UTF8 | ConvertFrom-Json).test_dir } catch { }
    }
    $testDir = $null
    foreach ($candidate in $candidates) {
        if (Test-SkinRuntime $candidate) { $testDir = $candidate; break }
    }
    if (-not $testDir) {
        $picker = New-Object System.Windows.Forms.FolderBrowserDialog
        $picker.Description = 'Виберіть папку ВЖЕ ВСТАНОВЛЕНОГО Retouch_Skin_Compare_1.0.0 (де є runtime). НЕ SAM і не папку моделей.'
        $picker.ShowNewFolderButton = $false
        try {
            if ($picker.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { throw 'Не вибрано середовище Skin Compare. Нічого не встановлюйте.' }
            $testDir = $picker.SelectedPath
        } finally { $picker.Dispose() }
        if (-not (Test-SkinRuntime $testDir)) { throw 'Це не встановлений Skin Compare 1.0.0. Нічого не перевстановлюйте; надішліть RESULT.txt.' }
    }
    $stage = 'checkpoint_selection'
    $file = New-Object System.Windows.Forms.OpenFileDialog
    $file.Title = 'Виберіть завантажений pytorch_model.pt — НЕ ZIP'
    $file.Filter = 'PyTorch checkpoint (*.pt)|*.pt|Усі файли (*.*)|*.*'
    $file.CheckFileExists = $true
    try {
        if ($file.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { throw 'Файл ваг не вибрано. Моделі не запускалися.' }
        $checkpoint = $file.FileName
    } finally { $file.Dispose() }
    $stage = 'photo_selection'
    $photoPicker = New-Object System.Windows.Forms.OpenFileDialog
    $photoPicker.Title = 'Виберіть саме 0Q5A0942 копия.jpg — мама і дитина (не скриншот)'
    $photoPicker.Filter = 'RGB фото (*.jpg;*.jpeg;*.png)|*.jpg;*.jpeg;*.png'
    $photoPicker.CheckFileExists = $true
    try {
        if ($photoPicker.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { throw 'Фото не вибрано; ретуш не запускалася.' }
        $photo = $photoPicker.FileName
    } finally { $photoPicker.Dispose() }
    $env:PYTHONHOME = ''
    $env:PYTHONPATH = ''
    $env:PYTHONUTF8 = '1'
    $env:PYTHONIOENCODING = 'utf-8'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $runtime = Join-Path $testDir 'runtime'
    $python = Join-Path $runtime 'venv\Scripts\python.exe'
    Write-Host 'Послідовно: перевірка фото, завантаження BiSeNet, захист (CPU), ретуш (CUDA)...'
    $stage = 'python_process'
    & $python -s (Join-Path $root 'photo_test.py') --photo $photo --checkpoint $checkpoint --runtime $runtime --out $resultDir
    $rc = $LASTEXITCODE
    if (-not (Test-Path -LiteralPath $report -PathType Leaf)) { throw 'Python не створив звіт. Можлива помилка запуску Python/DLL.' }
} catch {
    # A shareable text result even if Python/runtime selection failed. Do not
    # copy paths, environment variables or raw PowerShell tracebacks into it.
    if (-not (Test-Path -LiteralPath $report)) {
        $body = [ordered]@{tool='Retouch Photo Test'; version='1.0.0'; status='error';
            stage=$stage; error_code='windows_launcher'; message_uk='Не вдалося запустити перевірку. Надішліть RESULT.txt та знімок цього вікна.';
            packages_installed=$false; photos_used=$false; weights_uploaded=$false; quality_validated=$false}
        $body | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $report -Encoding UTF8
    }
    Write-Host ('ПОМИЛКА: ' + $_.Exception.Message) -ForegroundColor Yellow
} finally {
    Write-Host ''
    Write-Host 'Прикріпіть RESULT.txt, BEFORE.png, MOTHER_35.png, MOTHER_70.png та PROTECTION.png із папки, що відкриється.' -ForegroundColor Cyan
    Write-Host 'Сам pytorch_model.pt і ZIP передавати НЕ ПОТРІБНО.'
    Write-Host $report
    Start-Process explorer.exe -ArgumentList ('"' + $resultDir + '"')
}
exit $rc
