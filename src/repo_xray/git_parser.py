"""Git subprocess execution and zero-ambiguity log/tree parsing."""

from __future__ import annotations

from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path
import subprocess

from repo_xray.models import CommitRecord, FileChange


class GitRepositoryError(RuntimeError):
    """Raised when the target directory is not a readable Git repository."""


def _run_git(
    repo_path: Path,
    args: list[str],
    *,
    text: bool = True,
) -> subprocess.CompletedProcess[str] | subprocess.CompletedProcess[bytes]:
    cmd = ["git", "-C", str(repo_path), *args]
    try:
        if text:
            return subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
        return subprocess.run(cmd, capture_output=True, check=False)
    except OSError as exc:
        raise GitRepositoryError(f"Failed to invoke git: {exc}") from exc


def resolve_repo_root(path: str | Path) -> Path:
    """Resolve and validate the Git repository root for a given path."""
    target = Path(path).resolve()
    if not target.exists():
        raise GitRepositoryError(f"Path does not exist: {target}")
    if target.is_file():
        target = target.parent

    res = _run_git(target, ["rev-parse", "--show-toplevel"])
    if res.returncode != 0:
        stderr = (res.stderr or "").strip()
        raise GitRepositoryError(f"Not a git repository ({target}): {stderr}")
    return Path(res.stdout.strip()).resolve()


def revision_exists(repo_root: Path, rev: str) -> bool:
    """Return True if the specified revision resolves in the repository."""
    res = _run_git(repo_root, ["rev-parse", "--verify", "--quiet", rev])
    return res.returncode == 0


def list_tracked_files(repo_root: Path, rev: str = "HEAD") -> set[str]:
    """List all tracked file paths at the given revision."""
    if not revision_exists(repo_root, rev):
        return set()
    res = _run_git(repo_root, ["ls-tree", "-r", "--name-only", "-z", rev], text=False)
    if res.returncode != 0:
        return set()
    raw = res.stdout
    return {
        item.decode("utf-8", errors="replace")
        for item in raw.split(b"\x00")
        if item
    }


def read_blob_at_revision(repo_root: Path, rev: str, rel_path: str) -> bytes | None:
    """Read raw file bytes at a specific Git revision, returning None if missing."""
    return read_blobs_at_revision(repo_root, rev, [rel_path]).get(rel_path)


def read_blobs_at_revision(
    repo_root: Path, rev: str, rel_paths: list[str]
) -> dict[str, bytes | None]:
    """Batch-read file blobs at a revision using a single `git cat-file --batch` call."""
    if not rel_paths:
        return {}

    payload = "".join(f"{rev}:{p}\n" for p in rel_paths).encode("utf-8")
    res = subprocess.run(
        ["git", "-C", str(repo_root), "cat-file", "--batch"],
        input=payload,
        capture_output=True,
        check=False,
    )
    if res.returncode != 0:
        return {p: None for p in rel_paths}

    out = res.stdout
    pos = 0
    total = len(out)
    results: dict[str, bytes | None] = {}

    for rel_path in rel_paths:
        nl = out.find(b"\n", pos)
        if nl == -1:
            results[rel_path] = None
            continue
        header = out[pos:nl].decode("utf-8", errors="replace").rstrip("\r")
        pos = nl + 1

        if header.endswith(" missing") or header.endswith(" ambiguous"):
            results[rel_path] = None
            continue

        parts = header.rsplit(" ", 2)
        if len(parts) != 3:
            results[rel_path] = None
            continue

        obj_type = parts[1]
        try:
            size = int(parts[2])
        except ValueError:
            results[rel_path] = None
            continue

        if pos + size > total:
            results[rel_path] = None
            break

        content = out[pos : pos + size]
        pos += size
        if pos < total and out[pos : pos + 1] == b"\n":
            pos += 1

        results[rel_path] = content if obj_type == "blob" else None

    return results


def matches_exclude(path: str, exclude_globs: list[str]) -> bool:
    """Return True if a normalized POSIX path matches any exclude glob."""
    normalized = path.replace("\\", "/").lstrip("./")
    basename = normalized.rsplit("/", 1)[-1]
    for pattern in exclude_globs:
        pat = pattern.replace("\\", "/")
        if fnmatch(normalized, pat) or fnmatch(basename, pat):
            return True
    return False


def _parse_numstat_tokens(tokens: list[bytes]) -> list[FileChange]:
    """Parse NUL-delimited `--numstat -z` entries including renames."""
    changes: list[FileChange] = []
    idx = 0
    total = len(tokens)

    while idx < total:
        raw_tok = tokens[idx].lstrip(b"\r\n")
        idx += 1
        if not raw_tok:
            continue

        parts = raw_tok.split(b"\t", 2)
        if len(parts) < 3:
            continue

        added_raw, deleted_raw, path_raw = parts
        is_binary = added_raw == b"-" or deleted_raw == b"-"
        added = 0 if is_binary else int(added_raw.decode("ascii", errors="replace") or 0)
        deleted = 0 if is_binary else int(deleted_raw.decode("ascii", errors="replace") or 0)

        if path_raw == b"":
            # Rename entry in `-M -z` emits `added\tdeleted\t\0old_path\0new_path\0`.
            if idx + 1 >= total:
                break
            old_path = tokens[idx].decode("utf-8", errors="replace")
            new_path = tokens[idx + 1].decode("utf-8", errors="replace")
            idx += 2
            changes.append(
                FileChange(
                    path=new_path,
                    added=added,
                    deleted=deleted,
                    is_binary=is_binary,
                    previous_path=old_path,
                )
            )
        else:
            path = path_raw.decode("utf-8", errors="replace")
            changes.append(
                FileChange(
                    path=path,
                    added=added,
                    deleted=deleted,
                    is_binary=is_binary,
                )
            )

    return changes


def parse_git_log(
    repo_root: Path,
    *,
    rev: str = "HEAD",
    since: str | None = None,
    until: str | None = None,
    max_commits: int | None = None,
    include_merges: bool = False,
    exclude_globs: list[str] | None = None,
    track_renames: bool = True,
) -> list[CommitRecord]:
    """Parse commit history and per-file diff statistics from a Git repository."""
    if not revision_exists(repo_root, rev):
        return []

    args = [
        "log",
        rev,
        "-M",
        "-z",
        "--numstat",
        "--format=%x1e%H%x1f%P%x1f%an%x1f%ae%x1f%aI%x1f%s%x1d",
    ]
    if not include_merges:
        args.append("--no-merges")
    if since:
        args.extend(["--since", since])
    if until:
        args.extend(["--until", until])
    if max_commits is not None and max_commits > 0:
        args.extend(["-n", str(max_commits)])

    res = _run_git(repo_root, args, text=False)
    if res.returncode != 0:
        stderr = res.stderr.decode("utf-8", errors="replace").strip()
        raise GitRepositoryError(f"git log failed: {stderr}")

    raw_records = res.stdout.split(b"\x1e")
    commits: list[CommitRecord] = []
    rename_map: dict[str, str] = {}
    excludes = exclude_globs or []

    for rec in raw_records:
        if not rec:
            continue
        if b"\x1d" not in rec:
            continue

        header_bytes, stats_bytes = rec.split(b"\x1d", 1)
        header_fields = header_bytes.decode("utf-8", errors="replace").split("\x1f")
        if len(header_fields) < 6:
            continue

        sha, parents_str, author_name, author_email, authored_iso, subject = header_fields[:6]
        is_merge = len(parents_str.split()) > 1
        try:
            authored_at = datetime.fromisoformat(authored_iso.strip())
        except ValueError:
            authored_at = datetime.now().astimezone()

        stat_tokens = stats_bytes.split(b"\x00")
        raw_changes = _parse_numstat_tokens(stat_tokens)

        normalized_changes: list[FileChange] = []
        seen_paths: set[str] = set()
        for ch in raw_changes:
            canonical_path = rename_map.get(ch.path, ch.path) if track_renames else ch.path
            if track_renames and ch.previous_path:
                # Map older path names to the newest canonical name seen so far.
                rename_map[ch.previous_path] = canonical_path

            if excludes and matches_exclude(canonical_path, excludes):
                continue

            if canonical_path in seen_paths:
                continue
            seen_paths.add(canonical_path)

            normalized_changes.append(
                FileChange(
                    path=canonical_path,
                    added=ch.added,
                    deleted=ch.deleted,
                    is_binary=ch.is_binary,
                    previous_path=ch.previous_path,
                )
            )

        commits.append(
            CommitRecord(
                sha=sha.strip(),
                author_name=author_name.strip(),
                author_email=author_email.strip(),
                authored_at=authored_at,
                subject=subject.strip(),
                files=normalized_changes,
                is_merge=is_merge,
            )
        )

    return commits
