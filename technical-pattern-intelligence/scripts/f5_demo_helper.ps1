# ArthaDesk F5 helper. Windows PowerShell 5.1, ASCII only. Started detached by f5_prelaunch.ps1. It never blocks F5 and never touches
# the server: it only reads it over HTTP and runs the project's own probes through run.ps1.
#   -Mode Auto       (default) start the keep-awake process, wait for /health, then warm the caches; when the full smoke is due
#                    (at most once per 60 minutes) open the visible "ArthaDesk pre-demo check" console instead.
#   -Mode KeepAwake  hold the PC and the screen awake (battery included) until the server stops listening, or 12 hours.
#   -Mode Full       visible console: warm-up, the probes, PREDEMO_STATUS.txt, a READY / NOT READY banner, then wait for Enter.
#   -Mode Quick      warm-up only.
# Results go to artifacts\release_validation\<yyyyMMdd>_predemo\ (or the folder named by -StatusDirName).
param(
    [ValidateSet('Auto', 'KeepAwake', 'Full', 'Quick')][string]$Mode = 'Auto',
    [int]$Port = 8037,
    [string]$StatusDirName = '',
    [int]$FullSmokeMinutes = 60
)
$ErrorActionPreference = 'Continue'
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$appRoot = Split-Path -Parent $scriptDir
$runPs1 = Join-Path $appRoot 'run.ps1'
$base = 'http://127.0.0.1:' + $Port

function Get-IstNow { return [DateTime]::UtcNow.AddHours(5.5) }
if (-not $StatusDirName) { $StatusDirName = (Get-IstNow).ToString('yyyyMMdd') + '_predemo' }
$statusDir = Join-Path $appRoot ('artifacts\release_validation\' + $StatusDirName)
New-Item -ItemType Directory -Force -Path $statusDir | Out-Null
$logPath = Join-Path $statusDir 'helper.log'

function Write-Log([string]$text) {
    try { Add-Content -LiteralPath $logPath -Value ((Get-IstNow).ToString('HH:mm:ss') + ' [' + $Mode + '/' + $PID + '] ' + $text) -Encoding ASCII } catch { }
}
function Test-Listening([int]$p) {
    try {
        foreach ($l in [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()) { if ($l.Port -eq $p) { return $true } }
    } catch { }
    return $false
}
function Get-ProcessesByCommand([string]$pattern) {
    try { return @(Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -and $_.CommandLine -match $pattern }) } catch { return @() }
}
function Start-Detached([string]$commandLine, [bool]$visible) {
    # WMI creates the process under the WMI service, so no terminal close or parent kill can reach it.
    if (-not $visible) {
        try {
            $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $commandLine; CurrentDirectory = $appRoot }
            if ($r -and $r.ReturnValue -eq 0) { return [int]$r.ProcessId }
        } catch { }
    }
    return 0
}
function Get-BatteryText {
    try {
        $b = Get-CimInstance Win32_Battery | Select-Object -First 1
        if (-not $b) { return 'no battery reported' }
        $where = 'on AC power'
        if ($b.BatteryStatus -eq 1) { $where = 'on battery' }
        return ('battery ' + $b.EstimatedChargeRemaining + '% ' + $where)
    } catch { return 'battery unknown' }
}
function Test-MarketOpenIst {
    $t = Get-IstNow
    if ($t.DayOfWeek -eq [DayOfWeek]::Saturday -or $t.DayOfWeek -eq [DayOfWeek]::Sunday) { return $false }
    $minutes = $t.Hour * 60 + $t.Minute
    return ($minutes -ge (9 * 60 + 15) -and $minutes -le (15 * 60 + 30))
}

# ------------------------------------------------------------------ keep awake
function Invoke-KeepAwake {
    Add-Type -Namespace ArthaDesk -Name Power -MemberDefinition '[System.Runtime.InteropServices.DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint esFlags);'
    $esContinuous = [Convert]::ToUInt32('80000000', 16)
    $flags = [Convert]::ToUInt32('80000003', 16)   # ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
    $start = Get-Date
    $reason = 'unknown'
    try {
        $previous = [ArthaDesk.Power]::SetThreadExecutionState($flags)
        Write-Log ('keep-awake on (previous state ' + $previous + '); the server must listen within 180 s, then the process ends when it stops')
        $seen = $false
        $misses = 0
        while ($true) {
            Start-Sleep -Seconds 5
            [void][ArthaDesk.Power]::SetThreadExecutionState($flags)
            $age = ((Get-Date) - $start).TotalSeconds
            if ($age -ge 12 * 3600) { $reason = 'twelve hours reached'; break }
            if (Test-Listening $Port) { $seen = $true; $misses = 0 }
            else {
                if ($seen) { $misses++; if ($misses -ge 3) { $reason = 'the server stopped listening'; break } }
                elseif ($age -ge 180) { $reason = 'the server never started listening'; break }
            }
        }
    } catch { $reason = 'error: ' + $_.Exception.Message }
    try { [void][ArthaDesk.Power]::SetThreadExecutionState($esContinuous) } catch { }
    Write-Log ('keep-awake off: ' + $reason + ' after ' + [int]((Get-Date) - $start).TotalMinutes + ' min')
}

# ------------------------------------------------------------------ warm-up
function Wait-Health([int]$seconds) {
    $end = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $end) {
        try {
            $r = Invoke-WebRequest -Uri ($base + '/health') -UseBasicParsing -TimeoutSec 3
            if ($r.StatusCode -eq 200) { return $true }
        } catch { }
        Start-Sleep -Seconds 2
    }
    return $false
}
function Invoke-Warm([string]$label, [string]$path, [bool]$show) {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $ok = $false
    $note = ''
    try {
        $r = Invoke-WebRequest -Uri ($base + $path) -UseBasicParsing -TimeoutSec 120
        $ok = ($r.StatusCode -eq 200)
    } catch { $note = $_.Exception.Message; if ($note.Length -gt 60) { $note = $note.Substring(0, 60) } }
    $row = ('{0,-44} {1,7} ms  {2}{3}' -f $label, [int]$sw.Elapsed.TotalMilliseconds, $(if ($ok) { 'ok' } else { 'FAILED' }), $(if ($note) { ' (' + $note + ')' } else { '' }))
    Write-Log ('warm ' + $row)
    if ($show) { Write-Host ('  ' + $row) }
    return @{ Row = $row; Ok = $ok }
}
function Wait-Eafhat([int]$seconds) {
    # EAF-HAT loads on a background thread after the server starts, then scores the saved stories. Wait for both (bounded), so the
    # first news view is not empty. Returns a short text for the log.
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $state = 'unknown'
    $pending = -1
    while ($sw.Elapsed.TotalSeconds -lt $seconds) {
        try {
            $r = Invoke-WebRequest -Uri ($base + '/api/model-status') -UseBasicParsing -TimeoutSec 5
            $m = ($r.Content | ConvertFrom-Json).news_model
            $state = [string]$m.state
            $pending = [int]$m.scoring.pending
            if ($state -eq 'not_available' -or $state -eq 'error') { break }
            $backlog = [string]$m.scoring.backlog
            if ($state -eq 'ready' -and $pending -eq 0 -and $backlog -ne 'building') { break }
        } catch { }
        Start-Sleep -Seconds 2
    }
    $text = ('EAF-HAT state ' + $state + ', pending ' + $pending + ', waited ' + [int]$sw.Elapsed.TotalSeconds + ' s')
    Write-Log $text
    return $text
}
function Invoke-WarmUp([bool]$show) {
    $rows = @()
    $failed = 0
    $targets = @(
        @('NIFTY 50', '%5ENSEI'), @('NIFTY Bank', '%5ENSEBANK'), @('Reliance', 'RELIANCE.NS'), @('TCS', 'TCS.NS'), @('HDFC Bank', 'HDFCBANK.NS'))
    $items = @()
    $items += , @('market directory', '/api/market')
    $items += , @('quotes board', '/api/market/quotes?symbols=%5ENSEI,%5ENSEBANK,RELIANCE.NS,HDFCBANK.NS,ICICIBANK.NS,INFY.NS,TCS.NS,SBIN.NS')
    foreach ($t in $targets) {
        $items += , @(($t[0] + ' chart 15m / 5d'), ('/api/chart/' + $t[1] + '?period=5d&interval=15m'))
        $items += , @(($t[0] + ' chart 2y daily'), ('/api/chart/' + $t[1] + '?period=2y&interval=1d'))
    }
    $eaf = Wait-Eafhat 240
    if ($show) { Write-Host ('  ' + $eaf) }
    $rows += $eaf
    foreach ($n in @(@('NIFTY 50', '%5ENSEI'), @('Eicher Motors', 'EICHERMOT.NS'), @('Reliance', 'RELIANCE.NS'))) {
        $items += , @(($n[0] + ' news and brief'), ('/api/news/stock/' + $n[1]))
    }
    foreach ($item in $items) {
        $res = Invoke-Warm $item[0] $item[1] $show
        $rows += $res.Row
        if (-not $res.Ok) { $failed++ }
    }
    return @{ Rows = $rows; Failed = $failed }
}

# ------------------------------------------------------------------ smoke probes
function Invoke-Probe([string]$name, [string[]]$arguments, [int]$timeoutSeconds, [string]$runDir) {
    $out = Join-Path $runDir ($name + '.txt')
    $err = Join-Path $runDir ($name + '.err.txt')
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $verdict = 'FAIL'
    $detail = ''
    try {
        $argList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $runPs1 + '"')) + $arguments
        $p = Start-Process -FilePath 'powershell.exe' -ArgumentList $argList -RedirectStandardOutput $out -RedirectStandardError $err -PassThru -WindowStyle Hidden
        $keepHandle = $p.Handle   # without this, Start-Process -PassThru can report an empty ExitCode
        if ($p.WaitForExit($timeoutSeconds * 1000)) {
            $p.WaitForExit()
            $text = ''
            if (Test-Path -LiteralPath $out) { $text = [System.IO.File]::ReadAllText($out) }
            $failLines = @($text -split "`r?`n" | Where-Object { $_ -match '^FAIL' }).Count
            $passLines = @($text -split "`r?`n" | Where-Object { $_ -match '^PASS' }).Count
            if ($name -eq 'news-status') {
                if ($text -match '"trained_model_available":\s*true') { $verdict = 'PASS' } else { $detail = 'sentiment model not available' }
            }
            elseif (($p.ExitCode -eq 0) -and $failLines -eq 0 -and $passLines -gt 0) { $verdict = 'PASS'; $detail = ($passLines.ToString() + ' PASS lines') }
            else { $detail = ('exit ' + $p.ExitCode + ', ' + $failLines + ' FAIL lines, ' + $passLines + ' PASS lines') }
        }
        else {
            & taskkill.exe /PID $p.Id /T /F 2>&1 | Out-Null
            $detail = ('timed out after ' + $timeoutSeconds + ' s')
        }
    } catch { $detail = $_.Exception.Message }
    $row = ('{0,-20} {1}  {2,5} s  {3}' -f $name, $verdict, [int]$sw.Elapsed.TotalSeconds, $detail)
    Write-Log ('probe ' + $row)
    return @{ Name = $name; Verdict = $verdict; Row = $row }
}
function Invoke-FullSmoke([bool]$show) {
    $stamp = (Get-IstNow).ToString('HHmmss')
    $runDir = Join-Path $statusDir ('run_' + $stamp)
    New-Item -ItemType Directory -Force -Path $runDir | Out-Null
    $sym = '^NSEI,^NSEBANK,RELIANCE.NS,TCS.NS,HDFCBANK.NS'
    $plan = @(
        @('news-status', @('-Action', 'news-status'), 120),
        @('test-live-patterns', @('-Action', 'test-live-patterns', '-Port', $Port, '-Symbols', $sym, '-Period', '5d', '-Interval', '15m'), 300),
        @('test-stock-desk', @('-Action', 'test-stock-desk', '-Port', $Port), 300),
        @('test-news', @('-Action', 'test-news', '-Port', $Port), 300),
        @('test-chat', @('-Action', 'test-chat', '-Port', $Port), 300))
    $marketOpen = Test-MarketOpenIst
    if ($marketOpen) { $plan += , @('test-market-session', @('-Action', 'test-market-session', '-Port', $Port, '-Cycles', 1), 240) }
    $results = @()
    $i = 0
    foreach ($step in $plan) {
        $i++
        if ($show) { Write-Host ('  [' + $i + '/' + $plan.Count + '] ' + $step[0] + ' ...') -ForegroundColor Cyan }
        $res = Invoke-Probe $step[0] $step[1] $step[2] $runDir
        $results += $res
        if ($show) {
            $color = 'Green'
            if ($res.Verdict -ne 'PASS') { $color = 'Red' }
            Write-Host ('      ' + $res.Row) -ForegroundColor $color
        }
    }
    $marketNote = 'market session: skipped (market closed)'
    if ($marketOpen) { $marketNote = 'market session included' }
    return @{ Results = $results; MarketNote = $marketNote; RunDir = $runDir }
}
function Write-Status($smoke) {
    $passed = @($smoke.Results | Where-Object { $_.Verdict -eq 'PASS' }).Count
    $total = @($smoke.Results).Count
    $failedNames = @($smoke.Results | Where-Object { $_.Verdict -ne 'PASS' } | ForEach-Object { $_.Name })
    $when = (Get-IstNow).ToString('HH:mm')
    if ($failedNames.Count -eq 0) { $line = ('READY - ' + $passed + '/' + $total + ' probes passed at ' + $when + ' IST') }
    else { $line = ('NOT READY - failed: ' + ($failedNames -join ', ') + ' (' + $passed + '/' + $total + ' passed at ' + $when + ' IST)') }
    $line = $line + ' | ' + $smoke.MarketNote + ' | ' + (Get-BatteryText) + ' | raw outputs in ' + (Split-Path -Leaf $smoke.RunDir)
    Set-Content -LiteralPath (Join-Path $statusDir 'PREDEMO_STATUS.txt') -Value $line -Encoding ASCII
    Write-Log ('status: ' + $line)
    return @{ Line = $line; Ready = ($failedNames.Count -eq 0) }
}
function Show-Banner([bool]$ready, [string]$line) {
    $bg = 'Red'
    $word = 'N O T   R E A D Y'
    if ($ready) { $bg = 'Green'; $word = 'R E A D Y' }
    $blank = (' ' * 70)
    Write-Host ''
    Write-Host $blank -BackgroundColor $bg
    Write-Host $blank -BackgroundColor $bg
    Write-Host (('    ' + $word).PadRight(70)) -BackgroundColor $bg -ForegroundColor White
    Write-Host $blank -BackgroundColor $bg
    Write-Host $blank -BackgroundColor $bg
    Write-Host ''
    Write-Host ('  ' + $line)
    Write-Host ''
}

# ------------------------------------------------------------------ main
try {
    if ($Mode -eq 'KeepAwake') { Invoke-KeepAwake; exit 0 }

    if ($Mode -eq 'Auto') {
        # A newer F5 supersedes an older Auto helper (its warm-up was aimed at a server that has just been restarted). Only helper
        # processes are stopped here, found by their own script name; the server is never touched.
        foreach ($older in @(Get-ProcessesByCommand 'f5_demo_helper\.ps1.*-Mode Auto')) {
            Write-Log ('superseding the older Auto helper pid ' + $older.ProcessId)
            & taskkill.exe /PID $older.ProcessId /T /F 2>&1 | Out-Null
        }
        Write-Log ('helper started; ' + (Get-BatteryText))
        if (@(Get-ProcessesByCommand 'f5_demo_helper\.ps1.*-Mode KeepAwake').Count -eq 0) {
            $line = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + (Join-Path $scriptDir 'f5_demo_helper.ps1') + '" -Mode KeepAwake -Port ' + $Port + ' -StatusDirName ' + $StatusDirName
            $kp = Start-Detached $line $false
            if ($kp -eq 0) { $kp = (Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-File', ('"' + (Join-Path $scriptDir 'f5_demo_helper.ps1') + '"'), '-Mode', 'KeepAwake', '-Port', $Port, '-StatusDirName', $StatusDirName) -WindowStyle Hidden -PassThru).Id }
            Write-Log ('keep-awake process started: pid ' + $kp)
        }
        else { Write-Log 'keep-awake process already running' }
        if (-not (Wait-Health 120)) {
            Write-Log 'the server did not answer /health within 120 s'
            Set-Content -LiteralPath (Join-Path $statusDir 'PREDEMO_STATUS.txt') -Value ('NOT READY - the server did not answer /health within 120 s at ' + (Get-IstNow).ToString('HH:mm') + ' IST | ' + (Get-BatteryText)) -Encoding ASCII
            exit 0
        }
        $stampFile = Join-Path $statusDir 'last_full_smoke.txt'
        $due = $true
        if (Test-Path -LiteralPath $stampFile) {
            try {
                $last = [DateTime]::Parse((Get-Content -LiteralPath $stampFile -Raw).Trim(), [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::RoundtripKind)
                if (([DateTime]::UtcNow - $last).TotalMinutes -lt $FullSmokeMinutes) { $due = $false }
            } catch { }
        }
        if ($due) {
            Set-Content -LiteralPath $stampFile -Value ([DateTime]::UtcNow.ToString('o')) -Encoding ASCII
            Write-Log 'full smoke is due: opening the visible console'
            [void](Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + (Join-Path $scriptDir 'f5_demo_helper.ps1') + '"'), '-Mode', 'Full', '-Port', $Port, '-StatusDirName', $StatusDirName) -WindowStyle Normal)
            exit 0
        }
        Write-Log ('full smoke ran less than ' + $FullSmokeMinutes + ' min ago; warm-up only')
        $warm = Invoke-WarmUp $false
        Set-Content -LiteralPath (Join-Path $statusDir ('warmup_' + (Get-IstNow).ToString('HHmmss') + '.txt')) -Value $warm.Rows -Encoding ASCII
        Write-Log ('warm-up done, ' + $warm.Failed + ' failed')
        exit 0
    }

    if ($Mode -eq 'Quick') {
        if (Wait-Health 120) {
            $warm = Invoke-WarmUp $true
            Set-Content -LiteralPath (Join-Path $statusDir ('warmup_' + (Get-IstNow).ToString('HHmmss') + '.txt')) -Value $warm.Rows -Encoding ASCII
        }
        exit 0
    }

    # Mode Full: the visible console.
    $Host.UI.RawUI.WindowTitle = 'ArthaDesk pre-demo check'
    Write-Host ''
    Write-Host '  ArthaDesk pre-demo check' -ForegroundColor Cyan
    Write-Host ('  ' + (Get-IstNow).ToString('ddd dd MMM yyyy HH:mm') + ' IST   ' + (Get-BatteryText))
    Write-Host '  The app is already open for use. This window only reads the server; it never restarts it.'
    Write-Host ''
    if (-not (Wait-Health 120)) {
        Write-Host '  The server did not answer /health within 120 s.' -ForegroundColor Red
        $line = 'NOT READY - the server did not answer /health within 120 s at ' + (Get-IstNow).ToString('HH:mm') + ' IST | ' + (Get-BatteryText)
        Set-Content -LiteralPath (Join-Path $statusDir 'PREDEMO_STATUS.txt') -Value $line -Encoding ASCII
        Show-Banner $false $line
    }
    else {
        Write-Host '  Warming the caches (the first 2-year chart of a symbol is the slow one):' -ForegroundColor Cyan
        $warm = Invoke-WarmUp $true
        Set-Content -LiteralPath (Join-Path $statusDir ('warmup_' + (Get-IstNow).ToString('HHmmss') + '.txt')) -Value $warm.Rows -Encoding ASCII
        Write-Host ''
        Write-Host '  Running the probes:' -ForegroundColor Cyan
        $smoke = Invoke-FullSmoke $true
        $status = Write-Status $smoke
        Show-Banner $status.Ready $status.Line
    }
    Write-Host '  Press Enter to close this window.'
    [void](Read-Host)
}
catch {
    Write-Log ('helper error: ' + $_.Exception.Message)
}
exit 0
