# Retouch Studio 2.0.17: per-user registration; URL input is never used as a command.
$ErrorActionPreference = 'Stop'
try {
    $here = [IO.Path]::GetFullPath($PSScriptRoot)
    if (-not (Test-Path -LiteralPath (Join-Path $here 'server.py'))) {
        throw 'Extract the complete local_engine folder first (server.py is missing).'
    }
    if ($env:TEMP) {
        $tempRoot = [IO.Path]::GetFullPath($env:TEMP).TrimEnd('\')
        if ($here.Equals($tempRoot, [StringComparison]::OrdinalIgnoreCase) -or
            $here.StartsWith($tempRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Extract local_engine to a permanent folder, not a ZIP/temp folder.'
        }
    }
    $bat = Join-Path $here 'START_LOCAL_ENGINE.bat'
    $vbs = Join-Path $here 'RS_ENGINE_HIDDEN_START.vbs'
    $wscript = Join-Path $env:WINDIR 'System32\wscript.exe'
    if (-not (Test-Path -LiteralPath $bat) -or -not (Test-Path -LiteralPath $wscript)) {
        throw 'START_LOCAL_ENGINE.bat or Windows Script Host is missing.'
    }
    # WScript receives but ignores the protocol URL. Only this fixed BAT can run.
    $vbsBat = $bat.Replace('"', '""')
    $vbsDir = $here.Replace('"', '""')
    $script = @"
' Retouch Studio 2.0.17 - generated hidden launcher. Keep this file.
Set shell = CreateObject("WScript.Shell")
shell.CurrentDirectory = "$vbsDir"
shell.Run """$vbsBat""", 0, False
"@
    # Unicode prevents broken registration when the folder contains Ukrainian letters.
    Set-Content -LiteralPath $vbs -Value $script -Encoding Unicode
    $runCommand = '"{0}" "{1}"' -f $wscript, $vbs
    $urlCommand = '"{0}" "{1}" "%1"' -f $wscript, $vbs
    $run = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Software\Microsoft\Windows\CurrentVersion\Run')
    try { $run.SetValue('RetouchStudioEngine', $runCommand, [Microsoft.Win32.RegistryValueKind]::String) }
    finally { $run.Close() }
    $protocol = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Software\Classes\retouchstudio')
    try {
        $protocol.SetValue('', 'URL:RetouchStudio Launcher', [Microsoft.Win32.RegistryValueKind]::String)
        $protocol.SetValue('URL Protocol', '', [Microsoft.Win32.RegistryValueKind]::String)
    } finally { $protocol.Close() }
    $command = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Software\Classes\retouchstudio\shell\open\command')
    try { $command.SetValue('', $urlCommand, [Microsoft.Win32.RegistryValueKind]::String) }
    finally { $command.Close() }
    Write-Host 'Registered Windows login autostart and the Photoshop launch button.'
    Write-Host ('Engine folder: ' + $here)
    Write-Host 'The button starts the engine hidden; use STOP_LOCAL_ENGINE.bat to stop it.'
    Write-Host 'If you move local_engine, run REGISTER_START_BUTTON.bat again in the new folder.'
    exit 0
} catch {
    Write-Host ('Registration failed: ' + $_.Exception.Message)
    exit 1
}
