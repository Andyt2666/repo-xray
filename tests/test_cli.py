"""End-to-end CLI tests."""

from __future__ import annotations

import json
from pathlib import Path

from repo_xray.cli import main


def test_cli_outputs_and_quality_gates(git_repo, tmp_path: Path, capsys) -> None:
    git_repo.write("core.py", "def run(n):\n    if n > 0:\n        return n\n    return 0\n")
    git_repo.commit("feat: add core", date="2026-10-01T10:00:00+08:00")
    git_repo.write("core.py", "def run(n):\n    if n > 1:\n        return n\n    return 0\n")
    git_repo.commit("fix: tighten threshold", date="2026-10-02T10:00:00+08:00")

    # JSON to stdout
    rc = main([str(git_repo.root), "--format", "json"])
    assert rc == 0
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["commit_count"] == 2

    # HTML written to file
    html_file = tmp_path / "out" / "report.html"
    rc_html = main([str(git_repo.root), "--format", "html", "--out", str(html_file)])
    assert rc_html == 0
    assert html_file.exists()
    assert "<svg" in html_file.read_text(encoding="utf-8")

    # Gate failure on hotspot threshold
    rc_gate = main(
        [str(git_repo.root), "--no-color", "--fail-on-hotspot", "50.0"]
    )
    assert rc_gate == 2
    err_out = capsys.readouterr().err
    assert "Gate failed:" in err_out

    # Gate failure on min bus factor
    rc_bf = main([str(git_repo.root), "--no-color", "--min-bus-factor", "2"])
    assert rc_bf == 2


def test_cli_non_repo_returns_error_code_1(tmp_path: Path, capsys) -> None:
    rc = main([str(tmp_path)])
    assert rc == 1
    assert "Error:" in capsys.readouterr().err
