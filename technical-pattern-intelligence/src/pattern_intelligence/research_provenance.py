"""Provenance helpers shared by the offline research and qualification tools.

Every new research artifact is written into a fresh timestamped directory and
records the code version, protocol version and input digests that produced it.
Nothing here reads market data or labels; it only identifies them.
"""
from __future__ import annotations

import hashlib
import platform
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .settings import PROJECT_ROOT


def utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def code_version(root=PROJECT_ROOT) -> dict:
    """Best-effort git identity. Never raises: an export without .git reports unknown."""
    def git(*args):
        try:
            done = subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None
        return done.stdout.strip() if done.returncode == 0 else None
    commit = git("rev-parse", "HEAD")
    status = git("status", "--porcelain", "--", ".")
    return {"git_commit": commit or "unknown",
            "working_tree_dirty": None if status is None else bool(status),
            "python": platform.python_version()}


def new_run_directory(parent) -> Path:
    """Create a new timestamped directory. Refuses to reuse one."""
    path = Path(parent) / utc_stamp()
    path.mkdir(parents=True, exist_ok=False)
    return path


def provenance_block(protocol_version: str, inputs: dict | None = None, **extra) -> dict:
    return {"protocol_version": protocol_version,
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "code": code_version(),
            "inputs": inputs or {},
            **extra}
