[CmdletBinding()]
param(
    [ValidateSet('serve','preview-saved','setup','test','test-market-session','test-stock-desk','test-news','news-refresh','news-status','test-chat','test-socket','test-bitcoin','prepare-benchmark','evaluate-benchmark','qualify-outcomes','audit-outcomes','test-live-patterns','scan','check','research-transitions','audit','compare-indicators','improve-model','monitor','test-universe','test-india-feed','test-us-feed','backtest-saved','backtest-interpretation','verify-backtest','replay-strategy','audit-indicators','audit-candles','review-benchmark','outcome-protocol','news-benchmark','qualify-upstox','qualify-angelone','crosscheck-nse')][string]$Action = 'serve',
    [ValidateRange(1,65535)][int]$Port = 8000,
    [string]$Symbol = 'RELIANCE.NS',
    [string]$Period = '2y',
    [string]$Interval = '1d',
    [switch]$SaveImages,
    [string]$Report,
    [string]$Reference,
    [string]$InputRun,
    [ValidateRange(30,86400)][int]$PollSeconds = 60,
    [ValidateRange(0,1000000)][int]$Cycles = 0,
    [string]$Symbols,
    [string[]]$ToolArgs
)
$ErrorActionPreference = 'Stop'
$ProjectRoot = $PSScriptRoot
$ProjectPython = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$PreviousPythonPath = $env:PYTHONPATH
if ($Action -in @('research-transitions','audit','compare-indicators','improve-model')) {
    if (-not $Report) { throw 'Provide -Report with a full saved scan JSON path.' }
    $Report = (Resolve-Path -LiteralPath $Report).Path
}
if ($Reference) { $Reference = (Resolve-Path -LiteralPath $Reference).Path }
if ($InputRun) { $InputRun = (Resolve-Path -LiteralPath $InputRun).Path }
if ($Action -eq 'verify-backtest' -and -not $InputRun) { throw 'Provide -InputRun with the absolute interpretation-backtest folder.' }
if ($Action -eq 'audit-outcomes' -and -not $InputRun) { throw 'Provide -InputRun with the absolute outcome-qualification folder.' }
Push-Location -LiteralPath $ProjectRoot
try {
    $env:PYTHONPATH = Join-Path $ProjectRoot 'src'
    if ($Action -eq 'setup') {
        if (-not (Test-Path -LiteralPath $ProjectPython)) {
            $PythonCommand = Get-Command python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
            $PythonLauncher = Get-Command py -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
            $PythonVersionCheck = 'import sys; raise SystemExit(sys.version_info < (3, 10))'
            $BasePython = $null
            $BaseArguments = @()
            if ($PythonCommand -and $PythonCommand.Source -notmatch '[\\/]WindowsApps[\\/]') {
                & $PythonCommand.Source -c $PythonVersionCheck
                if ($LASTEXITCODE -eq 0) { $BasePython = $PythonCommand.Source }
            }
            if (-not $BasePython -and $PythonLauncher) {
                & $PythonLauncher.Source -3 -c $PythonVersionCheck
                if ($LASTEXITCODE -eq 0) {
                    $BasePython = $PythonLauncher.Source
                    $BaseArguments = @('-3')
                }
            }
            if (-not $BasePython) { throw 'Install Python 3.10 or later, reopen VS Code, then rerun setup.' }
            & $BasePython @BaseArguments -m venv (Join-Path $ProjectRoot '.venv')
            if ($LASTEXITCODE -ne 0) { throw 'Virtual environment creation failed.' }
        }
        # The pinned constraints reproduce the tested package versions. Without the file the ranges in requirements.txt apply.
        $PipArguments = @('-m','pip','install','--disable-pip-version-check','-r',(Join-Path $ProjectRoot 'requirements.txt'))
        $ConstraintsFile = Join-Path $ProjectRoot 'constraints.txt'
        if (Test-Path -LiteralPath $ConstraintsFile) { $PipArguments += @('-c',$ConstraintsFile) }
        else { Write-Warning 'constraints.txt is missing; installing the version ranges in requirements.txt instead.' }
        # pip reports notices and warnings on stderr. PowerShell can show that as an error even when the install succeeded, so judge by the exit code.
        $PreviousErrorPreference = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        & $ProjectPython @PipArguments
        $PipExit = $LASTEXITCODE; $ErrorActionPreference = $PreviousErrorPreference; $global:LASTEXITCODE = $PipExit
        if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. Check pip output above.' }
        Write-Host 'Setup complete. Run this script with -Action serve.'
        return
    }
    if (-not (Test-Path -LiteralPath $ProjectPython)) { throw 'Project Python is missing. Run run.ps1 -Action setup first.' }
    switch ($Action) {
        'test-market-session' {
            $SessionPort = if ($PSBoundParameters.ContainsKey('Port')) { $Port } else { 8037 }
            $SessionCycles = if ($Cycles -gt 0) { $Cycles } else { 2 }
            $SessionPeriod = if ($PSBoundParameters.ContainsKey('Period')) { $Period } else { '5d' }
            $SessionInterval = if ($PSBoundParameters.ContainsKey('Interval')) { $Interval } else { '15m' }
            $SessionSeconds = if ($PSBoundParameters.ContainsKey('PollSeconds')) { $PollSeconds } else { 30 }
            $SessionArgs = @((Join-Path $ProjectRoot 'scripts\check_market_session.py'),'--port',$SessionPort,'--cycles',$SessionCycles,'--period',$SessionPeriod,'--interval',$SessionInterval,'--seconds',$SessionSeconds)
            if ($Symbols) { $SessionArgs += @('--symbols',$Symbols) }
            & $ProjectPython @SessionArgs
        }
        'news-status' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\manage_news.py') status }
        'news-refresh' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\manage_news.py') refresh }
        'test-stock-desk' {
            $DeskPort = if ($PSBoundParameters.ContainsKey('Port')) { $Port } else { 8037 }
            & $ProjectPython (Join-Path $ProjectRoot 'scripts\check_stock_desk.py') --port $DeskPort
        }
        'test-news' {
            $NewsPort = if ($PSBoundParameters.ContainsKey('Port')) { $Port } else { 8035 }
            & $ProjectPython (Join-Path $ProjectRoot 'scripts\check_news_module.py') --port $NewsPort
        }
        'audit-outcomes' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\audit_outcome_qualification.py') --input-run $InputRun }
        'qualify-outcomes' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\qualify_outcomes.py') }
        'prepare-benchmark' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\prepare_research_pack.py') }
        'evaluate-benchmark' {
            if (-not $Report) { throw 'Provide -Report with an absolute reviews.json path.' }
            & $ProjectPython (Join-Path $ProjectRoot 'scripts\evaluate_review_set.py') --reviews $Report
        }
        'review-benchmark' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\recognition_benchmark.py') @ToolArgs }
        'outcome-protocol' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\evaluate_forward_outcomes.py') @ToolArgs }
        'news-benchmark' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\news_benchmark.py') @ToolArgs }
        'qualify-angelone' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\qualify_angelone.py') @ToolArgs }
        'crosscheck-nse' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\check_nse_crosscheck.py') @ToolArgs }
        'qualify-upstox' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\qualify_upstox.py') @ToolArgs }
        'test-bitcoin' {
            $BitcoinPort = if ($PSBoundParameters.ContainsKey('Port')) { $Port } else { 8035 }
            $BitcoinCycles = if ($Cycles -gt 0) { $Cycles } else { 6 }
            & $ProjectPython (Join-Path $ProjectRoot 'scripts\test_socket_feed.py') --url "ws://127.0.0.1:$BitcoinPort" --symbols BTC-USD --period 1d --interval 3m --seconds 30 --cycles $BitcoinCycles --timeout ($BitcoinCycles * 60 + 120) --require-change --require-new-bar
        }
        'test-live-patterns' {
            $PatternPort = if ($PSBoundParameters.ContainsKey('Port')) { $Port } else { 8035 }
            $PatternPeriod = if ($PSBoundParameters.ContainsKey('Period')) { $Period } else { '5d' }
            $PatternInterval = if ($PSBoundParameters.ContainsKey('Interval')) { $Interval } else { '3m' }
            $PatternArgs = @((Join-Path $ProjectRoot 'scripts\check_live_patterns.py'),'--port',$PatternPort,'--period',$PatternPeriod,'--interval',$PatternInterval)
            if ($Symbols) { $PatternArgs += @('--symbols',$Symbols) }
            & $ProjectPython @PatternArgs
        }
        'test-chat' {
            $ChatPort = if ($PSBoundParameters.ContainsKey('Port')) { $Port } else { 8035 }
            & $ProjectPython (Join-Path $ProjectRoot 'scripts\check_chart_chat.py') --port $ChatPort
        }
        'test-socket' {
            $SocketPeriod = if ($PSBoundParameters.ContainsKey('Period')) { $Period } else { '5d' }
            $SocketInterval = if ($PSBoundParameters.ContainsKey('Interval')) { $Interval } else { '15m' }
            $SocketSeconds = if ($PSBoundParameters.ContainsKey('PollSeconds')) { $PollSeconds } else { 30 }
            $SocketCycles = if ($Cycles -gt 0) { $Cycles } else { 2 }
            $SocketArgs = @((Join-Path $ProjectRoot 'scripts\test_socket_feed.py'),'--url',"ws://127.0.0.1:$Port",'--period',$SocketPeriod,'--interval',$SocketInterval,'--seconds',$SocketSeconds,'--cycles',$SocketCycles)
            if ($Symbols) { $SocketArgs += @('--symbols',$Symbols) }
            & $ProjectPython @SocketArgs
        }
        'verify-backtest' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\verify_interpretation_report.py') --input-run $InputRun }
        'backtest-interpretation' {
            $BacktestArgs = @((Join-Path $ProjectRoot 'scripts\backtest_interpretation.py'))
            if ($InputRun) { $BacktestArgs += @('--input-run', $InputRun) }
            & $ProjectPython @BacktestArgs
        }
        'audit-candles' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\audit_candle_context.py') }
        'audit-indicators' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\audit_indicators_saved.py') }
        'backtest-saved' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\backtest_saved_data.py') }
        'replay-strategy' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\replay_strategy_saved.py') }
        'test-us-feed' {
            $FeedArgs = @((Join-Path $ProjectRoot 'scripts\test_us_feed.py'),'--period',$Period,'--interval',$Interval)
            if ($Symbols) { $FeedArgs += @('--symbols',$Symbols) }
            & $ProjectPython @FeedArgs
        }
        'test-india-feed' {
            $FeedPeriod = if ($PSBoundParameters.ContainsKey('Period')) { $Period } else { '5d' }
            $FeedInterval = if ($PSBoundParameters.ContainsKey('Interval')) { $Interval } else { '15m' }
            $FeedArgs = @((Join-Path $ProjectRoot 'scripts\test_india_feed.py'),'--period',$FeedPeriod,'--interval',$FeedInterval)
            if ($Symbols) { $FeedArgs += @('--symbols',$Symbols) }
            & $ProjectPython @FeedArgs
        }
        'test-universe' {
            $UniverseArgs = @((Join-Path $ProjectRoot 'scripts\test_universe.py'),'--period',$Period)
            if ($Symbols) { $UniverseArgs += @('--symbols',$Symbols) }
            & $ProjectPython @UniverseArgs
        }
        'monitor' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\monitor_market.py') --symbol $Symbol --period $Period --interval $Interval --seconds $PollSeconds --cycles $Cycles }
        'improve-model' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\improve_model.py') --report $Report }
        'compare-indicators' {
            $ReferenceArgs = @((Join-Path $ProjectRoot 'scripts\compare_indicators.py'),'--report',$Report)
            if ($Reference) { $ReferenceArgs += @('--reference',$Reference) }
            & $ProjectPython @ReferenceArgs
        }
        'audit' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\audit_engine.py') --report $Report }
        'research-transitions' { & $ProjectPython (Join-Path $ProjectRoot 'scripts\research_transitions.py') --report $Report }
        'check' { & $ProjectPython -c "import sys, fastapi, uvicorn, websockets, talib, PIL, pytest, defusedxml; import pattern_intelligence.cli, pattern_intelligence.news.service; print('Ready:', sys.executable)" }
        'test' {
            & $ProjectPython -m pytest -q -p no:cacheprovider
            if ($LASTEXITCODE -eq 0) {
                if (Get-Command node -ErrorAction SilentlyContinue) {
                    & node (Join-Path $ProjectRoot 'tests\chart_clock.test.cjs')
                    if ($LASTEXITCODE -ne 0) { throw 'Chart-clock checks failed.' }
                    & node (Join-Path $ProjectRoot 'tests\chart_trend.test.cjs')
                    if ($LASTEXITCODE -ne 0) { throw 'Supertrend display checks failed.' }
                    & node (Join-Path $ProjectRoot 'tests\workspace_assistant.test.cjs')
                    if ($LASTEXITCODE -ne 0) { throw 'Evidence assistant checks failed.' }
                    & node (Join-Path $ProjectRoot 'tests\chart_socket.test.cjs')
                    if ($LASTEXITCODE -ne 0) { throw 'Chart socket checks failed.' }
                    & node (Join-Path $ProjectRoot 'tests\live_monitor.test.cjs')
                    if ($LASTEXITCODE -ne 0) { throw 'Live monitor checks failed.' }
                    & node (Join-Path $ProjectRoot 'tests\chart_conversation.test.cjs')
                    if ($LASTEXITCODE -ne 0) { throw 'Chart conversation checks failed.' }
                    & node (Join-Path $ProjectRoot 'tests\pattern_lab.test.cjs')
                    if ($LASTEXITCODE -ne 0) { throw 'Pattern inspection checks failed.' }
                    & node (Join-Path $ProjectRoot 'tests\news_view.test.cjs')
                    if ($LASTEXITCODE -ne 0) { throw 'News presentation checks failed.' }
                    & node (Join-Path $ProjectRoot 'tests\investor_learning.test.cjs')
                    if ($LASTEXITCODE -ne 0) { throw 'Investor learning checks failed.' }
                    & node (Join-Path $ProjectRoot 'tests\chart_library.test.cjs')
                    if ($LASTEXITCODE -ne 0) { throw 'Chart library availability checks failed.' }
                    & node (Join-Path $ProjectRoot 'tests\price_labels.test.cjs')
                    if ($LASTEXITCODE -ne 0) { throw 'Price label checks failed.' }
                    & node (Join-Path $ProjectRoot 'tests\watchlist.test.cjs')
                    if ($LASTEXITCODE -ne 0) { throw 'Watchlist checks failed.' }
                } else { Write-Host 'JavaScript checks skipped: Node.js is not installed (not required to run the dashboard).' }
            }
        }
        'scan' {
            $ScanArgs = @('-m','pattern_intelligence.cli','scan','--symbol',$Symbol,'--period',$Period,'--interval',$Interval)
            if ($SaveImages) { $ScanArgs += '--save-images' }
            & $ProjectPython @ScanArgs
        }
        'preview-saved' {
            $PreviewArgs = @((Join-Path $ProjectRoot 'scripts\preview_saved_workspace.py'),'--port',$Port)
            if ($InputRun) { $PreviewArgs += @('--input-run',$InputRun) }
            Write-Host "OFFLINE archived-data preview: http://127.0.0.1:$Port. Not a live feed. Ctrl+C stops it."
            & $ProjectPython @PreviewArgs
        }
        'serve' {
            Write-Host "Open http://127.0.0.1:$Port after startup. Keep this terminal open; Ctrl+C stops it."
            & $ProjectPython -m pattern_intelligence.cli serve --host 127.0.0.1 --port $Port
        }
    }
    if ($LASTEXITCODE -ne 0) { throw "Action '$Action' exited with code $LASTEXITCODE. See output above." }
}
finally {
    $env:PYTHONPATH = $PreviousPythonPath
    Pop-Location
}
