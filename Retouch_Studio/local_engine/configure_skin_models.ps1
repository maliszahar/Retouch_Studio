# Retouch Studio 2.0.35: connect existing Skin Compare, no installs/downloads.
$ErrorActionPreference = 'Stop'
try {
    Add-Type -AssemblyName System.Windows.Forms
    $folder = New-Object System.Windows.Forms.FolderBrowserDialog
    $folder.Description = 'Select the Retouch_Skin_Compare_1.0.0 folder that already WORKS. Not runtime itself.'
    $folder.ShowNewFolderButton = $false
    if ($folder.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { exit 0 }
    $testDir = $folder.SelectedPath
    $runtime = Join-Path $testDir 'runtime'
    $owner = Join-Path $runtime '.skin_compare_owner'
    if (-not (Test-Path -LiteralPath $owner) -or (Get-Content -LiteralPath $owner -Raw).Trim() -ne 'retouch-skin-compare-1.0.0') {
        throw 'Not an installed Skin Compare runtime. Nothing changed.'
    }
    foreach ($relative in @('venv\Scripts\python.exe','venv\pyvenv.cfg')) {
        if (-not (Test-Path -LiteralPath (Join-Path $runtime $relative) -PathType Leaf)) { throw "Missing $relative. Nothing changed." }
    }
    $models = New-Object System.Windows.Forms.FolderBrowserDialog
    $models.Description = 'Select skin_compare_1.0.0 MODEL folder containing sapiens2_1b and sapiens2_04b. No downloads.'
    $models.ShowNewFolderButton = $false
    $models.SelectedPath = 'D:\model AI fotoshop\skin_compare_1.0.0'
    if ($models.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { exit 0 }
    foreach ($key in @('sapiens2_1b','sapiens2_04b')) {
        if (-not (Test-Path -LiteralPath (Join-Path $models.SelectedPath "$key\verified.json") -PathType Leaf)) {
            throw "No verified.json for $key. Choose the existing model bundle parent. Nothing changed."
        }
    }
    $config = @{test_dir=$testDir; model_root=$models.SelectedPath} | ConvertTo-Json
    $path = Join-Path $PSScriptRoot 'sapiens_config.json'
    [System.IO.File]::WriteAllText($path,$config,(New-Object System.Text.UTF8Encoding($false)))
    Write-Host 'Saved local_engine\sapiens_config.json. No restart required for these paths.'
    Write-Host 'Models, SAM, test environment and drivers were NOT changed.'
    Write-Host 'Each skin request verifies revision/SHA-256, runs offline, then EXITS.'
    exit 0
} catch {
    Write-Host ('ERROR: ' + $_.Exception.Message) -ForegroundColor Red
    exit 1
}
