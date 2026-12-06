#Requires -Version 5.1
# Target: Windows PowerShell 5.1 via powershell.exe; UTF-8 BOM required.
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
function Select-TextureSettings {
    $form = New-Object System.Windows.Forms.Form
    $form.Text = 'Пом''якшення шкіри - окремі параметри'
    $form.ClientSize = New-Object System.Drawing.Size(490,285)
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedDialog'
    $form.MaximizeBox = $false
    $form.MinimizeBox = $false
    $heading = New-Object System.Windows.Forms.Label
    $heading.Text = 'CPU-пом''якшення - НЕ нейромережа. Файли результату: 35% і 70%.'
    $heading.Location = New-Object System.Drawing.Point(15,15)
    $heading.Size = New-Object System.Drawing.Size(465,40)
    $textureLabel = New-Object System.Windows.Forms.Label
    $textureLabel.Text = 'Пом''якшення текстури, 0-100'
    $textureLabel.Location = New-Object System.Drawing.Point(15,72)
    $textureLabel.Size = New-Object System.Drawing.Size(320,25)
    $texture = New-Object System.Windows.Forms.NumericUpDown
    $texture.Location = New-Object System.Drawing.Point(350,68)
    $texture.Minimum = 0; $texture.Maximum = 100; $texture.Value = 90
    $lineLabel = New-Object System.Windows.Forms.Label
    $lineLabel.Text = 'Пом''якшення дрібних темних ліній, 0-100'
    $lineLabel.Location = New-Object System.Drawing.Point(15,112)
    $lineLabel.Size = New-Object System.Drawing.Size(330,25)
    $lines = New-Object System.Windows.Forms.NumericUpDown
    $lines.Location = New-Object System.Drawing.Point(350,108)
    $lines.Minimum = 0; $lines.Maximum = 100; $lines.Value = 75
    $eyeSkin = New-Object System.Windows.Forms.CheckBox
    $eyeSkin.Text = "Дослід: шкіра під очима (типово вимкнено).`r`nОсновний захист очей збережено; нова маска ще не оцінена на фото."
    $eyeSkin.Location = New-Object System.Drawing.Point(15,150)
    $eyeSkin.Size = New-Object System.Drawing.Size(465,60)
    $eyeSkin.Checked = $false
    $ok = New-Object System.Windows.Forms.Button
    $ok.Text = 'Продовжити'; $ok.DialogResult = [System.Windows.Forms.DialogResult]::OK
    $ok.Location = New-Object System.Drawing.Point(235,230)
    $ok.Size = New-Object System.Drawing.Size(110,30)
    $cancel = New-Object System.Windows.Forms.Button
    $cancel.Text = 'Скасувати'; $cancel.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
    $cancel.Location = New-Object System.Drawing.Point(355,230)
    $cancel.Size = New-Object System.Drawing.Size(110,30)
    $form.Controls.AddRange(@($heading,$textureLabel,$texture,$lineLabel,$lines,$eyeSkin,$ok,$cancel))
    $form.AcceptButton = $ok; $form.CancelButton = $cancel
    try {
        if ($form.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { throw 'Тест скасовано до моделей.' }
        return @([int]$texture.Value,[int]$lines.Value,[bool]$eyeSkin.Checked)
    } finally { $form.Dispose() }
}

try {
    Write-Host 'Retouch Photo Test 1.3.1 - пробна AI-ретуш обличчя мами на погодженому фото.'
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
    $file.Title = 'Виберіть завантажений pytorch_model.pt - НЕ ZIP'
    $file.Filter = 'PyTorch checkpoint (*.pt)|*.pt|Усі файли (*.*)|*.*'
    $file.CheckFileExists = $true
    try {
        if ($file.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { throw 'Файл ваг не вибрано. Моделі не запускалися.' }
        $checkpoint = $file.FileName
    } finally { $file.Dispose() }
    $stage = 'texture_settings'
    $settings = Select-TextureSettings
    $textureArgs = @('--skin-softening', '--texture', ([string]($settings[0] / 100.0)).Replace(',', '.'), '--fine-lines', ([string]($settings[1] / 100.0)).Replace(',', '.'))
    if ($settings[2]) { $textureArgs += '--refine-eye-skin' }
    $stage = 'local_synthesis_consent'
    $localArgs = @()
    $localConsent = [System.Windows.Forms.MessageBox]::Show(
        "Додати окреме нейромережеве прибирання локальних дефектів?`r`n`r`nЦе НЕ тільки вирівнювання тону: модель синтезує пікселі та може зачепити родимки/веснянки. Їх збереження не гарантовано. Результат буде лише в окремих PNG для порівняння, оригінал не зміниться.`r`n`r`nПотрібні додаткові ваги joint_20210926.pth (~228 МБ). Джерело: GitHub aoguai/skin-retouching-onnxruntime; оригінальна модель: modelscope.cn/models/damo/cv_unet_skin_retouching_torch/summary. Умови ваг окремі від Apache-2.0 коду; тотожність офіційному checkpoint не підтверджена. Продовжуйте лише якщо умови джерела дозволяють ваше використання.`r`n`r`nТАК - окремо дозволяю локальний синтез і використання цих ваг для досліду.`r`nНІ - лише виправлені контури та попередній blend-only режим, без нового синтезу/ваг.",
        'Окрема згода: локальний синтез', [System.Windows.Forms.MessageBoxButtons]::YesNo,
        [System.Windows.Forms.MessageBoxIcon]::Warning, [System.Windows.Forms.MessageBoxDefaultButton]::Button2)
    if ($localConsent -eq [System.Windows.Forms.DialogResult]::Yes) {
        $localArgs = @('--allow-local-synthesis')
        $siblingLocal = Join-Path (Split-Path $checkpoint -Parent) 'joint_20210926.pth'
        $cachedLocal = 'D:\model AI fotoshop\retouch_photo_test_1.0.0\joint_20210926.pth'
        if (Test-Path -LiteralPath $siblingLocal -PathType Leaf) {
            $localArgs += @('--local-checkpoint', $siblingLocal)
        } elseif (-not (Test-Path -LiteralPath $cachedLocal -PathType Leaf)) {
            $where = [System.Windows.Forms.MessageBox]::Show(
                "Ваги joint_20210926.pth не знайдено поруч із generator або в кеші.`r`nТАК - завантажити з указаного GitHub-джерела після підтвердження фото (228 МБ, SHA перевіряється).`r`nНІ - вибрати вже завантажений joint_20210926.pth.`r`nСКАСУВАТИ - зупинити тест до моделей.",
                'Ваги локального етапу', [System.Windows.Forms.MessageBoxButtons]::YesNoCancel)
            if ($where -eq [System.Windows.Forms.DialogResult]::Cancel) { throw 'Тест скасовано до моделей.' }
            if ($where -eq [System.Windows.Forms.DialogResult]::No) {
                $localPicker = New-Object System.Windows.Forms.OpenFileDialog
                $localPicker.Title = 'Виберіть joint_20210926.pth (не pytorch_model.pt)'
                $localPicker.Filter = 'Local checkpoint (*.pth)|*.pth'
                $localPicker.CheckFileExists = $true
                try {
                    if ($localPicker.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { throw 'Локальні ваги не вибрано. Тест скасовано.' }
                    $localArgs += @('--local-checkpoint', $localPicker.FileName)
                } finally { $localPicker.Dispose() }
            }
        }
    }
    $stage = 'photo_selection'
    $photoPicker = New-Object System.Windows.Forms.OpenFileDialog
    $photoPicker.Title = 'Виберіть своє локальне оригінальне фото мами з дитиною'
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
    Write-Host 'Підтвердьте рамку мами. Текстура й дрібні лінії пом''якшуються окремим CPU-алгоритмом; локальна AI-корекція - лише за згодою. Новий PROTECTION включає ніс/пов''язану шию у рамці.'
    $stage = 'python_process'
    & $python -s (Join-Path $root 'photo_test.py') --photo $photo --checkpoint $checkpoint --runtime $runtime --out $resultDir @localArgs @textureArgs
    $rc = $LASTEXITCODE
    if (-not (Test-Path -LiteralPath $report -PathType Leaf)) { throw 'Python не створив звіт. Можлива помилка запуску Python/DLL.' }
} catch {
    # A shareable text result even if Python/runtime selection failed. Do not
    # copy paths, environment variables or raw PowerShell tracebacks into it.
    if (-not (Test-Path -LiteralPath $report)) {
        $body = [ordered]@{tool='Retouch Photo Test'; version='1.3.1'; status='error';
            stage=$stage; error_code='windows_launcher'; message_uk='Не вдалося запустити перевірку. Надішліть RESULT.txt та знімок цього вікна.';
            packages_installed=$false; photos_used=$false; weights_uploaded=$false; quality_validated=$false}
        $body | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $report -Encoding UTF8
    }
    Write-Host ('ПОМИЛКА: ' + $_.Exception.Message) -ForegroundColor Yellow
} finally {
    Write-Host ''
    Write-Host 'Надішліть RESULT.txt, MOTHER_35.png, MOTHER_70.png, SOFTEN_70.png і PROTECTION.png. Для локального режиму також DEFECTS.png.' -ForegroundColor Cyan
    Write-Host 'Сам pytorch_model.pt і ZIP передавати НЕ ПОТРІБНО.'
    Write-Host $report
    Start-Process explorer.exe -ArgumentList ('"' + $resultDir + '"')
}
exit $rc
