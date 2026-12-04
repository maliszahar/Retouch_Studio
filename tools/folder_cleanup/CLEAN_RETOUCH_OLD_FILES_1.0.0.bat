@echo off
setlocal DisableDelayedExpansion
title Retouch Studio safe cleanup 1.0.0 - MODELS AND ZIPS PRESERVED
echo === Retouch Studio safe cleanup 1.0.0 ===
echo Only listed old files can be moved to backup. No permanent deletion.
set "RS_CLEAN_SELF=%~f0"
set "RS_CLEAN_ROOT=%~dp0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$content=[IO.File]::ReadAllText($env:RS_CLEAN_SELF); $marker='#==RS_'+'CLEANUP_PAYLOAD=='; $offset=$content.IndexOf($marker); if($offset -lt 0){exit 1}; & ([ScriptBlock]::Create($content.Substring($offset+$marker.Length))) -Root $env:RS_CLEAN_ROOT"
set "RC=%errorlevel%"
echo.
pause
exit /b %RC%
#==RS_CLEANUP_PAYLOAD==
param([Parameter(Mandatory=$true)][string]$Root)
# Standalone cleanup 1.0.0, application remains 2.0.21.
# No permanent deletion. No directory moves. Models and ZIPs NEVER moved/read.
$ErrorActionPreference = 'Stop'
$Root = [IO.Path]::GetFullPath($Root).TrimEnd([IO.Path]::DirectorySeparatorChar)
$Expected = ConvertFrom-Json @'
{
  "CONFIGURE_SAM31.bat": "D60B1CC998BA3224DA11041273780A13A3470C27A2FDD700023F83C1BD97C3C6",
  "HOW_TO_UPDATE.txt": "B0D90E05DE3B406FD088125AE7AF714827052A71F94CB18F37C1CC0594398251",
  "INSTALL_REQUIREMENTS.bat": "B1E0F6C15B36C14210473857F4D92B84272B367482FC30D422C9952484373087",
  "REGISTER_START_BUTTON.bat": "F9DF91513904D23D4283EEBBBCBF30B7799F1EDCF589D16142E59ADED0D73F27",
  "START_LOCAL_ENGINE.bat": "6E1ED1A1120F92910ADE0AD67547BD34DBB96C9D9FD1A4600A113C676D848A7C",
  "STOP_LOCAL_ENGINE.bat": "B2B51ECC843F368A06223FB38108974CE88934ED1A7B045EAA81E873CDB6053B",
  "collapsible_ui.js": "AB0CB5A6E53FEC3AD28F3A2C676B4A6F2CFF863E5AF97B7C2577EBFB222895E8",
  "configure_sam31.ps1": "0D00807A686D5AE20754A6E2DB447BF77A1092A2D4F158978F809690F303EB9B",
  "engine_connection.js": "3DAE64B2774F5ECA2E3E3BEF3360D798FA00BB9528FB6CFF30FB1372EB8F096B",
  "engine_control.ps1": "D2FD0AB37AA801517071EBB9A242053A11654A035CB4431BB111E25D298856C2",
  "engine_start.ps1": "31DDDF16D5CA84474E1F01BA5B6A3E030662955983D7C2E6C29C8466478936C8",
  "icons/panel-dark.png": "C118D3DEF87C33D20B44D7B05BD0D1E17D7CAD7251AE093068979C63B00E2336",
  "icons/panel-dark@1x.png": "C118D3DEF87C33D20B44D7B05BD0D1E17D7CAD7251AE093068979C63B00E2336",
  "icons/panel-dark@2x.png": "9E91D96C81DDA9F4DB1238447C5719FD3A26C79B7A6F7946424AD02190D021DF",
  "icons/panel-light.png": "C118D3DEF87C33D20B44D7B05BD0D1E17D7CAD7251AE093068979C63B00E2336",
  "icons/panel-light@1x.png": "C118D3DEF87C33D20B44D7B05BD0D1E17D7CAD7251AE093068979C63B00E2336",
  "icons/panel-light@2x.png": "9E91D96C81DDA9F4DB1238447C5719FD3A26C79B7A6F7946424AD02190D021DF",
  "index.html": "758613F0E514BA976C4E1E0F0BA49B88B350F72EDA18148DAA3DD04E5E4DC41D",
  "main.js": "8866ED39DFDEBE6BBFCF1E401F7F0123121B61627431CE34410AF0CAE9CD12CD",
  "manifest.json": "D179471D1EE9DAF6DED3876750E87D619AD67C35DE3621065A2CBA36E82AF412",
  "mask_composition.py": "36B07F62873495F08E526E3DD1C84EE6845DC7DB9995039653EF2DF30AE44E33",
  "people_worker.py": "918F34468AC5EDA16CC9DB13B7914954922B459EAA7219A9A3E9F3289FFCA3C6",
  "people_workflow.py": "CEF5F399CFF5438FDF02C5DEB7CF1EA2639AE4825AE2DCEAB09C08602BD46A5B",
  "perf_trace.js": "F99D346BD5BA0B01969BD5E7DCFD1A536D0D4DF7AFA76A4CB0A59681CEB86BB4",
  "perf_trace.py": "0C9324255585EF367A9784CDB041E6253539A452AB32C836D3733B088C689AA8",
  "register_engine.ps1": "26A99AD703033ABB1D12750A105306D8342B61197D2D41FD14B7FABB906D8965",
  "requirements.txt": "A9D0EB8097202D08B29E31F62FE7E789FD3D821AC9EF74562FACC27866C66E9E",
  "sam31_contact.py": "924835516CB21A54EE1EBEEB72C0DA68C04A9D60CDD06DD8C9B53337A7597269",
  "sam31_gpu_probe.py": "6E70CA3EC468AED9AB1466ABD2AB43200927D217BE1C35887FE09A820AA61614",
  "sam31_model.py": "2EA8ADB9D5467922E047C702047CB48BE35710ED861AAFBB81FE67E4D8123E7E",
  "sam31_runtime.py": "99DF7DF6E87964123744464CBCE57BC2FBC3844A516F14EC37D4B2F985B3176E",
  "sam31_worker.py": "E9A834EEE0F030FCD7D15541865155908ACA4A5F411661C28A054B01FB78EC86",
  "server.py": "5023B749C8EB25665FFBCF10D939C0F587415755D8B3F8A9B143D53967BAC330",
  "styles.css": "FBD9173F34ACBD261EE3CB264BCBD2F8FC15FA3F32B94838D4DD6268547ACDF7",
  "workflow_panel.js": "D5FB4ABCD8E05749380B168751AEDC8FBF24F536108384230F506DA6C7C771DD",
  "workflow_state.js": "B7A16488E3A186E7A37B59A71B175820C5DB404157F75C90C88D4FC2F323A694"
}
'@
$Wrappers = ConvertFrom-Json @'
{
  "REGISTER_START_BUTTON.bat": "1F92C2BC8B6B69D2B1843147ED000289A0866610422407C660A1E6DE463AF95C",
  "START_LOCAL_ENGINE.bat": "4BDA4D28484783AECA96D49898A00E5486F29C0D6797B4B39A5E973DE9618BFC",
  "STOP_LOCAL_ENGINE.bat": "538D347E51870B6CC382D998A209693B4D68B67B34146603F6ACDCDEBDE1FBAB"
}
'@
$Legacy = ConvertFrom-Json @'
{
  "manifest.json": "EEBA11A99123412B5186BE56F21C4DF811B5FFE89E0B1ECF248A210662D44D36",
  "RS_ENGINE_HIDDEN_START.vbs": "2D19EA1ED0939E62F6AE475D7AB3CDBB505C1012EFE657D27713E7D5A8B56C31",
  "local_engine/local_engine/manifest.json": "F99EE3A6B35112C3AD3B8F104830717C6819AC856F528A32320843162930CB2E",
  "local_engine/local_engine/server.py": "91CC98D03011F468CAEC0D1854943DDFC7D4B4C0F026C0D225149009AFF79873",
  "local_engine/local_engine/START_LOCAL_ENGINE.bat": "D22047BF6D9D5F3AB73F77C211B14636A285E3D4EDE50443F80E9730036ED25E"
}
'@
$Duplicates = @('PLAN_uk.md','README_uk.md','README_UK.txt','RETUCH_PIPELINE_DESIGN.md','START_HERE_uk.txt','TEXT_ENCODING_LICENSE.md')
$OldCCX = 'local_engine/Retouch_Studio_1.1.9.ccx'
$ProtectedExtensions = @('.zip','.pt','.pth','.onnx','.tflite','.task','.safetensors','.bin','.ckpt','.pb','.h5','.hdf5','.gguf','.engine','.plan','.npy','.npz','.pkl','.pickle','.jpg','.jpeg','.png','.bmp','.tif','.tiff','.psd','.psb')
$Allowed = @($Legacy.PSObject.Properties.Name) + @($Duplicates | ForEach-Object { 'local_engine/' + $_ }) + @($OldCCX)
$Plan = New-Object 'System.Collections.Generic.List[object]'
$Notes = New-Object 'System.Collections.Generic.List[string]'
function Is-Link($Item) { return ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0 }
function Get-SafeFile([string]$Relative) {
    if ([IO.Path]::IsPathRooted($Relative)) { throw 'Absolute candidate paths are forbidden.' }
    $current = $Root
    foreach ($part in ($Relative -split '[\\/]')) {
        if (-not $part -or $part -eq '.' -or $part -eq '..') { throw 'Unsafe relative path.' }
        $current = Join-Path $current $part
        $item = Get-Item -LiteralPath $current -Force -ErrorAction SilentlyContinue
        if (-not $item) { return $null }
        if (Is-Link $item) { throw ('Link/junction rejected: ' + $Relative) }
    }
    if ($item.PSIsContainer) { throw ('A directory is never a cleanup candidate: ' + $Relative) }
    return $item
}
function File-Hash([string]$Relative) {
    $item = Get-SafeFile $Relative
    if (-not $item) { return $null }
    if ($item.Length -gt 2097152) { throw ('Unexpectedly large source file; not read: ' + $Relative) }
    if ($item.Extension -in $ProtectedExtensions) { throw ('Protected file; not read: ' + $Relative) }
    return (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash
}
function Read-Registry([string]$Subkey, [string]$Name) {
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey($Subkey, $false)
    if (-not $key) { return $null }
    try { return $key.GetValue($Name, $null) } finally { $key.Close() }
}
function Check-ActiveEngine {
    $expectedDir = Join-Path $Root 'local_engine'
    $vbs = Join-Path $expectedDir 'RS_ENGINE_HIDDEN_START.vbs'
    $command = [string](Read-Registry 'Software\Classes\retouchstudio\shell\open\command' '')
    $wscript = Join-Path $env:WINDIR 'System32\wscript.exe'
    $expectedCommand = '"{0}" "{1}"' -f $wscript, $vbs
    if ($command -ine $expectedCommand) { throw 'Protocol does not point to the current local_engine VBS. Cleanup cancelled.' }
    if ($null -ne (Read-Registry 'Software\Microsoft\Windows\CurrentVersion\Run' 'RetouchStudioEngine')) {
        throw 'Old Windows login autostart still exists. Run the current REGISTER_START_BUTTON.bat first.'
    }
    try { $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/health' -TimeoutSec 3 -UseBasicParsing }
    catch { throw 'Open the current Photoshop plugin and wait for engine readiness, then run this BAT again. No files moved.' }
    if ($health.service -ne 'retouch-studio-local-engine' -or $health.engine_build -ne '2.0.21' -or $health.ready -ne $true -or $health.startup_error) {
        throw 'Current ready Retouch Studio 2.0.21 was not verified. Cleanup cancelled.'
    }
    if (-not $health.engine_dir -or [IO.Path]::GetFullPath([string]$health.engine_dir).TrimEnd('\') -ine $expectedDir) {
        throw 'Live engine is using another folder. Cleanup cancelled.'
    }
}
function Check-CurrentFiles {
    foreach ($property in $Expected.PSObject.Properties) {
        $item = Get-SafeFile ('local_engine/' + $property.Name)
        # Required application icons are read only for verification, NEVER moved.
        if (-not $item -or $item.Length -gt 2097152 -or (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash -ne $property.Value) {
            throw ('Current file differs from 2.0.21: ' + $property.Name + '. No cleanup allowed.')
        }
    }
    foreach ($property in $Wrappers.PSObject.Properties) {
        if ((File-Hash $property.Name) -ne $property.Value) { throw ('Root BAT is not current: ' + $property.Name) }
    }
}
function Is-OldCCX {
    $file = Get-SafeFile $OldCCX
    if (-not $file) { return $false }
    if ($file.Length -gt 2097152) { return $false }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $archive = [IO.Compression.ZipFile]::OpenRead($file.FullName)
    try {
        # Unexpected embedded model/archive data is protected, even in an old CCX.
        foreach ($entry in $archive.Entries) {
            if ([IO.Path]::GetExtension($entry.FullName) -in @('.zip','.pt','.pth','.onnx','.tflite','.task','.safetensors','.bin','.ckpt','.pb','.h5','.hdf5','.gguf','.engine','.plan','.npy','.npz','.pkl','.pickle')) { return $false }
        }
        $entry = $archive.GetEntry('manifest.json')
        if (-not $entry -or $entry.Length -gt 65536) { return $false }
        $reader = New-Object IO.StreamReader($entry.Open())
        try { $manifest = $reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
        return $manifest.id -eq 'ua.agentmode.retouchstudio' -and $manifest.version -eq '1.1.9'
    } finally { $archive.Dispose() }
}
function Add-Candidate([string]$Relative, [string]$Digest, [string]$Reason) {
    if ($Relative -notin $Allowed -or $Relative -in @($Wrappers.PSObject.Properties.Name)) { throw 'Candidate is outside the exact cleanup allowlist.' }
    if ([IO.Path]::GetExtension($Relative) -in $ProtectedExtensions) { throw 'Protected extension rejected.' }
    # The active source files and icons are a second independent exclusion set.
    if ($Relative.StartsWith('local_engine/')) {
        $activeName = $Relative.Substring('local_engine/'.Length)
        if ($activeName -in @($Expected.PSObject.Properties.Name)) { throw 'Active engine file rejected.' }
    }
    $Plan.Add([pscustomobject]@{Path=$Relative; Hash=$Digest; Reason=$Reason})
}
$Journal = $null
try {
    $base = Get-Item -LiteralPath $Root -Force
    if (-not $base.PSIsContainer -or (Is-Link $base)) { throw 'Use the real Retouch_Studio folder, not a link.' }
    $parent = $base.Parent
    while ($parent) {
        if (Is-Link $parent) { throw 'An ancestor is a link/junction. Cleanup cancelled.' }
        $parent = $parent.Parent
    }
    Check-ActiveEngine
    Check-CurrentFiles
    foreach ($property in $Legacy.PSObject.Properties) {
        $hash = File-Hash $property.Name
        if ($null -eq $hash) { $Notes.Add('ABSENT: ' + $property.Name); continue }
        if ($hash -ne $property.Value) { $Notes.Add('KEEP - differs from audited old file: ' + $property.Name); continue }
        Add-Candidate $property.Name $hash 'Exact old-file hash from audit'
    }
    foreach ($name in $Duplicates) {
        $relative = 'local_engine/' + $name
        $hash = File-Hash $relative
        if ($null -eq $hash) { continue }
        $twin = File-Hash $name
        if ($null -ne $twin -and $hash -eq $twin) { Add-Candidate $relative $hash 'Duplicate document; identical root copy is preserved' }
        else { $Notes.Add('KEEP - no identical root document: ' + $relative) }
    }
    if (Get-SafeFile $OldCCX) {
        try {
            if (Is-OldCCX) { Add-Candidate $OldCCX (File-Hash $OldCCX) 'Verified CCX manifest 1.1.9; current 2.0.21 CCX preserved' }
            else { $Notes.Add('KEEP - old CCX identity was not verified') }
        } catch { $Notes.Add('KEEP - old CCX could not be safely read') }
    }
    Write-Host 'MODELS, ALL ZIPs, SETTINGS, SAM/LASSO/TEST FOLDERS AND CACHES ARE PRESERVED.'
    Write-Host 'No whole folders will be removed. No permanent deletion.'
    foreach ($note in $Notes) { Write-Host $note }
    if ($Plan.Count -eq 0) { Write-Host 'Nothing to move. No files changed.'; exit 0 }
    Write-Host 'Only these exact old files will be moved to a NEW backup folder:'
    foreach ($candidate in $Plan) { Write-Host ('  ' + $candidate.Path + ' -- ' + $candidate.Reason) }
    $answer = Read-Host 'Type CLEAN to confirm. Enter cancels'
    if ($answer -cne 'CLEAN') { Write-Host 'Cancelled. No files changed.'; exit 0 }
    # Second complete validation AFTER the preview/confirmation, before any move.
    Check-ActiveEngine
    Check-CurrentFiles
    foreach ($candidate in $Plan) {
        if ((File-Hash $candidate.Path) -ne $candidate.Hash) { throw ('File changed after preview; cleanup cancelled: ' + $candidate.Path) }
        if ($candidate.Reason.StartsWith('Duplicate document;')) {
            $twin = $candidate.Path.Substring('local_engine/'.Length)
            if ((File-Hash $twin) -ne $candidate.Hash) { throw ('Root document changed after preview: ' + $twin) }
        }
    }
    $Backup = Join-Path $Root ('_RS_CLEANUP_BACKUP_1.0.0_' + (Get-Date -Format 'yyyyMMdd_HHmmss') + '_' + [Guid]::NewGuid().ToString('N'))
    if (Test-Path -LiteralPath $Backup) { throw 'Backup destination already exists; cancelled.' }
    $null = [IO.Directory]::CreateDirectory($Backup)
    $stream = New-Object IO.FileStream((Join-Path $Backup 'CLEANUP_REPORT.txt'), [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
    $Journal = New-Object IO.StreamWriter($stream, (New-Object Text.UTF8Encoding($true)))
    $Journal.AutoFlush = $true
    $Journal.WriteLine('RETOUCH SAFE CLEANUP 1.0.0 -- NO PERMANENT DELETION')
    $Journal.WriteLine('Root: ' + $Root)
    $Journal.WriteLine('Models/ZIPs/settings/test folders preserved. Only exact listed files moved.')
    $Journal.WriteLine('To restore: copy a file from its relative path here back under Root; never overwrite a newer file blindly.')
    foreach ($candidate in $Plan) { $Journal.WriteLine('PLAN ' + $candidate.Path + ' SHA256=' + $candidate.Hash) }
    foreach ($candidate in $Plan) {
        # Re-check each path/hash immediately before its individual non-overwriting move.
        $source = Get-SafeFile $candidate.Path
        if (-not $source -or (File-Hash $candidate.Path) -ne $candidate.Hash) { throw ('Changed during cleanup, remaining moves cancelled: ' + $candidate.Path) }
        $destination = Join-Path $Backup $candidate.Path
        $null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($destination))
        $Journal.WriteLine('MOVING ' + $candidate.Path)
        [IO.File]::Move($source.FullName, $destination)
        if ((Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash -ne $candidate.Hash) { throw 'Backup verification failed. File remains in backup; no deletion attempted.' }
        $Journal.WriteLine('MOVED_AND_VERIFIED ' + $candidate.Path)
    }
    $Journal.WriteLine('COMPLETE')
    $Journal.Dispose(); $Journal = $null
    Write-Host ('Complete. Files moved: ' + $Plan.Count)
    Write-Host ('BACKUP AND REPORT: ' + $Backup)
    Write-Host 'No models or ZIPs were moved or deleted. Keep the backup for now.'
    exit 0
} catch {
    $message = $_.Exception.Message
    if ($Journal) { try { $Journal.WriteLine('STOPPED: ' + $message); $Journal.Dispose() } catch {} }
    Write-Host ('STOPPED: ' + $message)
    Write-Host 'No permanent deletion was performed. Any already moved files remain in the backup with a journal.'
    exit 1
}
