# SAM31 Safe Test 1.0.1 - Windows 11 / standard CPython 3.12 x64 only.
param([string]$PythonPath = '')
$ErrorActionPreference = 'Stop'
$Here = $PSScriptRoot
$Runtime = Join-Path $Here 'runtime'
$Commit = '31cb7e624e4fe95301b1be1d4e809111593d2e45'
$ArchiveHash = 'b5d93fa6f000ab42b1768e8c0f00074004165fabd55dfd9947347fa36ffd0a2f'
function Checked([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw ('Command failed (code ' + $LASTEXITCODE + '). Installation stopped.') }
}
try {
    if ($env:OS -ne 'Windows_NT') { throw 'Use this installer only on Windows.' }
    Write-Host 'SAM31 Safe Test 1.0.1 - EXPERIMENTAL native Windows path'
    Write-Host 'Official Triton lists Linux. This path installs COMMUNITY triton-windows 3.6.0.post26.'
    Write-Host 'No guarantee of SAM 3.1 / RTX 5060 Ti success. No driver/system CUDA installation.'
    Write-Host 'Only this folder runtime/venv will be changed. The Photoshop/plugin environments stay untouched.'
    Write-Host 'Several GB will be downloaded from PyPI, official PyTorch and the pinned Meta GitHub source.'
    Write-Host 'No model download, no Hugging Face token, no photo upload.'
    $consent = Read-Host 'To accept the community dependency and continue, type YES (otherwise stop)'
    if ($consent -cne 'YES') { Write-Host 'Cancelled. No environment installed.'; exit 1 }
    if (-not $PythonPath) {
        if (Get-Command py -ErrorAction SilentlyContinue) {
            $PythonPath = (& py -3.12 -I -c 'import sys; print(sys.executable)')
            if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 not found via py. Supply -PythonPath with a standard Python 3.12 python.exe.' }
        } else {
            $PythonPath = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
        }
    }
    if (-not (Test-Path -LiteralPath $PythonPath)) { throw 'Python path does not exist. Pass -PythonPath C:\...\python.exe.' }
    Checked $PythonPath @('-I','-c',"import sys,struct,pathlib,tkinter; assert sys.version_info[:2]==(3,12) and struct.calcsize('P')==8, 'Need Python 3.12 x64'; assert not (pathlib.Path(sys.prefix)/'conda-meta').exists(), 'Use standard CPython, not embedded/Conda Python'; print(sys.version)")
    $owner = Join-Path $Runtime '.sam31_safe_test_owner'
    if (Test-Path -LiteralPath $Runtime) {
        if (-not (Test-Path -LiteralPath $owner) -or (Get-Content -LiteralPath $owner -Raw).Trim() -notin @('sam31-safe-test-1.0.0','sam31-safe-test-1.0.1')) {
            throw 'runtime already exists but is not owned by this test. Nothing will be overwritten; extract to a new empty folder.'
        }
        if ((Get-Item -LiteralPath $Runtime).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'runtime must not be a junction/symlink.' }
    } else {
        New-Item -ItemType Directory -Path $Runtime | Out-Null
        Set-Content -LiteralPath $owner -Value 'sam31-safe-test-1.0.1' -Encoding ASCII
    }
    $Venv = Join-Path $Runtime 'venv'
    $Py = Join-Path $Venv 'Scripts\python.exe'
    if (Test-Path -LiteralPath $Venv) {
        if ((Get-Item -LiteralPath $Venv).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'venv must not be a junction/symlink.' }
        if (-not (Test-Path -LiteralPath (Join-Path $Venv 'pyvenv.cfg'))) { throw 'Existing venv is incomplete. Use a new test folder; no existing environment will be deleted.' }
    } else { Checked $PythonPath @('-I','-m','venv',$Venv) }
    Checked $Py @('-I','-c',"import sys,pathlib; assert sys.prefix!=sys.base_prefix and sys.version_info[:2]==(3,12); assert pathlib.Path(sys.prefix).resolve()==pathlib.Path(sys.argv[1]).resolve(); print('Isolated test environment:',sys.prefix)",$Venv)
    $Log = Join-Path $Runtime 'install.log'
    Start-Transcript -Path $Log -Append | Out-Null
    $env:TEMP = Join-Path $Runtime 'temp'; $env:TMP = $env:TEMP
    New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
    Checked $Py @('-m','pip','--isolated','install','--no-cache-dir','--index-url','https://pypi.org/simple','pip==25.3','setuptools==80.9.0','wheel==0.45.1')
    # --no-deps here prevents an accidental CPU wheel from another index. Resolve dependencies below.
    Checked $Py @('-m','pip','--isolated','install','--no-cache-dir','--no-deps','--index-url','https://download.pytorch.org/whl/cu128','torch==2.10.0+cu128','torchvision==0.25.0+cu128')
    Checked $Py @('-m','pip','--isolated','install','--no-cache-dir','--index-url','https://pypi.org/simple','-c',(Join-Path $Here 'constraints.txt'),'-r',(Join-Path $Here 'requirements-win.txt'))
    $Archive = Join-Path $Runtime ('sam3-' + $Commit + '.zip')
    if (-not (Test-Path -LiteralPath $Archive)) {
        Invoke-WebRequest -UseBasicParsing -Uri ('https://codeload.github.com/facebookresearch/sam3/zip/' + $Commit) -OutFile $Archive -TimeoutSec 900
    }
    if ((Get-FileHash -LiteralPath $Archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $ArchiveHash) {
        throw 'Official source archive hash mismatch. No source extracted; do not disable the check. Keep the log and use a fresh test folder.'
    }
    $Source = Join-Path $Runtime 'sam3_source'
    Checked $Py @('-I',(Join-Path $Here 'source_install.py'),$Archive,$Source)
    Checked $Py @('-m','pip','--isolated','install','--no-cache-dir','--no-build-isolation','--index-url','https://pypi.org/simple','-c',(Join-Path $Here 'constraints.txt'),'-e',$Source)
    Checked $Py @('-m','pip','check')
    & $Py -m pip freeze | Set-Content -LiteralPath (Join-Path $Runtime 'installed_versions.txt') -Encoding UTF8
    if ($LASTEXITCODE -ne 0) { throw 'pip freeze failed' }
    Stop-Transcript | Out-Null
    Write-Host 'Installed into runtime/venv only. No model was loaded yet.'
    Write-Host 'Next: 2_START.bat -> Diagnostics GPU + SHA -> choose your photo.'
    exit 0
} catch {
    Write-Host ('INSTALL FAILED: ' + $_.Exception.Message)
    try { Stop-Transcript | Out-Null } catch {}
    exit 1
}
