"""Report formatters: Terminal, JSON, Markdown, and self-contained HTML+SVG."""

from __future__ import annotations

from html import escape
import json
from typing import Iterable

from repo_xray.models import FileHotspot, RepoReport

_ALL_SECTIONS = ("hotspots", "coupling", "ownership", "hygiene")


def _ansi(text: str, code: str, enabled: bool) -> str:
    if not enabled:
        return text
    return f"\033[{code}m{text}\033[0m"


def _risk_badge(level: str, color: bool) -> str:
    palette = {
        "critical": "1;31",
        "high": "33",
        "medium": "36",
        "low": "32",
    }
    return _ansi(level.upper(), palette.get(level, "0"), color)


def _truncate(text: str, width: int) -> str:
    if len(text) <= width:
        return text
    if width <= 3:
        return text[:width]
    return "..." + text[-(width - 3) :]


def render_terminal(
    report: RepoReport,
    *,
    top_n: int = 15,
    color: bool = True,
    sections: Iterable[str] | None = None,
) -> str:
    """Render a human-readable terminal report with optional ANSI colors."""
    active = set(sections) if sections else set(_ALL_SECTIONS)
    lines: list[str] = []

    title = f"REPO-XRAY FORENSICS REPORT :: {report.repository_name}"
    lines.append(_ansi("=" * len(title), "1;34", color))
    lines.append(_ansi(title, "1;36", color))
    lines.append(_ansi("=" * len(title), "1;34", color))

    earliest = (report.date_range.get("earliest") or "-")[:10]
    latest = (report.date_range.get("latest") or "-")[:10]
    lines.append(
        f"Revision: {report.revision}  |  Commits: {report.commit_count}  |  "
        f"Files: {report.analyzed_files_count}  |  Range: {earliest} .. {latest}"
    )
    lines.append(
        f"Bus Factor: {report.ownership.repo_bus_factor}  |  "
        f"Contributors: {report.ownership.total_contributors} "
        f"({report.ownership.active_contributors} active)  |  "
        f"Knowledge Silos: {report.ownership.silo_files_count}  |  "
        f"Conventional: {report.hygiene.conventional_rate * 100:.1f}%"
    )
    lines.append("")

    if report.commit_count == 0:
        lines.append("No commits found in the specified revision/filter window.")
        return "\n".join(lines)

    if "hotspots" in active:
        lines.append(_ansi("[1] CODE HOTSPOTS (Churn x Complexity)", "1;37", color))
        if not report.hotspots:
            lines.append("  No modified files matched the filters.")
        else:
            header = (
                f"  {'Score':>6}  {'Risk':<8}  {'Commits':>7}  {'Churn':>7}  "
                f"{'SLOC':>6}  {'Cmplx':>6}  Path"
            )
            lines.append(_ansi(header, "2", color))
            for h in report.hotspots[:top_n]:
                risk_txt = _risk_badge(h.risk_level, color)
                pad_extra = len(risk_txt) - len(h.risk_level.upper())
                lines.append(
                    f"  {h.hotspot_score:>6.1f}  {risk_txt:<{8 + pad_extra}}  "
                    f"{h.commits:>7}  {h.total_churn:>7}  {h.sloc:>6}  "
                    f"{h.complexity_score:>6.1f}  {_truncate(h.path, 58)}"
                )
        lines.append("")

    if "coupling" in active:
        lines.append(_ansi("[2] TEMPORAL COUPLING (Co-Change Pairs)", "1;37", color))
        if not report.coupling:
            lines.append("  No file pairs met the coupling thresholds.")
        else:
            header = (
                f"  {'Jaccard':>7}  {'Shared':>6}  {'A->B':>6}  {'B->A':>6}  "
                f"{'Lift':>5}  File Pair"
            )
            lines.append(_ansi(header, "2", color))
            for pair in report.coupling[:top_n]:
                lines.append(
                    f"  {pair.jaccard_coupling * 100:>6.1f}%  {pair.shared_commits:>6}  "
                    f"{pair.confidence_a_to_b * 100:>5.0f}%  "
                    f"{pair.confidence_b_to_a * 100:>5.0f}%  "
                    f"{pair.lift:>5.2f}  "
                    f"{_truncate(pair.file_a, 34)} <-> {_truncate(pair.file_b, 34)}"
                )
        lines.append("")

    if "ownership" in active:
        lines.append(_ansi("[3] OWNERSHIP & BUS FACTOR", "1;37", color))
        if report.ownership.contributors:
            lines.append("  Top Contributors:")
            for c in report.ownership.contributors[: min(top_n, 8)]:
                status = "active" if c.is_active else "dormant"
                lines.append(
                    f"    - {c.author:<32} {c.commits:>4} commits "
                    f"({c.commit_share * 100:>5.1f}%) | {c.files_touched:>3} files | {status}"
                )
        if report.ownership.modules:
            lines.append("  Module Bus Factor:")
            for m in report.ownership.modules[: min(top_n, 8)]:
                lines.append(
                    f"    - {m.module:<20} BF={m.bus_factor:<2} HHI={m.hhi:.2f}  "
                    f"primary={m.primary_author} ({m.primary_share * 100:.0f}%)"
                )
        silos = [f for f in report.ownership.file_ownership if f.is_knowledge_silo]
        if silos:
            lines.append(f"  Knowledge Silo Files ({len(silos)} total):")
            for fo in silos[: min(top_n, 8)]:
                lines.append(
                    f"    ! {fo.path} ({fo.total_commits} commits, "
                    f"{fo.primary_share * 100:.0f}% by {fo.primary_author})"
                )
        lines.append("")

    if "hygiene" in active:
        lines.append(_ansi("[4] COMMIT HYGIENE & ALERTS", "1;37", color))
        hyg = report.hygiene
        lines.append(
            f"  Avg/Median files per commit: {hyg.avg_files_per_commit:.2f} / "
            f"{hyg.median_files_per_commit:.1f}  |  "
            f"Avg/Median churn: {hyg.avg_churn_per_commit:.1f} / "
            f"{hyg.median_churn_per_commit:.1f}"
        )
        lines.append(
            f"  Large commits: {hyg.large_commits_count}  |  "
            f"Weekend rate: {hyg.weekend_commit_rate * 100:.1f}%  |  "
            f"Late-night rate: {hyg.late_night_commit_rate * 100:.1f}%"
        )
        wd_summary = "  Weekday cadence: " + "  ".join(
            f"{day}:{cnt}" for day, cnt in hyg.commits_by_weekday.items()
        )
        lines.append(wd_summary)
        if report.alerts:
            lines.append("  Alerts:")
            for alert in report.alerts:
                sev = _ansi(alert.severity.upper(), "1;31" if alert.severity == "high" else "33", color)
                lines.append(f"    [{sev}] ({alert.category}) {alert.target}: {alert.message}")
        else:
            lines.append("  Alerts: none.")
        lines.append("")

    return "\n".join(lines)


def render_json(report: RepoReport) -> str:
    """Serialize the RepoReport as formatted JSON."""
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False)


def render_markdown(report: RepoReport, *, top_n: int = 15) -> str:
    """Render a GitHub-flavored Markdown forensics summary."""
    earliest = (report.date_range.get("earliest") or "-")[:10]
    latest = (report.date_range.get("latest") or "-")[:10]

    out: list[str] = [
        f"# repo-xray Report: `{report.repository_name}`",
        "",
        f"- **Revision**: `{report.revision}`",
        f"- **Commits Analyzed**: {report.commit_count} ({earliest} to {latest})",
        f"- **Files Analyzed**: {report.analyzed_files_count}",
        f"- **Repository Bus Factor**: {report.ownership.repo_bus_factor} "
        f"({report.ownership.active_contributors}/{report.ownership.total_contributors} active contributors)",
        f"- **Knowledge Silo Files**: {report.ownership.silo_files_count}",
        f"- **Conventional Commits**: {report.hygiene.conventional_rate * 100:.1f}%",
        "",
        "## Top Hotspots (Churn x Complexity)",
        "",
    ]

    if report.hotspots:
        out.extend(
            [
                "| Score | Risk | Commits | Churn | SLOC | Complexity | File |",
                "| ---: | :--- | ---: | ---: | ---: | ---: | :--- |",
            ]
        )
        for h in report.hotspots[:top_n]:
            out.append(
                f"| {h.hotspot_score:.1f} | {h.risk_level} | {h.commits} | "
                f"{h.total_churn} | {h.sloc} | {h.complexity_score:.1f} | `{h.path}` |"
            )
    else:
        out.append("_No hotspot files found._")

    out.extend(["", "## Temporal Coupling", ""])
    if report.coupling:
        out.extend(
            [
                "| Jaccard | Shared | A -> B | B -> A | Lift | File A | File B |",
                "| ---: | ---: | ---: | ---: | ---: | :--- | :--- |",
            ]
        )
        for p in report.coupling[:top_n]:
            out.append(
                f"| {p.jaccard_coupling * 100:.1f}% | {p.shared_commits} | "
                f"{p.confidence_a_to_b * 100:.0f}% | {p.confidence_b_to_a * 100:.0f}% | "
                f"{p.lift:.2f} | `{p.file_a}` | `{p.file_b}` |"
            )
    else:
        out.append("_No coupled file pairs met thresholds._")

    out.extend(["", "## Module Ownership & Bus Factor", ""])
    if report.ownership.modules:
        out.extend(
            [
                "| Module | Files | Touches | Bus Factor | HHI | Primary Owner |",
                "| :--- | ---: | ---: | ---: | ---: | :--- |",
            ]
        )
        for m in report.ownership.modules[:top_n]:
            out.append(
                f"| `{m.module}` | {m.files_count} | {m.total_commits} | "
                f"{m.bus_factor} | {m.hhi:.2f} | {m.primary_author} ({m.primary_share * 100:.0f}%) |"
            )
    else:
        out.append("_No module ownership data available._")

    out.extend(["", "## Alerts", ""])
    if report.alerts:
        for a in report.alerts:
            out.append(f"- **[{a.severity.upper()}] `{a.category}`** (`{a.target}`): {a.message}")
    else:
        out.append("- No risk alerts triggered.")

    return "\n".join(out) + "\n"


def _build_hotspot_svg(hotspots: list[FileHotspot]) -> str:
    """Build an inline SVG scatter plot of Commits (X) vs Complexity (Y)."""
    width, height = 640, 320
    pad_l, pad_r, pad_t, pad_b = 58, 24, 24, 44
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    if not hotspots:
        return (
            f'<svg viewBox="0 0 {width} {height}" class="chart-svg">'
            '<text x="50%" y="50%" text-anchor="middle" fill="#8b949e" font-size="13">'
            "No hotspot data available</text></svg>"
        )

    max_commits = max(h.commits for h in hotspots) or 1
    max_cmplx = max(h.complexity_score for h in hotspots) or 1.0
    max_churn = max(h.total_churn for h in hotspots) or 1

    risk_colors = {
        "critical": "#ef4444",
        "high": "#f59e0b",
        "medium": "#06b6d4",
        "low": "#10b981",
    }

    parts = [
        f'<svg viewBox="0 0 {width} {height}" class="chart-svg" role="img" '
        'aria-label="Hotspot scatter plot: commits vs complexity">',
        f'<rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}" '
        'fill="#0f172a" stroke="#1e293b" rx="6"/>',
        # Quadrant dividers at 50%
        f'<line x1="{pad_l + plot_w * 0.5:.1f}" y1="{pad_t}" '
        f'x2="{pad_l + plot_w * 0.5:.1f}" y2="{pad_t + plot_h}" '
        'stroke="#334155" stroke-dasharray="4 4"/>',
        f'<line x1="{pad_l}" y1="{pad_t + plot_h * 0.5:.1f}" '
        f'x2="{pad_l + plot_w}" y2="{pad_t + plot_h * 0.5:.1f}" '
        'stroke="#334155" stroke-dasharray="4 4"/>',
        f'<text x="{pad_l + plot_w - 6}" y="{pad_t + 16}" text-anchor="end" '
        'fill="#f87171" font-size="10" font-weight="600">HIGH RISK QUADRANT</text>',
        f'<text x="{pad_l + plot_w / 2:.1f}" y="{height - 10}" text-anchor="middle" '
        'fill="#94a3b8" font-size="11">Commit Frequency (revisions)</text>',
        f'<text x="16" y="{pad_t + plot_h / 2:.1f}" text-anchor="middle" '
        f'transform="rotate(-90 16 {pad_t + plot_h / 2:.1f})" '
        'fill="#94a3b8" font-size="11">Complexity Score</text>',
    ]

    for h in reversed(hotspots[:60]):
        x = pad_l + (h.commits / max_commits) * (plot_w - 20) + 10
        y = pad_t + plot_h - ((h.complexity_score / max_cmplx) * (plot_h - 20) + 10)
        r = 4.5 + 9.5 * (h.total_churn / max_churn) ** 0.5
        fill = risk_colors.get(h.risk_level, "#38bdf8")
        tip = escape(
            f"{h.path} | score={h.hotspot_score} | commits={h.commits} | "
            f"churn={h.total_churn} | complexity={h.complexity_score}"
        )
        parts.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{fill}" '
            'fill-opacity="0.78" stroke="#0f172a" stroke-width="1.2">'
            f"<title>{tip}</title></circle>"
        )

    parts.append("</svg>")
    return "".join(parts)


def _build_weekday_svg(weekday_counts: dict[str, int]) -> str:
    """Build an inline SVG bar chart for weekday commit distribution."""
    width, height = 420, 220
    pad_l, pad_r, pad_t, pad_b = 36, 16, 20, 34
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b
    items = list(weekday_counts.items())
    max_val = max((v for _, v in items), default=1) or 1
    bar_slot = plot_w / max(len(items), 1)
    bar_w = bar_slot * 0.62

    parts = [
        f'<svg viewBox="0 0 {width} {height}" class="chart-svg" role="img" '
        'aria-label="Commits by weekday">',
        f'<rect x="{pad_l}" y="{pad_t}" width="{plot_w}" height="{plot_h}" '
        'fill="#0f172a" stroke="#1e293b" rx="6"/>',
    ]
    for idx, (day, val) in enumerate(items):
        bh = (val / max_val) * (plot_h - 20)
        bx = pad_l + idx * bar_slot + (bar_slot - bar_w) / 2
        by = pad_t + plot_h - bh
        color = "#38bdf8" if idx < 5 else "#a78bfa"
        parts.append(
            f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" '
            f'fill="{color}" rx="3"><title>{escape(day)}: {val} commits</title></rect>'
        )
        parts.append(
            f'<text x="{bx + bar_w / 2:.1f}" y="{height - 12}" text-anchor="middle" '
            f'fill="#94a3b8" font-size="11">{escape(day)}</text>'
        )
        if val > 0:
            parts.append(
                f'<text x="{bx + bar_w / 2:.1f}" y="{max(pad_t + 12, by - 4):.1f}" '
                f'text-anchor="middle" fill="#e2e8f0" font-size="10">{val}</text>'
            )
    parts.append("</svg>")
    return "".join(parts)


def render_html(report: RepoReport, *, top_n: int = 25) -> str:
    """Render a self-contained interactive HTML+SVG forensics dashboard."""
    hotspot_svg = _build_hotspot_svg(report.hotspots)
    weekday_svg = _build_weekday_svg(report.hygiene.commits_by_weekday)

    hotspot_rows = []
    for h in report.hotspots[:top_n]:
        hotspot_rows.append(
            "<tr>"
            f'<td><span class="badge badge-{escape(h.risk_level)}">{h.hotspot_score:.1f}</span></td>'
            f"<td>{escape(h.risk_level)}</td>"
            f"<td class=\"num\">{h.commits}</td>"
            f"<td class=\"num\">{h.total_churn}</td>"
            f"<td class=\"num\">{h.sloc}</td>"
            f"<td class=\"num\">{h.complexity_score:.1f}</td>"
            f"<td><code>{escape(h.path)}</code></td>"
            "</tr>"
        )

    coupling_rows = []
    for p in report.coupling[:top_n]:
        coupling_rows.append(
            "<tr>"
            f"<td class=\"num\">{p.jaccard_coupling * 100:.1f}%</td>"
            f"<td class=\"num\">{p.shared_commits}</td>"
            f"<td class=\"num\">{p.confidence_a_to_b * 100:.0f}% / {p.confidence_b_to_a * 100:.0f}%</td>"
            f"<td class=\"num\">{p.lift:.2f}</td>"
            f"<td><code>{escape(p.file_a)}</code></td>"
            f"<td><code>{escape(p.file_b)}</code></td>"
            "</tr>"
        )

    contributor_rows = []
    for c in report.ownership.contributors[:top_n]:
        status = "active" if c.is_active else "dormant"
        contributor_rows.append(
            "<tr>"
            f"<td>{escape(c.author)}</td>"
            f"<td class=\"num\">{c.commits}</td>"
            f"<td class=\"num\">{c.commit_share * 100:.1f}%</td>"
            f"<td class=\"num\">{c.files_touched}</td>"
            f"<td class=\"num\">+{c.lines_added} / -{c.lines_deleted}</td>"
            f"<td>{status}</td>"
            "</tr>"
        )

    module_rows = []
    for m in report.ownership.modules[:top_n]:
        module_rows.append(
            "<tr>"
            f"<td><code>{escape(m.module)}</code></td>"
            f"<td class=\"num\">{m.files_count}</td>"
            f"<td class=\"num\">{m.total_commits}</td>"
            f"<td class=\"num\">{m.bus_factor}</td>"
            f"<td class=\"num\">{m.hhi:.2f}</td>"
            f"<td>{escape(m.primary_author)} ({m.primary_share * 100:.0f}%)</td>"
            "</tr>"
        )

    alert_items = "".join(
        f'<li class="alert-item alert-{escape(a.severity)}">'
        f"<strong>[{escape(a.severity.upper())}] {escape(a.category)}</strong> "
        f"<code>{escape(a.target)}</code>: {escape(a.message)}</li>"
        for a in report.alerts
    ) or '<li class="muted">No risk alerts triggered.</li>'

    earliest = escape((report.date_range.get("earliest") or "-")[:10])
    latest = escape((report.date_range.get("latest") or "-")[:10])
    repo_name = escape(report.repository_name)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>repo-xray :: {repo_name}</title>
<style>
  :root {{
    --bg: #020617; --panel: #0f172a; --border: #1e293b;
    --text: #e2e8f0; --muted: #94a3b8; --accent: #38bdf8;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 24px; background: var(--bg); color: var(--text);
    font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif;
    line-height: 1.5;
  }}
  .container {{ max-width: 1200px; margin: 0 auto; }}
  header {{ margin-bottom: 24px; border-bottom: 1px solid var(--border); padding-bottom: 16px; }}
  h1 {{ margin: 0 0 6px; font-size: 1.65rem; color: #f8fafc; }}
  .subtitle {{ color: var(--muted); font-size: 0.92rem; }}
  .kpi-grid {{
    display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
    gap: 14px; margin-bottom: 24px;
  }}
  .kpi {{
    background: var(--panel); border: 1px solid var(--border); border-radius: 10px;
    padding: 14px 16px;
  }}
  .kpi-label {{ color: var(--muted); font-size: 0.78rem; text-transform: uppercase; letter-spacing: .04em; }}
  .kpi-value {{ font-size: 1.5rem; font-weight: 700; margin-top: 4px; color: #f8fafc; }}
  .grid-2 {{ display: grid; grid-template-columns: 1.4fr 1fr; gap: 18px; margin-bottom: 22px; }}
  @media (max-width: 900px) {{ .grid-2 {{ grid-template-columns: 1fr; }} }}
  .card {{
    background: var(--panel); border: 1px solid var(--border); border-radius: 10px;
    padding: 18px; margin-bottom: 20px; overflow-x: auto;
  }}
  .card h2 {{ margin: 0 0 12px; font-size: 1.08rem; color: #f8fafc; }}
  .chart-svg {{ width: 100%; height: auto; display: block; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
  th, td {{ padding: 8px 10px; border-bottom: 1px solid var(--border); text-align: left; }}
  th {{ color: var(--muted); font-weight: 600; font-size: 0.8rem; text-transform: uppercase; }}
  td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
  code {{ font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 0.84em; color: #cbd5e1; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-weight: 700; font-size: 0.78rem; }}
  .badge-critical {{ background: #450a0a; color: #fca5a5; }}
  .badge-high {{ background: #451a03; color: #fcd34d; }}
  .badge-medium {{ background: #083344; color: #67e8f9; }}
  .badge-low {{ background: #064e3b; color: #6ee7b7; }}
  .filter-input {{
    width: 100%; max-width: 340px; padding: 7px 10px; margin-bottom: 12px;
    border-radius: 6px; border: 1px solid #334155; background: #020617; color: var(--text);
  }}
  .alert-list {{ list-style: none; padding: 0; margin: 0; display: grid; gap: 8px; }}
  .alert-item {{ padding: 10px 12px; border-radius: 8px; border: 1px solid var(--border); background: #020617; font-size: 0.9rem; }}
  .alert-high {{ border-left: 4px solid #ef4444; }}
  .alert-medium {{ border-left: 4px solid #f59e0b; }}
  .alert-low {{ border-left: 4px solid #38bdf8; }}
  .muted {{ color: var(--muted); }}
</style>
</head>
<body>
<div class="container">
  <header>
    <h1>repo-xray Forensics: <code>{repo_name}</code></h1>
    <div class="subtitle">Revision <code>{escape(report.revision)}</code> &middot; Window {earliest} to {latest} &middot; Generated {escape(report.generated_at[:19])}Z</div>
  </header>

  <section class="kpi-grid">
    <div class="kpi"><div class="kpi-label">Commits</div><div class="kpi-value">{report.commit_count}</div></div>
    <div class="kpi"><div class="kpi-label">Files Analyzed</div><div class="kpi-value">{report.analyzed_files_count}</div></div>
    <div class="kpi"><div class="kpi-label">Repo Bus Factor</div><div class="kpi-value">{report.ownership.repo_bus_factor}</div></div>
    <div class="kpi"><div class="kpi-label">Contributors</div><div class="kpi-value">{report.ownership.active_contributors}/{report.ownership.total_contributors}</div></div>
    <div class="kpi"><div class="kpi-label">Knowledge Silos</div><div class="kpi-value">{report.ownership.silo_files_count}</div></div>
    <div class="kpi"><div class="kpi-label">Conventional Rate</div><div class="kpi-value">{report.hygiene.conventional_rate * 100:.0f}%</div></div>
  </section>

  <section class="grid-2">
    <div class="card">
      <h2>Hotspot Landscape (Commits vs Complexity)</h2>
      {hotspot_svg}
    </div>
    <div class="card">
      <h2>Weekday Commit Cadence</h2>
      {weekday_svg}
    </div>
  </section>

  <section class="card">
    <h2>Code Hotspots</h2>
    <input type="search" id="hotspotFilter" class="filter-input" placeholder="Filter hotspots by path or risk..." oninput="filterTable('hotspotFilter', 'hotspotTable')" />
    <table id="hotspotTable">
      <thead><tr><th>Score</th><th>Risk</th><th class="num">Commits</th><th class="num">Churn</th><th class="num">SLOC</th><th class="num">Complexity</th><th>File</th></tr></thead>
      <tbody>{''.join(hotspot_rows) or '<tr><td colspan="7" class="muted">No hotspot data.</td></tr>'}</tbody>
    </table>
  </section>

  <section class="card">
    <h2>Temporal Change Coupling</h2>
    <table>
      <thead><tr><th class="num">Jaccard</th><th class="num">Shared</th><th class="num">A-&gt;B / B-&gt;A</th><th class="num">Lift</th><th>File A</th><th>File B</th></tr></thead>
      <tbody>{''.join(coupling_rows) or '<tr><td colspan="6" class="muted">No coupled pairs met thresholds.</td></tr>'}</tbody>
    </table>
  </section>

  <section class="card">
    <h2>Top Contributors</h2>
    <table>
      <thead><tr><th>Contributor</th><th class="num">Commits</th><th class="num">Share</th><th class="num">Files</th><th class="num">Lines (+/-)</th><th>Status</th></tr></thead>
      <tbody>{''.join(contributor_rows) or '<tr><td colspan="6" class="muted">No contributor data.</td></tr>'}</tbody>
    </table>
  </section>

  <section class="card">
    <h2>Module Ownership &amp; Bus Factor</h2>
    <table>
      <thead><tr><th>Module</th><th class="num">Files</th><th class="num">Touches</th><th class="num">Bus Factor</th><th class="num">HHI</th><th>Primary Owner</th></tr></thead>
      <tbody>{''.join(module_rows) or '<tr><td colspan="6" class="muted">No module data.</td></tr>'}</tbody>
    </table>
  </section>

  <section class="card">
    <h2>Forensics Alerts</h2>
    <ul class="alert-list">{alert_items}</ul>
  </section>
</div>
<script>
function filterTable(inputId, tableId) {{
  const query = document.getElementById(inputId).value.toLowerCase();
  const rows = document.getElementById(tableId).querySelectorAll('tbody tr');
  rows.forEach(row => {{
    row.style.display = row.textContent.toLowerCase().includes(query) ? '' : 'none';
  }});
}}
</script>
</body>
</html>
"""
