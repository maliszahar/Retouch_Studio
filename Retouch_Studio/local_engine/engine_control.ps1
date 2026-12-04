param(
    [ValidateSet('Prepare','Stop')][string]$Action = 'Prepare',
    [string]$Version = '2.0.32'
)
$ErrorActionPreference = 'Stop'
$Here = $PSScriptRoot
function Health {
    try { return Invoke-RestMethod -Uri 'http://127.0.0.1:8765/health' -TimeoutSec 4 -UseBasicParsing }
    catch { return $null }
}
function Stop-VerifiedEngine($health) {
    if (-not $health -or $health.service -ne 'retouch-studio-local-engine') {
        throw 'Port 8765 is occupied by an unverified service. No process was stopped.'
    }
    $owners = @(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique)
    foreach ($ownerId in $owners) {
        $process = Get-CimInstance Win32_Process -Filter "ProcessId=$ownerId"
        if (-not $process -or $process.Name -notmatch '^python(w)?\.exe$' -or $process.CommandLine -notmatch '(?i)\bserver\.py\b') {
            throw 'Listener is not a verified Python server.py. No process was stopped.'
        }
        # Only touch a parent proven to be our BAT watchdog, never an arbitrary parent.
        $parent = Get-CimInstance Win32_Process -Filter "ProcessId=$($process.ParentProcessId)" -ErrorAction SilentlyContinue
        if ($parent -and $parent.Name -ieq 'cmd.exe' -and $parent.CommandLine -match '(?i)([A-Z]:\\[^"\r\n]*?START_LOCAL_ENGINE\.bat)') {
            $oldDir = Split-Path -Parent $Matches[1]
            Set-Content -LiteralPath (Join-Path $oldDir 'stop.flag') -Value 'stop' -Encoding ASCII
            Stop-Process -Id $parent.ProcessId -Force -ErrorAction SilentlyContinue
        }
        if ($health.engine_dir -and $health.pid -eq $ownerId) {
            $serverFile = Join-Path $health.engine_dir 'server.py'
            if (Test-Path -LiteralPath $serverFile) {
                Set-Content -LiteralPath (Join-Path $health.engine_dir 'stop.flag') -Value 'stop' -Encoding ASCII
            }
        }
        Stop-Process -Id $ownerId -Force -ErrorAction SilentlyContinue
        Wait-Process -Id $ownerId -Timeout 5 -ErrorAction SilentlyContinue
    }
}
try {
    $health = Health
    $listeners = @(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)
    if ($Action -eq 'Stop') {
        Set-Content -LiteralPath (Join-Path $Here 'stop.flag') -Value 'stop' -Encoding ASCII
        if ($listeners.Count) { Stop-VerifiedEngine $health }
        Write-Host 'Retouch Studio engine stopped (or was not running).'
        exit 0
    }
    if ($health -and $health.service -eq 'retouch-studio-local-engine' -and $health.engine_build -eq $Version) {
        Write-Host "Retouch Studio $Version is already running. Keeping this process."
        exit 0
    }
    if ($listeners.Count) { Stop-VerifiedEngine $health }
    Remove-Item -LiteralPath (Join-Path $Here 'stop.flag') -Force -ErrorAction SilentlyContinue
    exit 10  # caller may launch the new watchdog
} catch {
    Write-Host ('Engine control failed: ' + $_.Exception.Message)
    exit 1
}
