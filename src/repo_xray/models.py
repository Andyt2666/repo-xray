"""Core data models for repo-xray."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any


@dataclass(slots=True)
class FileChange:
    """A single file modification inside a Git commit."""

    path: str
    added: int
    deleted: int
    is_binary: bool = False
    previous_path: str | None = None

    @property
    def churn(self) -> int:
        """Total lines added plus deleted."""
        return self.added + self.deleted


@dataclass(slots=True)
class CommitRecord:
    """Parsed metadata and file changes for a single Git commit."""

    sha: str
    author_name: str
    author_email: str
    authored_at: datetime
    subject: str
    files: list[FileChange] = field(default_factory=list)
    is_merge: bool = False

    @property
    def total_added(self) -> int:
        return sum(f.added for f in self.files)

    @property
    def total_deleted(self) -> int:
        return sum(f.deleted for f in self.files)

    @property
    def total_churn(self) -> int:
        return self.total_added + self.total_deleted


@dataclass(slots=True)
class FileComplexity:
    """Static complexity metrics for a file at the analyzed revision."""

    path: str
    language: str
    total_lines: int
    sloc: int
    cyclomatic: int | None
    max_nesting: int
    mean_indent: float
    indent_std: float
    function_count: int
    class_count: int
    is_binary: bool
    complexity_score: float


@dataclass(slots=True)
class FileHotspot:
    """Combined evolutionary churn and static complexity metrics for a file."""

    path: str
    exists_at_head: bool
    commits: int
    lines_added: int
    lines_deleted: int
    total_churn: int
    authors_count: int
    last_modified: str
    sloc: int
    cyclomatic: int | None
    max_nesting: int
    complexity_score: float
    churn_norm: float
    complexity_norm: float
    hotspot_score: float
    risk_level: str


@dataclass(slots=True)
class CouplingPair:
    """Temporal co-change relationship between two files."""

    file_a: str
    file_b: str
    shared_commits: int
    commits_a: int
    commits_b: int
    jaccard_coupling: float
    confidence_a_to_b: float
    confidence_b_to_a: float
    support: float
    lift: float


@dataclass(slots=True)
class AuthorShare:
    """Contribution share of a single author for a file or module."""

    author: str
    commits: int
    commit_share: float
    lines_changed: int


@dataclass(slots=True)
class FileOwnership:
    """Knowledge ownership and bus-factor metrics for a file."""

    path: str
    total_commits: int
    unique_authors: int
    primary_author: str
    primary_share: float
    hhi: float
    bus_factor: int
    is_knowledge_silo: bool
    top_authors: list[AuthorShare] = field(default_factory=list)


@dataclass(slots=True)
class ContributorStats:
    """Repository-wide contribution profile for an author."""

    author: str
    commits: int
    commit_share: float
    files_touched: int
    lines_added: int
    lines_deleted: int
    first_commit: str
    last_commit: str
    is_active: bool


@dataclass(slots=True)
class ModuleOwnership:
    """Aggregated bus-factor and ownership metrics for a top-level directory."""

    module: str
    files_count: int
    total_commits: int
    unique_authors: int
    primary_author: str
    primary_share: float
    hhi: float
    bus_factor: int


@dataclass(slots=True)
class OwnershipSummary:
    """Repository-level knowledge distribution and bus-factor summary."""

    repo_bus_factor: int
    total_contributors: int
    active_contributors: int
    silo_files_count: int
    contributors: list[ContributorStats] = field(default_factory=list)
    modules: list[ModuleOwnership] = field(default_factory=list)
    file_ownership: list[FileOwnership] = field(default_factory=list)


@dataclass(slots=True)
class HygieneAlert:
    """Actionable warning emitted by repository hygiene or risk checks."""

    severity: str
    category: str
    target: str
    message: str


@dataclass(slots=True)
class HygieneSummary:
    """Commit hygiene, size distribution, and temporal cadence metrics."""

    total_commits: int
    conventional_commits: int
    conventional_rate: float
    avg_files_per_commit: float
    median_files_per_commit: float
    avg_churn_per_commit: float
    median_churn_per_commit: float
    large_commits_count: int
    weekend_commit_rate: float
    late_night_commit_rate: float
    commits_by_weekday: dict[str, int] = field(default_factory=dict)
    commits_by_hour: dict[str, int] = field(default_factory=dict)
    commits_by_month: dict[str, int] = field(default_factory=dict)
    large_commits: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class AnalysisConfig:
    """Configuration options controlling repository parsing and forensics."""

    repo_path: str
    rev: str = "HEAD"
    since: str | None = None
    until: str | None = None
    max_commits: int | None = None
    include_merges: bool = False
    only_existing: bool = True
    exclude_globs: list[str] = field(
        default_factory=lambda: [
            "*.lock",
            "package-lock.json",
            "yarn.lock",
            "pnpm-lock.yaml",
            "poetry.lock",
            "Cargo.lock",
            "*.min.js",
            "*.min.css",
            "dist/*",
            "build/*",
            "node_modules/*",
            ".venv/*",
        ]
    )
    max_files_per_commit_for_coupling: int = 30
    min_shared_commits: int = 2
    min_coupling: float = 0.30
    active_days_window: int = 90
    large_commit_files: int = 20
    large_commit_churn: int = 500
    top_n: int = 15
    identity_mode: str = "email"  # "email" or "name"


@dataclass(slots=True)
class RepoReport:
    """Complete repository forensics report."""

    schema_version: str
    generated_at: str
    repository_name: str
    repository_path: str
    revision: str
    commit_count: int
    analyzed_files_count: int
    date_range: dict[str, str | None]
    hotspots: list[FileHotspot]
    coupling: list[CouplingPair]
    ownership: OwnershipSummary
    hygiene: HygieneSummary
    alerts: list[HygieneAlert]

    def to_dict(self) -> dict[str, Any]:
        """Convert the full report into a JSON-serializable dictionary."""
        return asdict(self)
