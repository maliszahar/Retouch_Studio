@echo off
setlocal DisableDelayedExpansion
title Retouch Studio folder audit 1.0.0 - READ ONLY
echo === Retouch Studio folder audit 1.0.0 ===
echo READ ONLY. ZIP archives will not be touched. No administrator required.
set "RS_AUDIT_SELF=%~f0"
set "RS_AUDIT_ROOT=%~dp0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$content=[IO.File]::ReadAllText($env:RS_AUDIT_SELF); $marker='#==RS_'+'POWERSHELL_PAYLOAD=='; $offset=$content.IndexOf($marker); if($offset -lt 0){exit 1}; & ([ScriptBlock]::Create($content.Substring($offset+$marker.Length))) -Root $env:RS_AUDIT_ROOT"
set "RC=%errorlevel%"
echo.
pause
exit /b %RC%
#==RS_POWERSHELL_PAYLOAD==
param([Parameter(Mandatory=$true)][string]$Root)
# Retouch folder audit 1.0.0. Read-only except for a NEW report beside this BAT.
# Does not delete/move/rename files, change registry, start/stop the engine,
# recurse into models/photos/runtimes, or open/hash/change any .zip archive.
$ErrorActionPreference = 'Stop'
$Root = [IO.Path]::GetFullPath($Root).TrimEnd([IO.Path]::DirectorySeparatorChar)
$ExpectedVersion = '2.0.21'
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
$Lines = New-Object 'System.Collections.Generic.List[string]'
function Add-Line([string]$Text = '') { $Lines.Add($Text) }
function Is-Link($Item) { return ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0 }
function Safe-Item([string]$Relative) {
    # Walk every component, not just the final file: never follow a junction.
    $current = $Root
    foreach ($part in ($Relative -split '[\\/]')) {
        if (-not $part) { continue }
        if ($part -eq '..') { throw 'Parent traversal is not allowed.' }
        $current = Join-Path $current $part
        $item = Get-Item -LiteralPath $current -Force -ErrorAction SilentlyContinue
        if (-not $item) { return $null }
        if (Is-Link $item) { return $null }
    }
    return $item
}
function Hash-SmallSource([string]$Relative) {
    $item = Safe-Item $Relative
    if (-not $item -or $item.PSIsContainer) { return 'MISSING_OR_LINK' }
    if ($item.Extension -ieq '.zip') { throw 'ZIP read is forbidden.' }
    if ($item.Length -gt 2097152) { return 'SKIPPED_OVER_2MB' }
    try { return (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash }
    catch { return 'READ_ERROR' }
}
function Root-Listing([string]$Relative) {
    if ($Relative) { $folder = Safe-Item $Relative } else { $folder = Get-Item -LiteralPath $Root }
    if (-not $folder -or -not $folder.PSIsContainer) { return }
    Add-Line ('FOLDER: ' + $folder.FullName)
    foreach ($entry in (Get-ChildItem -LiteralPath $folder.FullName -Force | Sort-Object Name)) {
        # ZIP filenames, contents, timestamps and hashes are not collected.
        if ($entry.Extension -ieq '.zip') { continue }
        if (Is-Link $entry) { Add-Line ('  [LINK - NOT FOLLOWED] ' + $entry.Name); continue }
        if ($entry.PSIsContainer) { Add-Line ('  [DIR - NO RECURSION] ' + $entry.Name); continue }
        # Never list arbitrary photo/document names; only known application types.
        if ($entry.Extension -notin @('.bat','.ps1','.vbs','.js','.py','.json','.html','.css','.txt','.md','.ccx','.onnx','.tflite','.task','.pt','.pth','.log') -and $entry.Name -ne 'stop.flag') { continue }
        if ($entry.Name -like 'RS_FOLDER_AUDIT_*') { continue }
        Add-Line ('  {0} ({1} bytes)' -f $entry.Name, $entry.Length)
    }
    Add-Line
}
function Read-FixedRegistry([string]$Subkey, [string]$Name) {
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey($Subkey, $false)
    if (-not $key) { return '[absent]' }
    try {
        $value = $key.GetValue($Name, $null)
        if ($null -eq $value) { return '[absent]' }
        return [string]$value
    } finally { $key.Close() }
}
try {
    $base = Get-Item -LiteralPath $Root -Force
    if (-not $base.PSIsContainer -or (Is-Link $base)) { throw 'Put this BAT into the real Retouch_Studio folder, not a link.' }
    # Also reject a junction/symlink anywhere above the selected folder.
    $parent = $base.Parent
    while ($parent) {
        if (Is-Link $parent) { throw 'An ancestor folder is a link/junction; audit cancelled.' }
        $parent = $parent.Parent
    }
    if (-not (Safe-Item 'local_engine\server.py')) { throw 'Wrong folder: local_engine\server.py is missing. No report was written.' }
    Add-Line 'RETOUCH STUDIO FOLDER AUDIT 1.0.0'
    Add-Line ('Expected application build: ' + $ExpectedVersion)
    Add-Line ('ROOT: ' + $Root)
    Add-Line 'READ ONLY. No deletion, moving, registry changes or engine launching.'
    Add-Line 'ZIP archives excluded. No photos, settings contents or model hashes collected.'
    Add-Line
    Add-Line '=== 1. TOP-LEVEL STRUCTURE (NO RECURSIVE SCAN) ==='
    Root-Listing ''
    Root-Listing 'local_engine'
    Add-Line '=== 2. EXPECTED ENGINE FILES: TWO INDEPENDENT HASH PASSES ==='
    $First = @{}
    $Second = @{}
    $names = @($Expected.PSObject.Properties.Name | Sort-Object)
    foreach ($name in $names) { $First[$name] = Hash-SmallSource ('local_engine\' + $name) }
    foreach ($name in $names) { $Second[$name] = Hash-SmallSource ('local_engine\' + $name) }
    $ok = 0
    foreach ($name in $names) {
        $status = 'MATCH_2_PASSES'
        if ($First[$name] -ne $Second[$name]) { $status = 'CHANGED_DURING_AUDIT' }
        elseif ($First[$name] -in @('MISSING_OR_LINK','SKIPPED_OVER_2MB','READ_ERROR')) { $status = $First[$name] }
        elseif ($First[$name] -ne $Expected.$name) { $status = 'DIFFERS_FROM_2_0_21' }
        else { $ok++ }
        Add-Line ('{0}: {1}' -f $status, $name)
    }
    Add-Line ('Matching current engine files: {0}/{1}' -f $ok, $names.Count)
    Add-Line
    Add-Line '=== 3. ROOT BAT WRAPPERS (TWO PASSES) ==='
    foreach ($property in $Wrappers.PSObject.Properties) {
        $a = Hash-SmallSource $property.Name
        $b = Hash-SmallSource $property.Name
        $status = 'CURRENT_WRAPPER'
        if ($a -ne $b) { $status = 'CHANGED_DURING_AUDIT' }
        elseif ($a -ne $property.Value) { $status = 'OLD_OR_DIFFERENT_WRAPPER - REVIEW, DO NOT DELETE YET' }
        Add-Line ($status + ': ' + $property.Name)
    }
    Add-Line
    Add-Line '=== 4. POSSIBLE NESTED APPLICATION COPIES (NOT DELETION APPROVAL) ==='
    foreach ($rel in @('', 'local_engine', 'local_engine\local_engine', 'Retouch_Studio', 'Retouch_Studio\local_engine', 'Retouch_Studio_1.9.3', 'Retouch_Studio_1.9.3\local_engine')) {
        foreach ($file in @('manifest.json','server.py','START_LOCAL_ENGINE.bat','register_engine.ps1','RS_ENGINE_HIDDEN_START.vbs')) {
            $path = if ($rel) { Join-Path $rel $file } else { $file }
            $item = Safe-Item $path
            if (-not $item -or $item.PSIsContainer -or $item.Length -gt 2097152) { continue }
            Add-Line ($path + ': ' + (Hash-SmallSource $path))
            # Only extract version declarations / generated launcher command lines.
            # No settings, model data, log body or arbitrary source is included.
            if ($file -eq 'manifest.json') {
                try { $manifest = Get-Content -LiteralPath $item.FullName -Raw -Encoding UTF8 | ConvertFrom-Json; Add-Line ('  manifest version=' + $manifest.version + '; id=' + $manifest.id) }
                catch { Add-Line '  manifest unreadable/invalid JSON' }
            } elseif ($file -eq 'RS_ENGINE_HIDDEN_START.vbs') {
                $text = Get-Content -LiteralPath $item.FullName -Raw
                foreach ($line in ($text -split '\r?\n')) {
                    if ($line -match '^\s*(shell\.CurrentDirectory|shell\.Run|CreateObject\("WScript\.Shell"\)\.Run)') { Add-Line ('  ' + $line.Trim()) }
                }
            } elseif ($file -eq 'server.py') {
                foreach ($line in (Get-Content -LiteralPath $item.FullName -Encoding UTF8)) {
                    if ($line -match '^ENGINE_(BUILD|VERSION)\s*=\s*["'']([0-9.]+)') { Add-Line ('  ' + $Matches[1] + '=' + $Matches[2]) }
                }
            }
        }
    }
    Add-Line
    Add-Line '=== 5. CURRENT-USER LAUNCH REGISTRATION (READ ONLY) ==='
    Add-Line ('retouchstudio command: ' + (Read-FixedRegistry 'Software\Classes\retouchstudio\shell\open\command' ''))
    Add-Line ('Legacy login Run/RetouchStudioEngine: ' + (Read-FixedRegistry 'Software\Microsoft\Windows\CurrentVersion\Run' 'RetouchStudioEngine'))
    Add-Line
    Add-Line '=== 6. LIVE HEALTH (READ ONLY, 3 SECOND TIMEOUT) ==='
    try {
        $h = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/health' -TimeoutSec 3 -UseBasicParsing
        if ($h.service -eq 'retouch-studio-local-engine') {
            Add-Line ('service=' + $h.service + '; build=' + $h.engine_build + '; ready=' + $h.ready)
            Add-Line ('LIVE engine_dir=' + $h.engine_dir)
        } else { Add-Line 'A different/unverified HTTP service replied; its body is not recorded.' }
    } catch { Add-Line 'Health unavailable; this audit does NOT start an engine.' }
    Add-Line
    Add-Line '=== 7. PRESERVE / REVIEW ==='
    Add-Line 'PRESERVE all ZIPs, models, settings.json, sam31_config.json, venv/runtime, .sam31_cache.'
    Add-Line 'PRESERVE Retouch_Lasso, Retouch_Model_Test, SAM31_Safe_Test folders and results.'
    Add-Line 'Nested application copies and old CCX/docs are REVIEW candidates only.'
    Add-Line 'Do not delete a folder if live health or the protocol registration points into it.'
    Add-Line 'This audit does not inspect Photoshop installed-plugin locations or prove which CCX is loaded.'
    Add-Line 'Send this report first. A separate exact cleanup plan must be reviewed before deletion.'
    $Report = Join-Path $Root ('RS_FOLDER_AUDIT_' + (Get-Date -Format 'yyyyMMdd_HHmmss') + '_' + [Guid]::NewGuid().ToString('N').Substring(0,6) + '.txt')
    # CreateNew fails rather than overwrite ANY existing file, even on a collision.
    $stream = New-Object IO.FileStream($Report, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
    try {
        $writer = New-Object IO.StreamWriter($stream, (New-Object Text.UTF8Encoding($true)))
        try { foreach ($line in $Lines) { $writer.WriteLine($line) } }
        finally { $writer.Dispose() }
    } finally { $stream.Dispose() }
    Write-Host 'Audit complete. No existing files were changed.'
    Write-Host ('REPORT: ' + $Report)
    Write-Host 'Send the RS_FOLDER_AUDIT_*.txt report. Do not delete anything yet.'
    exit 0
} catch {
    Write-Host ('AUDIT FAILED: ' + $_.Exception.Message)
    Write-Host 'No cleanup was attempted. Send this message.'
    exit 1
}
