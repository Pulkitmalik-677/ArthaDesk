# ArthaDesk F5 pre-launch task. Windows PowerShell 5.1, ASCII only, finishes in a few seconds, never throws.
#   a. A stale ArthaDesk server (python with pattern_intelligence and serve) on the port is stopped. Anything else on the port is
#      reported by name and the task exits 1. A free port is fine.
#   b. A missing .venv is reported and the task exits 1.
#   c. scripts\f5_demo_helper.ps1 is started detached (through WMI, so closing a terminal or killing a parent cannot reach it)
#      and this task exits 0 immediately. The helper never touches the server.
# These are the only two reasons to exit 1. Everything else is logged and ignored.
param([int]$Port = 8037)
$ErrorActionPreference = 'SilentlyContinue'
$exitCode = 0
try {
    $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
    $appRoot = Split-Path -Parent $scriptDir
    $python = Join-Path $appRoot '.venv\Scripts\python.exe'
    $helper = Join-Path $scriptDir 'f5_demo_helper.ps1'

    function Get-ListenerPid([int]$p) {
        $found = 0
        foreach ($line in (netstat -ano -p tcp 2>$null)) {
            if ($line -match ('^\s*TCP\s+\S+:' + $p + '\s+\S+\s+LISTENING\s+(\d+)\s*$')) { $found = [int]$Matches[1]; break }
        }
        return $found
    }
    function Get-ProcInfo([int]$procId) {
        return (Get-CimInstance Win32_Process -Filter ('ProcessId=' + $procId))
    }
    function Test-ArthaDeskServer($info) {
        return ($info -and $info.Name -match '^python' -and $info.CommandLine -match 'pattern_intelligence' -and $info.CommandLine -match '\bserve\b')
    }

    if (-not (Test-Path -LiteralPath $python)) {
        Write-Output ('ArthaDesk F5: the project Python is missing: ' + $python)
        Write-Output 'Run this once in a terminal, wait for "Setup complete", then press F5 again:'
        Write-Output ('  & "' + (Join-Path $appRoot 'run.ps1') + '" -Action setup')
        $exitCode = 1
    }
    else {
        $listener = Get-ListenerPid $Port
        if ($listener -gt 0) {
            $info = Get-ProcInfo $listener
            if (Test-ArthaDeskServer $info) {
                # Climb to the top of the matching chain (the venv launcher and the real interpreter both match), then stop the tree.
                $root = $listener
                $guard = 0
                while ($guard -lt 6) {
                    $guard++
                    $parentInfo = Get-ProcInfo ([int](Get-ProcInfo $root).ParentProcessId)
                    if (Test-ArthaDeskServer $parentInfo) { $root = [int]$parentInfo.ProcessId } else { break }
                }
                Write-Output ('ArthaDesk F5: stopping the stale ArthaDesk server on port ' + $Port + ' (pid ' + $root + ').')
                & taskkill.exe /PID $root /T /F 2>&1 | Out-Null
                for ($i = 0; $i -lt 16; $i++) {
                    if ((Get-ListenerPid $Port) -eq 0) { break }
                    Start-Sleep -Milliseconds 250
                }
            }
            if ((Get-ListenerPid $Port) -gt 0) {
                $still = Get-ListenerPid $Port
                $stillInfo = Get-ProcInfo $still
                $name = 'unknown'
                if ($stillInfo) { $name = $stillInfo.Name }
                $cmd = ''
                if ($stillInfo -and $stillInfo.CommandLine) { $cmd = $stillInfo.CommandLine; if ($cmd.Length -gt 160) { $cmd = $cmd.Substring(0, 160) } }
                Write-Output ('ArthaDesk F5: port ' + $Port + ' is in use by another program: ' + $name + ' (pid ' + $still + ').')
                if ($cmd) { Write-Output ('  ' + $cmd) }
                Write-Output '  Close that program, or stop it yourself, then press F5 again. Nothing was stopped.'
                $exitCode = 1
            }
        }
        if ($exitCode -eq 0) {
            if (Test-Path -LiteralPath $helper) {
                $line = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $helper + '" -Mode Auto -Port ' + $Port
                # Optional: ARTHADESK_F5_STATUS_DIR names another results folder (used for rehearsals and tests, never needed for the demo).
                $statusName = $env:ARTHADESK_F5_STATUS_DIR
                if ($statusName -and $statusName -match '^[A-Za-z0-9_\-]+$') { $line = $line + ' -StatusDirName ' + $statusName }
                $started = 0
                $created = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $line; CurrentDirectory = $appRoot }
                if ($created -and $created.ReturnValue -eq 0) { $started = [int]$created.ProcessId }
                if ($started -eq 0) {
                    $extra = @()
                    if ($statusName -and $statusName -match '^[A-Za-z0-9_\-]+$') { $extra = @('-StatusDirName', $statusName) }
                    $p = Start-Process -FilePath 'powershell.exe' -ArgumentList (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-File', ('"' + $helper + '"'), '-Mode', 'Auto', '-Port', $Port) + $extra) -WindowStyle Hidden -PassThru
                    if ($p) { $started = $p.Id }
                }
                if ($started -gt 0) { Write-Output ('ArthaDesk F5: helper started (pid ' + $started + '): keep awake, warm-up, pre-demo check.') }
                else { Write-Output 'ArthaDesk F5: the helper could not be started; the server will still start.' }
            }
            else { Write-Output 'ArthaDesk F5: scripts\f5_demo_helper.ps1 is missing; the server will still start.' }
        }
    }
}
catch {
    # Never throw. A bug here must not stop the server from starting.
    Write-Output ('ArthaDesk F5: pre-launch hit an error and carried on: ' + $_.Exception.Message)
}
exit $exitCode
