"""Access to the repository checkout from inside the backend container.

The backend container only mounts ``./backend`` at /app, so repo-wide scans (tracked
files, compose file, .env.example, frontend sources) need the repo mounted too:

    docker compose run --rm -v "$PWD:/repo:ro" -e REPO_ROOT=/repo \
        -e TRACKED_FILES=/repo/.tracked-files backend pytest tests/security

``scripts/security-checks.sh`` does exactly that. Without the mount the repo-scan tests
SKIP, unless REQUIRE_REPO_SCAN=1 is set (the script sets it), in which case they FAIL.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]


def repo_root() -> Path | None:
    env = os.environ.get("REPO_ROOT")
    cands = [Path(env)] if env else [BACKEND.parent]
    for c in cands:
        if (c / "docker-compose.yml").is_file() and (c / "frontend").is_dir():
            return c
    return None


def require_repo() -> Path:
    root = repo_root()
    if root is None:
        msg = "repository not mounted (set REPO_ROOT / mount the repo; see tests/security/repo.py)"
        if os.environ.get("REQUIRE_REPO_SCAN") == "1":
            pytest.fail(msg)
        pytest.skip(msg)
    return root


def tracked_files(root: Path) -> list[Path]:
    """Paths of git-tracked files (from `git ls-files`, or a TRACKED_FILES list when the
    container has no git)."""
    lst = os.environ.get("TRACKED_FILES")
    if lst and Path(lst).is_file():
        names = Path(lst).read_text().splitlines()
    elif shutil.which("git"):
        names = subprocess.run(
            ["git", "-C", str(root), "ls-files"], capture_output=True, text=True, check=True
        ).stdout.splitlines()
    else:
        msg = "no `git` and no TRACKED_FILES list"
        if os.environ.get("REQUIRE_REPO_SCAN") == "1":
            pytest.fail(msg)
        pytest.skip(msg)
    return [root / n for n in names if n and (root / n).is_file()]
