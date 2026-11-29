"""Tests for static complexity analysis."""

from __future__ import annotations

from repo_xray.complexity import analyze_file_complexity, detect_language


def test_detect_language() -> None:
    assert detect_language("src/main.py") == "Python"
    assert detect_language("web/app.tsx") == "TypeScript"
    assert detect_language("Dockerfile") == "Dockerfile"
    assert detect_language("notes.unknown") == "Text"


def test_python_ast_complexity_metrics() -> None:
    code = (
        "class Engine:\n"
        "    def evaluate(self, items, flag):\n"
        "        total = 0\n"
        "        for x in items:\n"
        "            if x > 0 and flag:\n"
        "                total += x\n"
        "            elif x < 0:\n"
        "                total -= 1\n"
        "        return total\n"
    ).encode("utf-8")

    metrics = analyze_file_complexity("engine.py", code)
    assert metrics.language == "Python"
    assert metrics.is_binary is False
    assert metrics.class_count == 1
    assert metrics.function_count == 1
    # Base 1 + For(1) + If(1) + BoolOp(1) + Elif(1) = 5
    assert metrics.cyclomatic == 5
    assert metrics.max_nesting >= 4
    assert metrics.complexity_score > 15.0


def test_python_syntax_error_falls_back_gracefully() -> None:
    broken = b"def broken(:\n    if True:\n        pass\n"
    metrics = analyze_file_complexity("broken.py", broken)
    assert metrics.language == "Python"
    assert metrics.cyclomatic is None
    assert metrics.sloc == 3
    assert metrics.complexity_score > 0.0


def test_binary_and_generic_files() -> None:
    bin_metrics = analyze_file_complexity("blob.dat", b"\x89PNG\r\n\x1a\n\x00\x00")
    assert bin_metrics.is_binary is True
    assert bin_metrics.complexity_score == 0.0

    js_code = (
        "function sum(arr) {\n"
        "  let s = 0;\n"
        "  for (const x of arr) {\n"
        "    if (x > 0) {\n"
        "      s += x;\n"
        "    }\n"
        "  }\n"
        "  return s;\n"
        "}\n"
    ).encode("utf-8")
    js_metrics = analyze_file_complexity("sum.js", js_code)
    assert js_metrics.language == "JavaScript"
    assert js_metrics.cyclomatic is None
    assert js_metrics.sloc == 9
    assert js_metrics.mean_indent > 0
    assert js_metrics.complexity_score > 10.0
