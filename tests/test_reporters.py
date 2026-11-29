"""Tests for terminal, JSON, Markdown, and HTML/SVG reporters."""

from __future__ import annotations

import json

from repo_xray.analyzer import analyze_repository
from repo_xray.models import AnalysisConfig
from repo_xray.reporters import render_html, render_json, render_markdown, render_terminal


def test_all_reporters_and_html_escaping(git_repo) -> None:
    git_repo.write("src/core&utils.py", "def f(x):\n    return x + 1\n")
    git_repo.write("src/helper.py", "def h():\n    return 2\n")
    git_repo.commit(
        "feat: add initial files",
        author_name="Alice <Team>",
        author_email="alice@example.com",
        date="2026-10-01T10:00:00+08:00",
    )

    git_repo.write("src/core&utils.py", "def f(x):\n    if x:\n        return x\n    return 0\n")
    git_repo.write("src/helper.py", "def h():\n    return 3\n")
    git_repo.commit(
        "fix: update files together",
        author_name="Bob <Ops>",
        author_email="bob@example.com",
        date="2026-10-02T10:00:00+08:00",
    )

    report = analyze_repository(AnalysisConfig(repo_path=str(git_repo.root)))

    term = render_terminal(report, color=False)
    assert "REPO-XRAY FORENSICS REPORT" in term
    assert "CODE HOTSPOTS" in term
    assert "TEMPORAL COUPLING" in term

    term_only_hotspots = render_terminal(report, color=False, sections=["hotspots"])
    assert "CODE HOTSPOTS" in term_only_hotspots
    assert "TEMPORAL COUPLING" not in term_only_hotspots

    raw_json = render_json(report)
    parsed = json.loads(raw_json)
    assert parsed["schema_version"] == "1.0"
    assert parsed["commit_count"] == 2
    assert len(parsed["hotspots"]) == 2

    md = render_markdown(report)
    assert "# repo-xray Report:" in md
    assert "## Top Hotspots" in md

    html_doc = render_html(report)
    assert "<!DOCTYPE html>" in html_doc
    assert "<svg" in html_doc
    # Special HTML characters in filenames and author labels must be escaped
    assert "src/core&amp;utils.py" in html_doc
    assert "Bob Ops &lt;bob@example.com&gt;" in html_doc
    assert "Top Contributors" in html_doc
