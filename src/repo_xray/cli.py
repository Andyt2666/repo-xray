"""Command-line interface for repo-xray."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Sequence

from repo_xray import __version__
from repo_xray.analyzer import analyze_repository
from repo_xray.git_parser import GitRepositoryError
from repo_xray.models import AnalysisConfig, RepoReport
from repo_xray.reporters import render_html, render_json, render_markdown, render_terminal


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="repo-xray",
        description=(
            "Zero-dependency Git repository forensics: code hotspots, "
            "temporal co-change coupling, bus factor ownership, and commit hygiene."
        ),
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Path to the target Git repository (default: current directory).",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--rev",
        default="HEAD",
        help="Git revision or branch to inspect (default: HEAD).",
    )
    parser.add_argument(
        "--since",
        default=None,
        help='Analyze commits after date/relative range (e.g. "90 days ago", "2026-01-01").',
    )
    parser.add_argument(
        "--until",
        default=None,
        help="Analyze commits before date.",
    )
    parser.add_argument(
        "--max-commits",
        type=int,
        default=None,
        help="Maximum number of commits to inspect.",
    )
    parser.add_argument(
        "--include-merges",
        action="store_true",
        help="Include merge commits in churn and coupling calculations.",
    )
    parser.add_argument(
        "--include-deleted",
        action="store_true",
        help="Include files deleted before the target revision.",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=None,
        help="Glob pattern to exclude (repeatable, appended to default excludes).",
    )
    parser.add_argument(
        "--min-shared",
        type=int,
        default=2,
        help="Minimum shared commits to report temporal coupling (default: 2).",
    )
    parser.add_argument(
        "--min-coupling",
        type=float,
        default=0.30,
        help="Minimum Jaccard coupling ratio in [0, 1] (default: 0.30).",
    )
    parser.add_argument(
        "--max-commit-files",
        type=int,
        default=30,
        help="Ignore bulk commits touching more than N files for coupling (default: 30).",
    )
    parser.add_argument(
        "--identity",
        choices=("email", "name"),
        default="email",
        help="Author identity grouping mode (default: email).",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=15,
        help="Maximum rows per table in terminal/markdown/html output (default: 15).",
    )
    parser.add_argument(
        "--sections",
        default=None,
        help="Comma-separated terminal sections: hotspots,coupling,ownership,hygiene.",
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("terminal", "json", "markdown", "html"),
        default="terminal",
        help="Output format (default: terminal).",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Write rendered output to a file instead of stdout.",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="Disable ANSI colors in terminal output.",
    )
    parser.add_argument(
        "--fail-on-hotspot",
        type=float,
        default=None,
        help="Exit with code 2 if any file reaches hotspot score >= threshold.",
    )
    parser.add_argument(
        "--min-bus-factor",
        type=int,
        default=None,
        help="Exit with code 2 if repository bus factor is below threshold.",
    )
    return parser


def _evaluate_gates(report: RepoReport, args: argparse.Namespace) -> list[str]:
    failures: list[str] = []
    if args.fail_on_hotspot is not None and report.hotspots:
        max_score = max(h.hotspot_score for h in report.hotspots)
        if max_score >= args.fail_on_hotspot:
            failures.append(
                f"Hotspot score {max_score:.1f} >= threshold {args.fail_on_hotspot:.1f}"
            )
    if args.min_bus_factor is not None and report.commit_count > 0:
        if report.ownership.repo_bus_factor < args.min_bus_factor:
            failures.append(
                f"Repository bus factor {report.ownership.repo_bus_factor} < "
                f"minimum {args.min_bus_factor}"
            )
    return failures


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    default_cfg = AnalysisConfig(repo_path=args.path)
    excludes = list(default_cfg.exclude_globs)
    if args.exclude:
        excludes.extend(args.exclude)

    config = AnalysisConfig(
        repo_path=args.path,
        rev=args.rev,
        since=args.since,
        until=args.until,
        max_commits=args.max_commits,
        include_merges=args.include_merges,
        only_existing=not args.include_deleted,
        exclude_globs=excludes,
        max_files_per_commit_for_coupling=args.max_commit_files,
        min_shared_commits=args.min_shared,
        min_coupling=args.min_coupling,
        top_n=args.top,
        identity_mode=args.identity,
    )

    try:
        report = analyze_repository(config)
    except GitRepositoryError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    sections = (
        [s.strip().lower() for s in args.sections.split(",") if s.strip()]
        if args.sections
        else None
    )

    if args.output_format == "json":
        rendered = render_json(report)
    elif args.output_format == "markdown":
        rendered = render_markdown(report, top_n=args.top)
    elif args.output_format == "html":
        rendered = render_html(report, top_n=max(args.top, 25))
    else:
        use_color = (not args.no_color) and (args.out is None) and sys.stdout.isatty()
        rendered = render_terminal(
            report, top_n=args.top, color=use_color, sections=sections
        )

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
    else:
        print(rendered)

    gate_failures = _evaluate_gates(report, args)
    if gate_failures:
        for msg in gate_failures:
            print(f"Gate failed: {msg}", file=sys.stderr)
        return 2

    return 0
