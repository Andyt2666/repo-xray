"""Core repository forensics engine: hotspots, coupling, ownership, and hygiene."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from itertools import combinations
import math
from pathlib import Path
import re
import statistics

from repo_xray.complexity import analyze_file_complexity
from repo_xray.git_parser import (
    list_tracked_files,
    parse_git_log,
    read_blobs_at_revision,
    resolve_repo_root,
)
from repo_xray.models import (
    AnalysisConfig,
    AuthorShare,
    CommitRecord,
    ContributorStats,
    CouplingPair,
    FileComplexity,
    FileHotspot,
    FileOwnership,
    HygieneAlert,
    HygieneSummary,
    ModuleOwnership,
    OwnershipSummary,
    RepoReport,
)

_CONVENTIONAL_RE = re.compile(
    r"^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)"
    r"(\([a-zA-Z0-9_.\-/]+\))?!?:\s+.+"
)
_WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _author_identity(commit: CommitRecord, mode: str) -> tuple[str, str]:
    """Return (stable_key, display_label) for a commit author."""
    name = commit.author_name or "Unknown"
    email = commit.author_email or ""
    if mode == "name":
        return name.lower(), name
    key = email.lower() if email else name.lower()
    label = f"{name} <{email}>" if email else name
    return key, label


def _compute_bus_factor_and_hhi(
    author_counts: dict[str, int], coverage_target: float = 0.50
) -> tuple[int, float]:
    """Compute bus factor (minimum authors covering >= target) and HHI concentration."""
    total = sum(author_counts.values())
    if total <= 0:
        return 0, 0.0

    sorted_counts = sorted(author_counts.values(), reverse=True)
    hhi = sum((c / total) ** 2 for c in sorted_counts)

    cumulative = 0
    bus_factor = 0
    threshold = total * coverage_target
    for count in sorted_counts:
        cumulative += count
        bus_factor += 1
        if cumulative >= threshold:
            break

    return bus_factor, round(hhi, 4)


def _classify_hotspot(score: float) -> str:
    if score >= 70.0:
        return "critical"
    if score >= 45.0:
        return "high"
    if score >= 20.0:
        return "medium"
    return "low"


def _top_level_module(path: str) -> str:
    normalized = path.replace("\\", "/").lstrip("./")
    if "/" not in normalized:
        return "(root)"
    return normalized.split("/", 1)[0]


def _analyze_hotspots(
    commits: list[CommitRecord],
    tracked_files: set[str],
    repo_root: Path,
    config: AnalysisConfig,
) -> tuple[list[FileHotspot], dict[str, FileComplexity]]:
    """Compute evolutionary churn + static complexity hotspots."""
    file_commits: dict[str, int] = Counter()
    file_added: dict[str, int] = Counter()
    file_deleted: dict[str, int] = Counter()
    file_authors: dict[str, set[str]] = defaultdict(set)
    file_last_mod: dict[str, datetime] = {}

    for commit in commits:
        author_key, _ = _author_identity(commit, config.identity_mode)
        for ch in commit.files:
            if config.only_existing and tracked_files and ch.path not in tracked_files:
                continue
            file_commits[ch.path] += 1
            file_added[ch.path] += ch.added
            file_deleted[ch.path] += ch.deleted
            file_authors[ch.path].add(author_key)
            prev_dt = file_last_mod.get(ch.path)
            if prev_dt is None or commit.authored_at > prev_dt:
                file_last_mod[ch.path] = commit.authored_at

    # Also include tracked files with 0 matched commits in window if needed?
    # Forensics focuses on files with observed history in the selected window.
    candidate_paths = sorted(file_commits.keys())
    existing_candidates = [p for p in candidate_paths if p in tracked_files]
    blobs = read_blobs_at_revision(repo_root, config.rev, existing_candidates)
    complexity_map: dict[str, FileComplexity] = {}
    for path in candidate_paths:
        raw = blobs.get(path) if path in tracked_files else None
        complexity_map[path] = analyze_file_complexity(path, raw)

    if not candidate_paths:
        return [], complexity_map

    max_commits = max(file_commits.values()) or 1
    max_log_churn = max(
        (math.log1p(file_added[p] + file_deleted[p]) for p in candidate_paths),
        default=1.0,
    ) or 1.0
    max_complexity = max(
        (complexity_map[p].complexity_score for p in candidate_paths),
        default=1.0,
    ) or 1.0

    hotspots: list[FileHotspot] = []
    for path in candidate_paths:
        c_count = file_commits[path]
        added = file_added[path]
        deleted = file_deleted[path]
        total_churn = added + deleted
        comp = complexity_map[path]

        churn_norm = (
            0.6 * (c_count / max_commits)
            + 0.4 * (math.log1p(total_churn) / max_log_churn)
        )
        complexity_norm = (
            comp.complexity_score / max_complexity if max_complexity > 0 else 0.0
        )
        hotspot_score = round(
            100.0 * math.sqrt(max(0.0, churn_norm) * max(0.0, complexity_norm)), 1
        )

        hotspots.append(
            FileHotspot(
                path=path,
                exists_at_head=path in tracked_files,
                commits=c_count,
                lines_added=added,
                lines_deleted=deleted,
                total_churn=total_churn,
                authors_count=len(file_authors[path]),
                last_modified=file_last_mod[path].isoformat(),
                sloc=comp.sloc,
                cyclomatic=comp.cyclomatic,
                max_nesting=comp.max_nesting,
                complexity_score=comp.complexity_score,
                churn_norm=round(churn_norm, 3),
                complexity_norm=round(complexity_norm, 3),
                hotspot_score=hotspot_score,
                risk_level=_classify_hotspot(hotspot_score),
            )
        )

    hotspots.sort(
        key=lambda h: (-h.hotspot_score, -h.commits, -h.total_churn, h.path)
    )
    return hotspots, complexity_map


def _analyze_coupling(
    commits: list[CommitRecord],
    tracked_files: set[str],
    config: AnalysisConfig,
) -> list[CouplingPair]:
    """Mine temporal co-change coupling across non-bulk commits."""
    eligible_commits = 0
    file_occ: dict[str, int] = Counter()
    pair_occ: dict[tuple[str, str], int] = Counter()

    for commit in commits:
        paths = [
            ch.path
            for ch in commit.files
            if not (config.only_existing and tracked_files and ch.path not in tracked_files)
        ]
        unique_paths = sorted(set(paths))
        if not unique_paths:
            continue
        if len(unique_paths) > config.max_files_per_commit_for_coupling:
            continue

        eligible_commits += 1
        for p in unique_paths:
            file_occ[p] += 1
        if len(unique_paths) >= 2:
            for pair in combinations(unique_paths, 2):
                pair_occ[pair] += 1

    if eligible_commits == 0:
        return []

    pairs: list[CouplingPair] = []
    for (file_a, file_b), shared in pair_occ.items():
        if shared < config.min_shared_commits:
            continue
        commits_a = file_occ[file_a]
        commits_b = file_occ[file_b]
        union = commits_a + commits_b - shared
        jaccard = shared / union if union > 0 else 0.0
        if jaccard < config.min_coupling:
            continue

        support = shared / eligible_commits
        prob_a = commits_a / eligible_commits
        prob_b = commits_b / eligible_commits
        lift = support / (prob_a * prob_b) if (prob_a > 0 and prob_b > 0) else 0.0

        pairs.append(
            CouplingPair(
                file_a=file_a,
                file_b=file_b,
                shared_commits=shared,
                commits_a=commits_a,
                commits_b=commits_b,
                jaccard_coupling=round(jaccard, 3),
                confidence_a_to_b=round(shared / commits_a, 3),
                confidence_b_to_a=round(shared / commits_b, 3),
                support=round(support, 3),
                lift=round(lift, 2),
            )
        )

    pairs.sort(
        key=lambda p: (-p.jaccard_coupling, -p.shared_commits, p.file_a, p.file_b)
    )
    return pairs


def _analyze_ownership(
    commits: list[CommitRecord],
    tracked_files: set[str],
    config: AnalysisConfig,
) -> OwnershipSummary:
    """Compute contributor profiles, per-file bus factor, and module ownership."""
    if not commits:
        return OwnershipSummary(
            repo_bus_factor=0,
            total_contributors=0,
            active_contributors=0,
            silo_files_count=0,
        )

    latest_dt = max(c.authored_at for c in commits)
    active_cutoff = latest_dt - timedelta(days=config.active_days_window)

    author_labels: dict[str, str] = {}
    author_commits: dict[str, int] = Counter()
    author_files: dict[str, set[str]] = defaultdict(set)
    author_added: dict[str, int] = Counter()
    author_deleted: dict[str, int] = Counter()
    author_first: dict[str, datetime] = {}
    author_last: dict[str, datetime] = {}

    file_author_commits: dict[str, dict[str, int]] = defaultdict(Counter)
    file_author_lines: dict[str, dict[str, int]] = defaultdict(Counter)
    module_author_touches: dict[str, dict[str, int]] = defaultdict(Counter)
    module_files: dict[str, set[str]] = defaultdict(set)

    for commit in commits:
        key, label = _author_identity(commit, config.identity_mode)
        # Prefer the longest/most descriptive label seen for the key.
        if key not in author_labels or len(label) > len(author_labels[key]):
            author_labels[key] = label

        author_commits[key] += 1
        if key not in author_first or commit.authored_at < author_first[key]:
            author_first[key] = commit.authored_at
        if key not in author_last or commit.authored_at > author_last[key]:
            author_last[key] = commit.authored_at

        for ch in commit.files:
            if config.only_existing and tracked_files and ch.path not in tracked_files:
                continue
            author_files[key].add(ch.path)
            author_added[key] += ch.added
            author_deleted[key] += ch.deleted

            file_author_commits[ch.path][key] += 1
            file_author_lines[ch.path][key] += ch.churn

            mod = _top_level_module(ch.path)
            module_files[mod].add(ch.path)
            module_author_touches[mod][key] += 1

    total_commits = len(commits)
    contributors: list[ContributorStats] = []
    for key, c_count in sorted(
        author_commits.items(), key=lambda kv: (-kv[1], kv[0])
    ):
        contributors.append(
            ContributorStats(
                author=author_labels[key],
                commits=c_count,
                commit_share=round(c_count / total_commits, 3),
                files_touched=len(author_files[key]),
                lines_added=author_added[key],
                lines_deleted=author_deleted[key],
                first_commit=author_first[key].isoformat(),
                last_commit=author_last[key].isoformat(),
                is_active=author_last[key] >= active_cutoff,
            )
        )

    repo_bus_factor, _ = _compute_bus_factor_and_hhi(dict(author_commits), 0.50)

    file_ownership: list[FileOwnership] = []
    silo_count = 0
    for path, counts in file_author_commits.items():
        total_f = sum(counts.values())
        bus_factor, hhi = _compute_bus_factor_and_hhi(dict(counts), 0.50)
        sorted_authors = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        top_key, top_count = sorted_authors[0]
        primary_share = round(top_count / total_f, 3)
        is_silo = bus_factor == 1 and total_f >= 3 and primary_share >= 0.70
        if is_silo:
            silo_count += 1

        top_shares = [
            AuthorShare(
                author=author_labels[a_key],
                commits=a_count,
                commit_share=round(a_count / total_f, 3),
                lines_changed=file_author_lines[path][a_key],
            )
            for a_key, a_count in sorted_authors[:3]
        ]

        file_ownership.append(
            FileOwnership(
                path=path,
                total_commits=total_f,
                unique_authors=len(counts),
                primary_author=author_labels[top_key],
                primary_share=primary_share,
                hhi=hhi,
                bus_factor=bus_factor,
                is_knowledge_silo=is_silo,
                top_authors=top_shares,
            )
        )

    file_ownership.sort(
        key=lambda f: (
            not f.is_knowledge_silo,
            f.bus_factor,
            -f.total_commits,
            f.path,
        )
    )

    modules: list[ModuleOwnership] = []
    for mod, counts in module_author_touches.items():
        total_m = sum(counts.values())
        bus_factor, hhi = _compute_bus_factor_and_hhi(dict(counts), 0.50)
        top_key, top_count = max(counts.items(), key=lambda kv: (kv[1], kv[0]))
        modules.append(
            ModuleOwnership(
                module=mod,
                files_count=len(module_files[mod]),
                total_commits=total_m,
                unique_authors=len(counts),
                primary_author=author_labels[top_key],
                primary_share=round(top_count / total_m, 3),
                hhi=hhi,
                bus_factor=bus_factor,
            )
        )
    modules.sort(key=lambda m: (m.bus_factor, -m.total_commits, m.module))

    return OwnershipSummary(
        repo_bus_factor=repo_bus_factor,
        total_contributors=len(contributors),
        active_contributors=sum(1 for c in contributors if c.is_active),
        silo_files_count=silo_count,
        contributors=contributors,
        modules=modules,
        file_ownership=file_ownership,
    )


def _analyze_hygiene(
    commits: list[CommitRecord], config: AnalysisConfig
) -> HygieneSummary:
    """Evaluate commit message conventions, sizes, and temporal cadence."""
    if not commits:
        return HygieneSummary(
            total_commits=0,
            conventional_commits=0,
            conventional_rate=0.0,
            avg_files_per_commit=0.0,
            median_files_per_commit=0.0,
            avg_churn_per_commit=0.0,
            median_churn_per_commit=0.0,
            large_commits_count=0,
            weekend_commit_rate=0.0,
            late_night_commit_rate=0.0,
            commits_by_weekday={d: 0 for d in _WEEKDAYS},
            commits_by_hour={f"{h:02d}": 0 for h in range(24)},
            commits_by_month={},
        )

    conventional_count = 0
    files_counts: list[int] = []
    churn_counts: list[int] = []
    weekday_counts: dict[str, int] = {d: 0 for d in _WEEKDAYS}
    hour_counts: dict[str, int] = {f"{h:02d}": 0 for h in range(24)}
    month_counts: dict[str, int] = Counter()
    weekend_count = 0
    late_night_count = 0
    large_commits: list[dict[str, object]] = []

    for commit in commits:
        if _CONVENTIONAL_RE.match(commit.subject):
            conventional_count += 1

        f_count = len(commit.files)
        churn = commit.total_churn
        files_counts.append(f_count)
        churn_counts.append(churn)

        if f_count >= config.large_commit_files or churn >= config.large_commit_churn:
            large_commits.append(
                {
                    "sha": commit.sha[:8],
                    "author": commit.author_name,
                    "date": commit.authored_at.isoformat(),
                    "files": f_count,
                    "churn": churn,
                    "subject": commit.subject[:80],
                }
            )

        wd_idx = commit.authored_at.weekday()
        weekday_counts[_WEEKDAYS[wd_idx]] += 1
        if wd_idx >= 5:
            weekend_count += 1

        hr = commit.authored_at.hour
        hour_counts[f"{hr:02d}"] += 1
        if hr >= 22 or hr < 6:
            late_night_count += 1

        month_counts[commit.authored_at.strftime("%Y-%m")] += 1

    total = len(commits)
    return HygieneSummary(
        total_commits=total,
        conventional_commits=conventional_count,
        conventional_rate=round(conventional_count / total, 3),
        avg_files_per_commit=round(statistics.fmean(files_counts), 2),
        median_files_per_commit=round(float(statistics.median(files_counts)), 2),
        avg_churn_per_commit=round(statistics.fmean(churn_counts), 2),
        median_churn_per_commit=round(float(statistics.median(churn_counts)), 2),
        large_commits_count=len(large_commits),
        weekend_commit_rate=round(weekend_count / total, 3),
        late_night_commit_rate=round(late_night_count / total, 3),
        commits_by_weekday=weekday_counts,
        commits_by_hour=hour_counts,
        commits_by_month=dict(sorted(month_counts.items())),
        large_commits=large_commits[:10],
    )


def _build_alerts(
    hotspots: list[FileHotspot],
    coupling: list[CouplingPair],
    ownership: OwnershipSummary,
    hygiene: HygieneSummary,
) -> list[HygieneAlert]:
    """Synthesize prioritized warnings from forensics findings."""
    alerts: list[HygieneAlert] = []

    for h in hotspots[:5]:
        if h.hotspot_score >= 70.0:
            alerts.append(
                HygieneAlert(
                    severity="high",
                    category="hotspot",
                    target=h.path,
                    message=(
                        f"Critical hotspot (score {h.hotspot_score}): "
                        f"{h.commits} commits, {h.total_churn} churned lines, "
                        f"complexity {h.complexity_score}."
                    ),
                )
            )

    for pair in coupling[:5]:
        if pair.jaccard_coupling >= 0.70 and pair.shared_commits >= 3:
            alerts.append(
                HygieneAlert(
                    severity="medium",
                    category="coupling",
                    target=f"{pair.file_a} <-> {pair.file_b}",
                    message=(
                        f"Strong temporal coupling ({pair.jaccard_coupling * 100:.0f}% Jaccard "
                        f"across {pair.shared_commits} shared commits)."
                    ),
                )
            )

    for fo in ownership.file_ownership[:5]:
        if fo.is_knowledge_silo and fo.total_commits >= 4:
            alerts.append(
                HygieneAlert(
                    severity="medium",
                    category="silo",
                    target=fo.path,
                    message=(
                        f"Knowledge silo: {fo.primary_author} owns "
                        f"{fo.primary_share * 100:.0f}% of {fo.total_commits} commits."
                    ),
                )
            )

    if hygiene.total_commits >= 5 and ownership.repo_bus_factor <= 1:
        alerts.append(
            HygieneAlert(
                severity="high",
                category="bus-factor",
                target="repository",
                message=(
                    f"Repository bus factor is {ownership.repo_bus_factor} "
                    f"across {hygiene.total_commits} commits."
                ),
            )
        )

    if hygiene.total_commits >= 5 and hygiene.conventional_rate < 0.30:
        alerts.append(
            HygieneAlert(
                severity="low",
                category="hygiene",
                target="commit-messages",
                message=(
                    f"Only {hygiene.conventional_rate * 100:.1f}% of commits follow "
                    "Conventional Commits format."
                ),
            )
        )

    return alerts


def analyze_repository(config: AnalysisConfig) -> RepoReport:
    """Run complete Git forensics analysis and return a structured RepoReport."""
    repo_root = resolve_repo_root(config.repo_path)
    tracked_files = list_tracked_files(repo_root, config.rev)
    commits = parse_git_log(
        repo_root,
        rev=config.rev,
        since=config.since,
        until=config.until,
        max_commits=config.max_commits,
        include_merges=config.include_merges,
        exclude_globs=config.exclude_globs,
        track_renames=True,
    )

    hotspots, _ = _analyze_hotspots(commits, tracked_files, repo_root, config)
    coupling = _analyze_coupling(commits, tracked_files, config)
    ownership = _analyze_ownership(commits, tracked_files, config)
    hygiene = _analyze_hygiene(commits, config)
    alerts = _build_alerts(hotspots, coupling, ownership, hygiene)

    if commits:
        earliest = min(c.authored_at for c in commits).isoformat()
        latest = max(c.authored_at for c in commits).isoformat()
    else:
        earliest = None
        latest = None

    return RepoReport(
        schema_version="1.0",
        generated_at=datetime.now(timezone.utc).isoformat(),
        repository_name=repo_root.name,
        repository_path=str(repo_root),
        revision=config.rev,
        commit_count=len(commits),
        analyzed_files_count=len(hotspots),
        date_range={"earliest": earliest, "latest": latest},
        hotspots=hotspots,
        coupling=coupling,
        ownership=ownership,
        hygiene=hygiene,
        alerts=alerts,
    )
