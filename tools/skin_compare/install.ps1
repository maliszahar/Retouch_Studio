# Retouch Skin Compare 1.0.0. Own runtime only; no SAM/plugin environment reuse.
param([string]$PythonPath = '')
$ErrorActionPreference = 'Stop'
$Here = $PSScriptRoot
$Runtime = Join-Path $Here 'runtime'
$env:PYTHONPATH = $null
$env:PYTHONHOME = $null
function Checked([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw ('Command failed: exit ' + $LASTEXITCODE) }
}
try {
    if ($env:OS -ne 'Windows_NT') { throw 'Windows only.' }
    Write-Host 'Retouch Skin Compare 1.0.0 - experimental standalone test'
    Write-Host 'A NEW Python environment will be created in this folder/runtime/venv.'
    Write-Host 'Existing SAM, Photoshop, models, Python environments and drivers are NOT changed.'
    Write-Host 'Torch 2.10.0 CUDA 12.8 and dependencies are several GB. No system CUDA install.'
    Write-Host 'The three model bundles are downloaded separately with 2_DOWNLOAD_MODELS.bat.'
    Write-Host 'Allow about 30 GB total free disk; 32 GB host RAM recommended, not a guarantee.'
    if ((Read-Host 'Type YES to install into this test folder only') -cne 'YES') { exit 1 }
    if (-not $PythonPath) {
        if (Get-Command py -ErrorAction SilentlyContinue) {
            $PythonPath = (& py -3.12 -I -c 'import sys; print(sys.executable)')
            if ($LASTEXITCODE -ne 0) { throw 'Standard CPython 3.12 x64 not found.' }
        } else { $PythonPath = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe' }
    }
    if (-not (Test-Path -LiteralPath $PythonPath)) { throw 'Pass -PythonPath with standard Python 3.12 python.exe.' }
    Checked $PythonPath @('-I','-c',"import sys,struct,tkinter,pathlib; assert sys.version_info[:2]==(3,12) and struct.calcsize('P')==8; assert not (pathlib.Path(sys.prefix)/'conda-meta').exists(), 'Use standard CPython'")
    $Owner = Join-Path $Runtime '.skin_compare_owner'
    if (Test-Path -LiteralPath $Runtime) {
        if ((Get-Item -LiteralPath $Runtime).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'runtime cannot be a junction.' }
        if (-not (Test-Path -LiteralPath $Owner) -or (Get-Content -LiteralPath $Owner -Raw).Trim() -ne 'retouch-skin-compare-1.0.0') { throw 'runtime is not owned by this test. Use a fresh test folder.' }
    } else {
        New-Item -ItemType Directory -Path $Runtime | Out-Null
        Set-Content -LiteralPath $Owner -Value 'retouch-skin-compare-1.0.0' -Encoding ASCII
    }
    $Venv = Join-Path $Runtime 'venv'
    $Python = Join-Path $Venv 'Scripts\python.exe'
    if (Test-Path -LiteralPath $Venv) {
        if ((Get-Item -LiteralPath $Venv).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'venv cannot be a junction.' }
        if (-not (Test-Path -LiteralPath (Join-Path $Venv 'pyvenv.cfg'))) { throw 'Incomplete existing venv; nothing deleted. Use a fresh folder.' }
    } else { Checked $PythonPath @('-I','-m','venv',$Venv) }
    Checked $Python @('-I','-c',"import sys,pathlib; assert sys.prefix!=sys.base_prefix; assert pathlib.Path(sys.prefix).resolve()==pathlib.Path(sys.argv[1]).resolve(); assert 'include-system-site-packages = false' in (pathlib.Path(sys.prefix)/'pyvenv.cfg').read_text().lower()",$Venv)
    $env:TEMP = Join-Path $Runtime 'temp'; $env:TMP = $env:TEMP
    New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
    Start-Transcript -Path (Join-Path $Runtime 'install.log') -Append | Out-Null
    Checked $Python @('-I','-m','pip','--isolated','install','--no-cache-dir','--index-url','https://pypi.org/simple','pip==25.3','setuptools==80.9.0','wheel==0.45.1')
    Checked $Python @('-I','-m','pip','--isolated','install','--no-cache-dir','--no-deps','--index-url','https://download.pytorch.org/whl/cu128','torch==2.10.0+cu128','torchvision==0.25.0+cu128')
    Checked $Python @('-I','-m','pip','--isolated','install','--no-cache-dir','--only-binary=:all:','--index-url','https://pypi.org/simple','-c',(Join-Path $Here 'constraints.txt'),'-r',(Join-Path $Here 'requirements-win.txt'))
    Checked $Python @('-I','-m','pip','check')
    Checked $Python @('-I','-c',"import torch,torchvision,tkinter,pyrafuse; from transformers import Sapiens2ForSemanticSegmentation,AutoImageProcessor; assert torch.__version__=='2.10.0+cu128'; assert torchvision.__version__=='0.25.0+cu128'; assert torch.cuda.is_available(), 'CUDA unavailable; driver/RTX support needs attention'; x=torch.randn((128,128),device='cuda'); (x@x).sum().item(); torch.cuda.synchronize(); print('CUDA smoke OK:',torch.cuda.get_device_name(0))")
    Stop-Transcript | Out-Null
    Write-Host 'Installed in own runtime. GPU smoke passed, not a guarantee for all model sizes.'
    Write-Host 'Next: 2_DOWNLOAD_MODELS.bat, then 3_START_TEST.bat'
    exit 0
} catch {
    Write-Host ('INSTALL FAILED: ' + $_.Exception.Message)
    try { Stop-Transcript | Out-Null } catch {}
    exit 1
}
