"""Read-only git helpers for the target repository. Spec2Code never writes to, commits to or pushes the target repo."""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # Spec2Code's own checkout (for the commit a run used)


class GitError(RuntimeError):
    pass


def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout.strip()


def current_branch(repo: Path) -> str:
    return git(repo, "rev-parse", "--abbrev-ref", "HEAD")


def verify_ref(repo: Path, ref: str) -> None:
    try:
        git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    except GitError:
        raise GitError(f"Base '{ref}' is not a commit or branch in {repo}. Fetch it first (e.g. git fetch origin {ref}).") from None


def changed_files(repo: Path, base: str) -> list[str]:
    """Files changed on the current branch compared with `base`, plus uncommitted and new files.
    Paths are relative to `repo`, which may be a sub-folder of a larger git repository (monorepo)."""
    verify_ref(repo, base)
    names = set(filter(None, git(repo, "diff", "--name-only", "--relative", f"{base}...HEAD").splitlines()))
    names |= set(filter(None, git(repo, "diff", "--name-only", "--relative").splitlines()))
    names |= set(filter(None, git(repo, "ls-files", "--others", "--exclude-standard").splitlines()))
    return sorted(names)
