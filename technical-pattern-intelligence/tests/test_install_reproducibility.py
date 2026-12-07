"""A fresh clone must install the versions the release was tested with.

`constraints.txt` pins every package exactly; `run.ps1 -Action setup` passes it to pip. These tests keep the pins, the
requirement ranges and the launcher consistent. They do not install anything.
"""
import re
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[1]


def lines(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def pins():
    found = {}
    for line in lines("constraints.txt"):
        match = re.fullmatch(r"([A-Za-z0-9_.\-]+)==([0-9][A-Za-z0-9.+!_\-]*)", line)
        assert match, f"constraints.txt must hold exact pins only: {line!r}"
        found[canonicalize_name(match.group(1))] = Version(match.group(2))
    return found


def test_every_direct_requirement_is_pinned_inside_its_own_range():
    pinned = pins()
    for line in lines("requirements.txt"):
        requirement = Requirement(line)
        name = canonicalize_name(requirement.name)
        assert name in pinned, f"{requirement.name} has no exact pin in constraints.txt"
        assert requirement.specifier.contains(pinned[name], prereleases=False), \
            f"pin {pinned[name]} for {requirement.name} is outside the range {requirement.specifier}"


def test_constraints_hold_no_editable_or_url_entries_and_no_duplicates():
    raw = [line.strip() for line in (ROOT / "constraints.txt").read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]
    assert not [line for line in raw if line.startswith("-") or "://" in line or "@" in line]
    names = [canonicalize_name(re.split(r"==", line)[0]) for line in raw]
    assert len(names) == len(set(names)), "a package is pinned twice"


def test_setup_installs_under_the_constraints_and_judges_pip_by_its_exit_code():
    launcher = (ROOT / "run.ps1").read_text(encoding="utf-8")
    setup = launcher[launcher.index("'-r',(Join-Path $ProjectRoot 'requirements.txt')") - 200: launcher.index("Setup complete.")]
    assert "constraints.txt" in setup and "'-c',$ConstraintsFile" in setup
    assert "$ErrorActionPreference = 'Continue'" in setup and "$LASTEXITCODE -ne 0" in setup, \
        "pip prints notices on stderr; only its exit code decides failure"


def test_run_guide_explains_the_first_run_delay_and_the_pip_notice():
    guide = re.sub(r"\s+", " ", (ROOT / "docs/LIVE_DEMO.md").read_text(encoding="utf-8"))
    assert "constraints.txt" in guide
    assert "first test run" in guide.lower() and "pip install" in guide.lower() and "notice" in guide.lower()
