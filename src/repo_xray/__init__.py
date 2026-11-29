"""repo-xray: Zero-dependency Git repository forensics toolkit."""

from repo_xray.analyzer import analyze_repository
from repo_xray.models import (
    AnalysisConfig,
    CommitRecord,
    CouplingPair,
    FileComplexity,
    FileHotspot,
    FileOwnership,
    HygieneSummary,
    OwnershipSummary,
    RepoReport,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "AnalysisConfig",
    "CommitRecord",
    "CouplingPair",
    "FileComplexity",
    "FileHotspot",
    "FileOwnership",
    "HygieneSummary",
    "OwnershipSummary",
    "RepoReport",
    "analyze_repository",
]
