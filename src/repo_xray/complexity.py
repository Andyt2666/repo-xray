"""Static complexity estimation across Python (AST) and general text languages."""

from __future__ import annotations

import ast
import math
from pathlib import Path
import statistics

from repo_xray.models import FileComplexity

_EXT_LANGUAGE_MAP: dict[str, str] = {
    ".py": "Python",
    ".pyw": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".go": "Go",
    ".rs": "Rust",
    ".java": "Java",
    ".kt": "Kotlin",
    ".c": "C",
    ".h": "C/C++",
    ".cpp": "C++",
    ".cc": "C++",
    ".hpp": "C++",
    ".cs": "C#",
    ".rb": "Ruby",
    ".php": "PHP",
    ".swift": "Swift",
    ".scala": "Scala",
    ".sh": "Shell",
    ".ps1": "PowerShell",
    ".sql": "SQL",
    ".html": "HTML",
    ".css": "CSS",
    ".scss": "SCSS",
    ".json": "JSON",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".toml": "TOML",
    ".xml": "XML",
    ".md": "Markdown",
}

_BRANCH_NODES = (
    ast.If,
    ast.While,
    ast.For,
    ast.AsyncFor,
    ast.ExceptHandler,
    ast.With,
    ast.AsyncWith,
    ast.IfExp,
)

_NESTABLE_NODES = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.If,
    ast.While,
    ast.For,
    ast.AsyncFor,
    ast.With,
    ast.AsyncWith,
    ast.Try,
)


def detect_language(path: str) -> str:
    """Infer programming/markup language label from a file path."""
    suffix = Path(path).suffix.lower()
    if suffix in _EXT_LANGUAGE_MAP:
        return _EXT_LANGUAGE_MAP[suffix]
    name = Path(path).name.lower()
    if name in {"dockerfile", "makefile"}:
        return name.capitalize()
    return "Text"


def is_binary_bytes(raw: bytes) -> bool:
    """Heuristically check whether raw file bytes represent a binary file."""
    return b"\x00" in raw[:8192]


def _indentation_stats(lines: list[str]) -> tuple[int, float, float, int]:
    """Compute (sloc, mean_indent, indent_std, max_indent_levels) from lines."""
    indents: list[int] = []
    for line in lines:
        stripped = line.lstrip(" \t")
        if not stripped:
            continue
        expanded = line[: len(line) - len(stripped)].replace("\t", "    ")
        indents.append(len(expanded))

    if not indents:
        return 0, 0.0, 0.0, 0

    sloc = len(indents)
    mean_indent = statistics.fmean(indents)
    indent_std = statistics.pstdev(indents) if sloc > 1 else 0.0
    max_indent_levels = max(round(i / 4) for i in indents)
    return sloc, round(mean_indent, 2), round(indent_std, 2), max_indent_levels


class _PythonAstMetrics(ast.NodeVisitor):
    """AST visitor computing McCabe cyclomatic complexity and max block nesting."""

    def __init__(self) -> None:
        self.cyclomatic = 1
        self.max_nesting = 0
        self.function_count = 0
        self.class_count = 0
        self._depth = 0

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.function_count += 1
        self._visit_nested(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.function_count += 1
        self._visit_nested(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.class_count += 1
        self._visit_nested(node)

    def visit_BoolOp(self, node: ast.BoolOp) -> None:
        self.cyclomatic += max(0, len(node.values) - 1)
        self.generic_visit(node)

    def visit_comprehension(self, node: ast.comprehension) -> None:
        self.cyclomatic += 1 + len(node.ifs)
        self.generic_visit(node)

    def visit_Match(self, node: ast.Match) -> None:
        self.cyclomatic += max(0, len(node.cases) - 1)
        self._visit_nested(node)

    def generic_visit(self, node: ast.AST) -> None:
        if isinstance(node, _BRANCH_NODES):
            self.cyclomatic += 1
        if isinstance(node, _NESTABLE_NODES):
            self._visit_nested(node)
        else:
            super().generic_visit(node)

    def _visit_nested(self, node: ast.AST) -> None:
        self._depth += 1
        if self._depth > self.max_nesting:
            self.max_nesting = self._depth
        super().generic_visit(node)
        self._depth -= 1


def analyze_file_complexity(path: str, content: bytes | None) -> FileComplexity:
    """Compute structural complexity metrics for a file from its raw bytes."""
    language = detect_language(path)
    if content is None:
        return FileComplexity(
            path=path,
            language=language,
            total_lines=0,
            sloc=0,
            cyclomatic=None,
            max_nesting=0,
            mean_indent=0.0,
            indent_std=0.0,
            function_count=0,
            class_count=0,
            is_binary=False,
            complexity_score=0.0,
        )

    if is_binary_bytes(content):
        return FileComplexity(
            path=path,
            language="Binary",
            total_lines=0,
            sloc=0,
            cyclomatic=None,
            max_nesting=0,
            mean_indent=0.0,
            indent_std=0.0,
            function_count=0,
            class_count=0,
            is_binary=True,
            complexity_score=0.0,
        )

    text = content.decode("utf-8", errors="replace")
    lines = text.splitlines()
    total_lines = len(lines)
    sloc, mean_indent, indent_std, indent_levels = _indentation_stats(lines)

    cyclomatic: int | None = None
    max_nesting = indent_levels
    function_count = 0
    class_count = 0

    if language == "Python":
        # Count non-empty, non-comment Python lines for cleaner SLOC.
        py_sloc = sum(
            1 for ln in lines if ln.strip() and not ln.lstrip().startswith("#")
        )
        sloc = py_sloc
        try:
            tree = ast.parse(text)
            visitor = _PythonAstMetrics()
            visitor.visit(tree)
            cyclomatic = visitor.cyclomatic
            max_nesting = visitor.max_nesting
            function_count = visitor.function_count
            class_count = visitor.class_count
        except SyntaxError:
            cyclomatic = None

    # Composite raw complexity score combining size, branching/indentation, and nesting.
    size_term = math.log1p(sloc) * 4.5
    indent_term = (mean_indent * 0.6) + (indent_std * 1.1)
    nesting_term = max_nesting * 2.2
    branch_term = math.log1p(cyclomatic) * 6.0 if cyclomatic is not None else 0.0
    score = round(size_term + indent_term + nesting_term + branch_term, 2)

    return FileComplexity(
        path=path,
        language=language,
        total_lines=total_lines,
        sloc=sloc,
        cyclomatic=cyclomatic,
        max_nesting=max_nesting,
        mean_indent=mean_indent,
        indent_std=indent_std,
        function_count=function_count,
        class_count=class_count,
        is_binary=False,
        complexity_score=score,
    )
