"""Tests for git_parser module."""

from __future__ import annotations

from pathlib import Path

import pytest

from repo_xray.git_parser import (
    GitRepositoryError,
    list_tracked_files,
    parse_git_log,
    read_blobs_at_revision,
    resolve_repo_root,
)


def test_non_git_directory_raises(tmp_path: Path) -> None:
    with pytest.raises(GitRepositoryError):
        resolve_repo_root(tmp_path)


def test_empty_repo_returns_no_commits(git_repo) -> None:
    root = resolve_repo_root(git_repo.root)
    assert root == git_repo.root.resolve()
    assert parse_git_log(root) == []
    assert list_tracked_files(root) == set()


def test_rename_tracking_preserves_history(git_repo) -> None:
    git_repo.write("src/legacy.py", "def a():\n    return 1\n")
    git_repo.commit("feat: add legacy module", date="2026-10-01T10:00:00+08:00")

    git_repo.write("src/legacy.py", "def a():\n    return 2\n")
    git_repo.commit("fix: update legacy return", date="2026-10-02T10:00:00+08:00")

    git_repo.rename("src/legacy.py", "src/modern.py")
    git_repo.commit("refactor: rename legacy to modern", date="2026-10-03T10:00:00+08:00")

    commits = parse_git_log(git_repo.root, track_renames=True)
    assert len(commits) == 3
    for commit in commits:
        assert [f.path for f in commit.files] == ["src/modern.py"]


def test_excludes_binary_and_max_commits(git_repo) -> None:
    git_repo.write("app.py", "print('hi')\n")
    git_repo.write("poetry.lock", "lockdata\n")
    git_repo.write("assets/logo.bin", b"\x00\x01\x02\x03")
    git_repo.commit("chore: initial files", date="2026-10-01T10:00:00+08:00")

    git_repo.write("app.py", "print('hello')\n")
    git_repo.commit("feat: update greeting", date="2026-10-02T10:00:00+08:00")

    commits = parse_git_log(
        git_repo.root,
        exclude_globs=["*.lock"],
    )
    assert len(commits) == 2
    initial_paths = {f.path for f in commits[1].files}
    assert "poetry.lock" not in initial_paths
    assert "app.py" in initial_paths
    assert "assets/logo.bin" in initial_paths
    bin_change = [f for f in commits[1].files if f.path == "assets/logo.bin"][0]
    assert bin_change.is_binary is True

    limited = parse_git_log(git_repo.root, max_commits=1)
    assert len(limited) == 1
    assert limited[0].subject == "feat: update greeting"


def test_batch_read_blobs_at_revision(git_repo) -> None:
    git_repo.write("a.py", "print('a')\n")
    git_repo.write("b.bin", b"\x00\xff\x00")
    git_repo.commit("feat: add blobs", date="2026-10-01T10:00:00+08:00")

    blobs = read_blobs_at_revision(git_repo.root, "HEAD", ["a.py", "b.bin", "missing.py"])
    assert blobs["a.py"] == b"print('a')\n"
    assert blobs["b.bin"] == b"\x00\xff\x00"
    assert blobs["missing.py"] is None
