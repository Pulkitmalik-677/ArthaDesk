"""The F5 flow: both VS Code setups, the pre-launch task and the helper scripts.

These tests read files and parse PowerShell; they start nothing. The behaviour (free port, stale server, unrelated listener,
survival of a parent kill, keep-awake on battery) was exercised by hand.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1]
REPO = APP.parent
MAIN = "ArthaDesk: Investor platform (news + charts)"
FALLBACK = "ArthaDesk: Investor platform - plain (fallback, no helpers)"
TASK = "ArthaDesk: F5 pre-launch (free port, keep awake, warm up)"
SETUPS = {
    "root": (REPO / ".vscode", "${workspaceFolder}/technical-pattern-intelligence"),
    "app": (APP / ".vscode", "${workspaceFolder}"),
}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def config(setup, name):
    folder, _ = SETUPS[setup]
    found = [c for c in load(folder / "launch.json")["configurations"] if c["name"] == name]
    assert len(found) == 1, f"{setup}: expected exactly one configuration named {name!r}"
    return found[0]


@pytest.mark.parametrize("setup", SETUPS)
def test_all_four_json_files_parse_and_the_main_name_is_unchanged(setup):
    folder, _ = SETUPS[setup]
    for name in ("launch.json", "tasks.json"):
        assert load(folder / name)["version"]
    assert config(setup, MAIN)["request"] == "launch"


@pytest.mark.parametrize("setup", SETUPS)
def test_the_main_configuration_runs_the_prelaunch_task_and_the_task_exists_in_the_matching_tasks_file(setup):
    folder, root = SETUPS[setup]
    main = config(setup, MAIN)
    assert main["preLaunchTask"] == TASK
    tasks = [t for t in load(folder / "tasks.json")["tasks"] if t["label"] == TASK]
    assert len(tasks) == 1
    task = tasks[0]
    assert task["command"] == "powershell.exe" and task["problemMatcher"] == []
    assert task["args"][-1] == root + "/scripts/f5_prelaunch.ps1"
    presentation = task["presentation"]
    assert presentation["reveal"] == "silent" and presentation["close"] is True and presentation["focus"] is False


@pytest.mark.parametrize("setup", SETUPS)
def test_the_fallback_is_the_old_configuration_unchanged_and_has_no_helpers(setup):
    main, fallback = dict(config(setup, MAIN)), dict(config(setup, FALLBACK))
    assert "preLaunchTask" not in fallback
    main.pop("preLaunchTask")
    for key in ("name", "presentation"):
        main.pop(key), fallback.pop(key)
    assert main == fallback, "the fallback must keep the old content (python, module, args, cwd, env, console, serverReadyAction)"
    assert fallback["args"] == ["serve", "--host", "127.0.0.1", "--port", "8037"] and fallback["module"] == "pattern_intelligence.cli"


@pytest.mark.parametrize("setup", SETUPS)
def test_the_server_ready_pattern_matches_the_real_uvicorn_line_with_or_without_colour(setup):
    pattern = re.compile(config(setup, MAIN)["serverReadyAction"]["pattern"])
    for line in ("INFO:     Uvicorn running on http://127.0.0.1:8037 (Press CTRL+C to quit)",
                 "INFO:     Uvicorn running on \x1b[1mhttp://127.0.0.1:8037\x1b[0m (Press CTRL+C to quit)"):
        match = pattern.search(line)
        assert match and match.group(1) == "http://127.0.0.1:8037", line
    assert config(setup, MAIN)["serverReadyAction"]["uriFormat"] == "%s/#workspace"


def test_the_scripts_exist_are_ascii_and_parse_as_powershell():
    for name in ("f5_prelaunch.ps1", "f5_demo_helper.ps1"):
        path = APP / "scripts" / name
        data = path.read_bytes()
        assert data and all(b < 128 for b in data), f"{name} must be ASCII only"
    powershell = shutil.which("powershell.exe") or shutil.which("powershell")
    if not powershell:
        pytest.skip("Windows PowerShell is not available")
    for name in ("f5_prelaunch.ps1", "f5_demo_helper.ps1"):
        command = ("$e=$null;$t=$null;[void][System.Management.Automation.Language.Parser]::ParseFile('%s',[ref]$t,[ref]$e);"
                   "if($e.Count){$e|ForEach-Object{$_.Message};exit 1}" % (APP / "scripts" / name))
        result = subprocess.run([powershell, "-NoProfile", "-Command", command], capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, f"{name}: {result.stdout}{result.stderr}"


def test_the_prelaunch_script_has_exactly_the_two_failure_paths_and_never_kills_a_non_artha_process():
    text = (APP / "scripts" / "f5_prelaunch.ps1").read_text(encoding="ascii")
    assert text.count("$exitCode = 1") == 2, "only: missing venv, and a port held by something that is not an ArthaDesk server"
    assert "Test-ArthaDeskServer" in text and "pattern_intelligence" in text and r"\bserve\b" in text
    assert text.index("Test-ArthaDeskServer $info") < text.index("taskkill.exe"), "only a matching ArthaDesk server is stopped"
    assert "-ClassName Win32_Process -MethodName Create" in text, "the helper is started through WMI so a parent kill cannot reach it"
    assert "exit $exitCode" in text and "catch {" in text and "Never throw" in text


def test_the_helper_keeps_the_pc_and_screen_awake_warms_up_and_never_touches_the_server():
    text = (APP / "scripts" / "f5_demo_helper.ps1").read_text(encoding="ascii")
    assert "SetThreadExecutionState" in text and "'80000003'" in text, "ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED"
    assert "12 * 3600" in text and "-ge 180" in text and "$misses -ge 3" in text
    assert "Wait-Health 120" in text and "/health" in text
    for needle in ("%5ENSEI", "%5ENSEBANK", "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "period=5d&interval=15m", "period=2y&interval=1d",
                   "/api/news/stock/", "EICHERMOT.NS"):
        assert needle in text, needle
    for probe in ("news-status", "test-live-patterns", "test-stock-desk", "test-news", "test-chat", "test-market-session"):
        assert probe in text, probe
    assert "Test-MarketOpenIst" in text and "skipped (market closed)" in text and "AddHours(5.5)" in text
    assert "$FullSmokeMinutes = 60" in text and "last_full_smoke.txt" in text
    assert "ArthaDesk pre-demo check" in text and "PREDEMO_STATUS.txt" in text and "READY - " in text and "NOT READY - failed:" in text
    assert "Read-Host" in text and "BackgroundColor $bg" in text
    # It reads the server over HTTP and runs the probes; the only process it ever kills is a probe that timed out.
    # Two kills only: a probe that timed out, and an older Auto helper (found by its own script name). Never the server.
    assert text.count("taskkill.exe") == 2 and "$p.Id /T /F" in text and "$older.ProcessId /T /F" in text
    assert "superseding the older Auto helper" in text
    assert "Stop-Process" not in text and "pattern_intelligence" not in text and "cli serve" not in text


def test_the_run_guide_and_runbook_tell_the_user_to_press_f5():
    runbook = (APP / "docs" / "LIVE_DEMO.md").read_text(encoding="utf-8")
    assert "press F5" in runbook and "PREDEMO_STATUS.txt" in runbook and "charge to 100%" in runbook.lower()
    assert "ArthaDesk: Investor platform - plain (fallback, no helpers)" in runbook
