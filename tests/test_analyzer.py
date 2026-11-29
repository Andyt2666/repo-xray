"""Tests for analyzer forensics: hotspots, coupling, ownership, and hygiene."""

from __future__ import annotations

from repo_xray.analyzer import analyze_repository
from repo_xray.models import AnalysisConfig


def _complex_py(version: int) -> str:
    return (
        f"def process_{version}(data, mode='a', limit=10):\n"
        "    total = 0\n"
        "    for idx, item in enumerate(data):\n"
        "        if item is None:\n"
        "            continue\n"
        "        if mode == 'a' and item > 0:\n"
        "            if idx < limit:\n"
        "                total += item\n"
        "            else:\n"
        "                total += 1\n"
        "        elif mode == 'b' or item < -5:\n"
        "            total -= item\n"
        "    return total\n"
    )


def test_hotspots_coupling_ownership_and_hygiene(git_repo) -> None:
    # Commit 1: Alice adds core engine + coupled api + readme
    git_repo.write("src/engine.py", _complex_py(1))
    git_repo.write("src/api.py", "def handle():\n    return 1\n")
    git_repo.write("README.md", "# Demo\n")
    git_repo.commit(
        "feat: initialize core engine and api",
        author_name="Alice",
        author_email="alice@example.com",
        date="2026-10-01T09:30:00+08:00",
    )

    # Commits 2-4: Alice evolves engine.py and api.py together (creates coupling + hotspot + silo)
    for i in range(2, 5):
        git_repo.write("src/engine.py", _complex_py(i))
        git_repo.write("src/api.py", f"def handle():\n    return {i}\n")
        git_repo.commit(
            f"fix(engine): iteration {i}",
            author_name="Alice",
            author_email="alice@example.com",
            date=f"2026-10-0{i}T14:00:00+08:00",
        )

    # Commit 5: Bob edits docs on Saturday late night (non-conventional message)
    git_repo.write("docs/guide.md", "# Guide\n\nDetails\n")
    git_repo.commit(
        "update documentation guide",
        author_name="Bob",
        author_email="bob@example.com",
        date="2026-10-03T23:15:00+08:00",  # Saturday 23:15
    )

    # Commit 6: Carol edits engine.py too (Alice still 4/5 = 80% -> bus_factor 1)
    git_repo.write("src/engine.py", _complex_py(5))
    git_repo.commit(
        "perf(engine): optimize loop",
        author_name="Carol",
        author_email="carol@example.com",
        date="2026-10-05T11:00:00+08:00",
    )

    report = analyze_repository(AnalysisConfig(repo_path=str(git_repo.root)))

    assert report.commit_count == 6
    assert report.analyzed_files_count == 4

    # Hotspot: src/engine.py has highest commits (5) AND highest complexity
    assert report.hotspots[0].path == "src/engine.py"
    assert report.hotspots[0].hotspot_score == 100.0
    assert report.hotspots[0].risk_level == "critical"

    # Temporal coupling: src/api.py and src/engine.py co-changed 4 times
    assert len(report.coupling) >= 1
    top_pair = report.coupling[0]
    assert {top_pair.file_a, top_pair.file_b} == {"src/api.py", "src/engine.py"}
    assert top_pair.shared_commits == 4
    assert top_pair.jaccard_coupling == 0.8

    # Ownership: Alice has 4/6 commits (>50%), so repo_bus_factor == 1
    assert report.ownership.repo_bus_factor == 1
    assert report.ownership.total_contributors == 3
    assert report.ownership.silo_files_count >= 1
    silo_paths = {f.path for f in report.ownership.file_ownership if f.is_knowledge_silo}
    assert "src/engine.py" in silo_paths
    assert "src/api.py" in silo_paths

    # Hygiene: 5 of 6 commits are conventional
    assert report.hygiene.conventional_commits == 5
    assert report.hygiene.weekend_commit_rate > 0
    assert report.hygiene.late_night_commit_rate > 0
    assert any(a.category == "hotspot" for a in report.alerts)
    assert any(a.category == "coupling" for a in report.alerts)


def test_bulk_commit_excluded_from_coupling(git_repo) -> None:
    # A commit touching 5 files with max_files_per_commit_for_coupling=3 must not couple them.
    for idx in range(5):
        git_repo.write(f"mod_{idx}.py", f"VALUE = {idx}\n")
    git_repo.commit("chore: bulk commit 1", date="2026-10-01T10:00:00+08:00")

    for idx in range(5):
        git_repo.write(f"mod_{idx}.py", f"VALUE = {idx + 10}\n")
    git_repo.commit("chore: bulk commit 2", date="2026-10-02T10:00:00+08:00")

    report = analyze_repository(
        AnalysisConfig(
            repo_path=str(git_repo.root),
            max_files_per_commit_for_coupling=3,
        )
    )
    assert report.coupling == []
