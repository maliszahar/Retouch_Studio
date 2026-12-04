# Retouch Studio 2.0.28: only a plugin-local path configuration, no installation.
$ErrorActionPreference = 'Stop'
try {
    Add-Type -AssemblyName System.Windows.Forms
    $folder = New-Object System.Windows.Forms.FolderBrowserDialog
    $folder.Description = 'Select the SAM31_Safe_Test folder that already WORKS (contains runtime). Do not select runtime itself.'
    $folder.ShowNewFolderButton = $false
    if ($folder.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { exit 0 }
    $testDir = $folder.SelectedPath
    $runtime = Join-Path $testDir 'runtime'
    $owner = Join-Path $runtime '.sam31_safe_test_owner'
    if (-not (Test-Path -LiteralPath $owner) -or (Get-Content -LiteralPath $owner -Raw).Trim() -notin @('sam31-safe-test-1.0.0','sam31-safe-test-1.0.1')) {
        throw 'Not an installed SAM31 Safe Test. Nothing was changed.'
    }
    foreach ($relative in @('venv\Scripts\python.exe','venv\pyvenv.cfg','sam3_source\.pinned_commit')) {
        if (-not (Test-Path -LiteralPath (Join-Path $runtime $relative) -PathType Leaf)) { throw "Missing $relative. Nothing was changed." }
    }
    $model = New-Object System.Windows.Forms.OpenFileDialog
    $model.Title = 'Select your EXISTING sam3.1_multiplex.pt checkpoint (do not download again)'
    $model.Filter = 'SAM 3.1 checkpoint (*.pt)|*.pt'
    $model.CheckFileExists = $true
    $defaultDir = 'D:\model AI fotoshop'
    if (Test-Path -LiteralPath $defaultDir -PathType Container) { $model.InitialDirectory = $defaultDir }
    if ($model.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { exit 0 }
    $config = @{test_dir=$testDir; checkpoint=$model.FileName} | ConvertTo-Json
    $path = Join-Path $PSScriptRoot 'sam31_config.json'
    [System.IO.File]::WriteAllText($path, $config, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host 'Saved local_engine\sam31_config.json. Existing environment, source and model were not changed.'
    Write-Host 'No engine restart required for these paths; they are read at each SAM request.'
    Write-Host 'SHA-256, pinned source, CUDA and checkpoint-key checks run before inference.'
    exit 0
} catch {
    Write-Host ('ERROR: ' + $_.Exception.Message) -ForegroundColor Red
    exit 1
}
