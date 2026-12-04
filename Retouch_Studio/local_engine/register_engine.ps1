# Retouch Studio 2.0.25: per-user registration; URL input is never used as a command.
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
    foreach ($name in @('engine_start.ps1', 'engine_control.ps1')) {
        if (-not (Test-Path -LiteralPath (Join-Path $here $name) -PathType Leaf)) {
            throw ('Extract the complete local_engine folder; missing ' + $name)
        }
    }
    $bat = Join-Path $here 'START_LOCAL_ENGINE.bat'
    $vbs = Join-Path $here 'RS_ENGINE_HIDDEN_START.vbs'
    $wscript = Join-Path $env:WINDIR 'System32\wscript.exe'
    if (-not (Test-Path -LiteralPath $bat) -or -not (Test-Path -LiteralPath $wscript)) {
        throw 'START_LOCAL_ENGINE.bat or Windows Script Host is missing.'
    }
    # cmd expands percent signs even inside quotes: fail clearly rather than run
    # a different path. Spaces, &, parentheses and Ukrainian names are supported.
    if ($here.Contains('%')) { throw 'Use a permanent engine folder without percent signs (%).' }
    $vbsBat = $bat.Replace('"', '""')
    $vbsDir = $here.Replace('"', '""')
    $cmd = (Join-Path $env:WINDIR 'System32\cmd.exe').Replace('"', '""')
    $script = @"
' Retouch Studio 2.0.25 - fixed command, never reads the protocol URL.
Option Explicit
Dim shell
Set shell = CreateObject("WScript.Shell")
shell.CurrentDirectory = "$vbsDir"
shell.Run """$cmd"" /d /v:off /c """"$vbsBat"" --quiet""", 0, False
"@
    # UTF-16 LE with BOM: required for Ukrainian folder names in Windows Script Host.
    Set-Content -LiteralPath $vbs -Value $script -Encoding Unicode
    $urlCommand = '"{0}" "{1}"' -f $wscript, $vbs
    $protocol = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Software\Classes\retouchstudio')
    try {
        $protocol.SetValue('', 'URL:RetouchStudio Launcher', [Microsoft.Win32.RegistryValueKind]::String)
        $protocol.SetValue('URL Protocol', '', [Microsoft.Win32.RegistryValueKind]::String)
    } finally { $protocol.Close() }
    $command = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey('Software\Classes\retouchstudio\shell\open\command')
    try { $command.SetValue('', $urlCommand, [Microsoft.Win32.RegistryValueKind]::String) }
    finally { $command.Close() }
    # Remove only our legacy login-autostart value, not other programs/settings.
    $run = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Software\Microsoft\Windows\CurrentVersion\Run', $true)
    if ($run) {
        try {
            $run.DeleteValue('RetouchStudioEngine', $false)
            if ($null -ne $run.GetValue('RetouchStudioEngine', $null)) {
                throw 'Could not disable the legacy RetouchStudioEngine login entry.'
            }
        } finally { $run.Close() }
    }
    Write-Host 'Registered the Photoshop launch button for this user. No admin required.'
    Write-Host 'Legacy Windows login autostart: OFF (RetouchStudioEngine).'
    Write-Host 'Opening the Photoshop panel starts the engine hidden when needed.'
    Write-Host ('Engine folder: ' + $here)
    Write-Host 'Hidden launch log: engine_launcher.log. Stop: STOP_LOCAL_ENGINE.bat.'
    Write-Host 'If you move local_engine, run REGISTER_START_BUTTON.bat again in the new folder.'
    exit 0
} catch {
    Write-Host ('Registration failed: ' + $_.Exception.Message)
    exit 1
}
