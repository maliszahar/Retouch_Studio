# Retouch Studio 2.0.38: per-user watchdog, no elevation or downloads.
param([string]$Version = '2.0.38')
$ErrorActionPreference = 'Stop'
$Here = $PSScriptRoot
$StopFile = Join-Path $Here 'stop.flag'
$mutex = $null
$owned = $false
$child = $null

function Test-PythonVersion([string]$Path, [string[]]$Prefix) {
    $before = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & $Path @Prefix -c 'import sys; raise SystemExit(0 if (3,10) <= sys.version_info[:2] < (3,13) else 1)' 2>$null | Out-Null
        return $LASTEXITCODE -eq 0
    } catch { return $false }
    finally { $ErrorActionPreference = $before }
}
try {
    # Hold this lock for the whole server/watchdog lifetime, not just the health
    # probe. Two protocol clicks/panels cannot race while Python is still loading.
    $mutex = New-Object System.Threading.Mutex($false, 'Local\RetouchStudioEngine-8765')
    try { $owned = $mutex.WaitOne(0) }
    catch [System.Threading.AbandonedMutexException] { $owned = $true }
    if (-not $owned) {
        Write-Host 'Retouch Studio is already running or starting. No duplicate was launched.'
        exit 0
    }
    & (Join-Path $PSHOME 'powershell.exe') -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Here 'engine_control.ps1') -Action Prepare -Version $Version
    $controlCode = $LASTEXITCODE
    if ($controlCode -eq 0) { exit 0 }
    if ($controlCode -ne 10) { throw 'Engine preparation failed. No server was launched.' }
    $python = $null
    $candidate = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
    if ((Test-Path -LiteralPath $candidate -PathType Leaf) -and (Test-PythonVersion $candidate @())) {
        $python = $candidate
    }
    if (-not $python) {
        $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
        if ($launcher) {
            foreach ($ver in @('3.12','3.11','3.10')) {
                if (Test-PythonVersion $launcher.Source @("-$ver")) {
                    # Run the interpreter itself, not py.exe's waiting parent:
                    # Stop during early imports must also stop this exact child.
                    $resolved = & $launcher.Source "-$ver" -c 'import sys; print(sys.executable)'
                    if ($LASTEXITCODE -eq 0 -and $resolved -and (Test-Path -LiteralPath ([string]$resolved) -PathType Leaf)) {
                        $python = ([string]$resolved).Trim()
                        break
                    }
                }
            }
        }
    }
    if (-not $python) { throw 'Python 3.10 - 3.12 not found. Use the existing engine environment; nothing was installed.' }
    $env:PYTHONUNBUFFERED = '1'
    $env:PYTHONIOENCODING = 'utf-8'
    $script = Join-Path $Here 'server.py'
    # File path is a native process argument, not a cmd/URL expression.
    $arguments = @(('"{0}"' -f $script))
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        if (Test-Path -LiteralPath $StopFile) { exit 0 }
        Write-Host ("{0:u} Starting Retouch Studio {1}, attempt {2}/3" -f (Get-Date), $Version, $attempt)
        $child = Start-Process -FilePath $python -ArgumentList $arguments -WorkingDirectory $Here -NoNewWindow -PassThru
        $null = $child.Handle  # retain exit-code information even for a fast exit
        while (-not $child.WaitForExit(250)) {
            if (Test-Path -LiteralPath $StopFile) {
                # This is only the child we just created, never an arbitrary PID.
                $child.Kill()
                $child.WaitForExit()
                exit 0
            }
        }
        $code = $child.ExitCode
        $child.Dispose()
        $child = $null
        if ((Test-Path -LiteralPath $StopFile) -or $code -eq 0) { exit 0 }
        Write-Host ("{0:u} Engine exited with code {1}." -f (Get-Date), $code)
        if ($attempt -lt 3) { Start-Sleep -Seconds 3 }
    }
    throw 'Engine failed 3 times. See engine_launcher.log and engine_log.txt; automatic retries stopped.'
} catch {
    Write-Host ("{0:u} Launch failed: {1}" -f (Get-Date), $_.Exception.Message)
    exit 1
} finally {
    if ($child) {
        # No orphan from an exception in this wrapper.
        try { if (-not $child.HasExited) { $child.Kill(); $child.WaitForExit() } } catch {}
        $child.Dispose()
    }
    if ($owned) { $mutex.ReleaseMutex() }
    if ($mutex) { $mutex.Dispose() }
}
