"""Shared pytest fixtures for building deterministic Git repositories."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess

import pytest


class GitRepoBuilder:
    """Helper to create and evolve a real Git repository in a temp directory."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._run(["init", "-b", "main"])
        self._run(["config", "user.name", "Tester"])
        self._run(["config", "user.email", "tester@example.com"])

    def _run(
        self, args: list[str], env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        merged_env = os.environ.copy()
        if env:
            merged_env.update(env)
        res = subprocess.run(
            ["git", "-C", str(self.root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=merged_env,
            check=False,
        )
        if res.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)} failed: {res.stderr}")
        return res

    def write(self, rel_path: str, content: str | bytes) -> Path:
        target = self.root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
        return target

    def commit(
        self,
        message: str,
        *,
        author_name: str = "Alice",
        author_email: str = "alice@example.com",
        date: str = "2026-10-01T10:00:00+08:00",
    ) -> str:
        self._run(["add", "-A"])
        env = {
            "GIT_AUTHOR_NAME": author_name,
            "GIT_AUTHOR_EMAIL": author_email,
            "GIT_COMMITTER_NAME": author_name,
            "GIT_COMMITTER_EMAIL": author_email,
            "GIT_AUTHOR_DATE": date,
            "GIT_COMMITTER_DATE": date,
        }
        self._run(["commit", "-m", message, "--allow-empty"], env=env)
        return self._run(["rev-parse", "HEAD"]).stdout.strip()

    def rename(self, old_path: str, new_path: str) -> None:
        target = self.root / new_path
        target.parent.mkdir(parents=True, exist_ok=True)
        self._run(["mv", old_path, new_path])

    def remove(self, rel_path: str) -> None:
        self._run(["rm", rel_path])


@pytest.fixture
def git_repo(tmp_path: Path) -> GitRepoBuilder:
    """Create an initialized empty Git repository."""
    repo_dir = tmp_path / "sample-repo"
    repo_dir.mkdir()
    return GitRepoBuilder(repo_dir)
