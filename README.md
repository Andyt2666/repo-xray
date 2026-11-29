# repo-xray

**Zero-dependency Git repository forensics toolkit: code hotspots, temporal change coupling, bus-factor ownership, and commit hygiene.**

零外部运行时依赖的 Git 仓库工程取证与架构体检工具：结合提交演化历史与静态代码复杂度，自动识别高风险代码热点、隐性协同变更耦合、知识孤岛（Bus Factor）以及提交规范健康度。

---

## 项目动机与核心特性 | Motivation & Key Features

静态分析工具只能看到代码“现在的样子”，却看不到代码“是如何演化到现在的”。借鉴 *Your Code as a Crime Scene* 的演化取证思想，`repo-xray` 仅依赖 Python 标准库与系统 `git` 命令即可在数秒内对任意本地 Git 仓库完成多维度扫描：

1. **代码热点检测 (Code Hotspots: Churn × Complexity)**
   - 结合文件的**演化变更频率/改动行数 (Churn)** 与**静态结构复杂度 (Complexity)** 计算 `0–100` 风险评分，精准定位“既复杂又频繁修改”的维护高危文件。
   - **Python 文件**：使用内置 `ast` 计算精确的 McCabe 圈复杂度、最大代码块嵌套深度、函数/类数量与有效代码行 (SLOC)。
   - **多语言通用文件**：对 JS/TS/Go/Rust/C++/Java/Markdown 等语言基于缩进均值、缩进标准差与 SLOC 计算结构复杂度，并自动识别跳过二进制文件。
2. **时间耦合挖掘 (Temporal Change Coupling)**
   - 统计非批量提交中经常在同一 commit 一起修改的文件对，计算 **Jaccard 耦合度**、**单向置信度 (`A->B`, `B->A`)**、**Support** 与 **Lift**。
   - 自动过滤超过阈值（默认 30 个文件）的格式化/重构批量提交，暴露 `import` 依赖图之外的“隐性逻辑耦合”。
3. **知识归属与巴士因子 (Ownership & Bus Factor)**
   - 统计作者提交分布与活跃状态（默认最近 90 天窗口），计算仓库级、模块级（一级目录）和文件级的 **Bus Factor（至少需要多少名核心开发者才能覆盖 ≥ 50% 提交）** 与 **HHI（赫芬达尔-赫希曼集中度指数）**。
   - 自动标记高风险**知识孤岛文件 (Knowledge Silos)**。
4. **提交规范与节奏体检 (Commit Hygiene & Cadence)**
   - 检测 Conventional Commits 规范符合率、平均/中位数提交规模、超大提交告警，以及按星期/小时/月份的提交节奏分布。
5. **高性能原生 Git 解析**
   - 使用 `git log -M -z --numstat` 精确解析含空格/特殊字符路径与文件重命名历史（自动跨重命名串联演化记录）。
   - 使用单次 `git cat-file --batch` 批量读取目标修订版文件内容，避免逐文件启动子进程的性能瓶颈。
6. **多格式报告与 CI 质量门禁**
   - 支持 **Terminal**（带可选 ANSI 色彩）、**JSON**、**Markdown** 和**单文件离线交互式 HTML 仪表盘**（内置 SVG 热点散点图、星期活跃柱状图、实时表格过滤）。
   - 支持 `--fail-on-hotspot` 与 `--min-bus-factor` CI 门禁阈值（触发时返回退出码 `2`）。

---

## 目录结构 | Project Structure

```text
repo-xray/
├── pyproject.toml               # 包配置与 CLI 入口声明 (repo-xray)
├── environment.yml              # Conda 环境定义 (Python 3.13 + pytest)
├── LICENSE                      # MIT License
├── README.md
├── .gitignore
├── src/
│   └── repo_xray/
│       ├── __init__.py          # 公开 API 导出
│       ├── __main__.py          # 支持 python -m repo_xray
│       ├── models.py            # 数据结构定义 (Dataclasses)
│       ├── git_parser.py        # Git 日志解析、重命名追踪与 cat-file --batch 批量读取
│       ├── complexity.py        # Python AST 圈复杂度与通用缩进复杂度引擎
│       ├── analyzer.py          # 热点、耦合、Bus Factor、提交卫生核心算法
│       ├── reporters.py         # Terminal / JSON / Markdown / HTML+SVG 渲染器
│       └── cli.py               # 命令行参数解析与 CI 门禁检查
└── tests/
    ├── conftest.py              # 临时真实 Git 仓库构造 Fixture
    ├── test_git_parser.py       # Git 解析、重命名与批量读取测试
    ├── test_complexity.py       # AST 与多语言复杂度测试
    ├── test_analyzer.py         # 热点、耦合、Bus Factor 与批量提交过滤测试
    ├── test_reporters.py        # 多格式渲染与 HTML XSS 转义测试
    └── test_cli.py              # 端到端 CLI 与门禁退出码测试
```

---

## 安装与快速开始 | Installation & Quick Start

### 方式一：使用 Conda 环境（推荐）

```bash
git clone https://github.com/Andyt2666/repo-xray.git
cd repo-xray

conda env create -f environment.yml
conda activate repo-xray
```

> 若仅使用现有 Python 3.10+ 环境（无需任何第三方运行时依赖）：
> ```bash
> pip install -e .
> ```

### 快速体验 | Quick Start

```bash
# 1. 扫描当前 Git 仓库并在终端输出全量体检报告
repo-xray .

# 2. 导出单文件交互式 HTML + SVG 报告
repo-xray /path/to/your-repo --format html --out xray-report.html

# 3. 导出 Markdown 报告（适合 PR / CI Summary）
repo-xray /path/to/your-repo --format markdown --top 10 --out xray-report.md

# 4. 导出完整 JSON 数据
repo-xray /path/to/your-repo --format json --out xray-report.json
```

---

## 常用命令行参数与示例 | CLI Usage Examples

```bash
# 仅分析最近 90 天历史，且只显示热点与时间耦合板块
repo-xray . --since "90 days ago" --sections hotspots,coupling

# 调整时间耦合阈值：至少共同修改 3 次且 Jaccard 耦合度 >= 0.45
repo-xray . --min-shared 3 --min-coupling 0.45

# 额外排除自定义路径 glob
repo-xray . --exclude "docs/*" --exclude "*.csv"

# 在 CI 中作为质量门禁：出现 >= 85 分热点或仓库 Bus Factor < 2 时失败退出 (exit code 2)
repo-xray . --fail-on-hotspot 85 --min-bus-factor 2
```

### 作为 Python 库调用 | Python API

```python
from repo_xray import AnalysisConfig, analyze_repository
from repo_xray.reporters import render_markdown

report = analyze_repository(
    AnalysisConfig(
        repo_path=".",
        since="180 days ago",
        min_shared_commits=2,
        min_coupling=0.35,
    )
)

print(f"Commits: {report.commit_count}, Bus Factor: {report.ownership.repo_bus_factor}")
for hotspot in report.hotspots[:5]:
    print(hotspot.path, hotspot.hotspot_score, hotspot.risk_level)

md_text = render_markdown(report, top_n=10)
```

---

## 核心算法说明 | Methodology

- **热点评分 (Hotspot Score)**：
  - 演化活跃度归一化：$\text{churn\_norm} = 0.6 \cdot \frac{\text{commits}}{\max(\text{commits})} + 0.4 \cdot \frac{\ln(1 + \text{churn})}{\max(\ln(1 + \text{churn}))}$
  - 几何平均合成：$\text{hotspot\_score} = 100 \times \sqrt{\text{churn\_norm} \times \text{complexity\_norm}}$
  - 分级：`critical` ($\ge 70$)、`high` ($\ge 45$)、`medium` ($\ge 20$)、`low` ($< 20$)
- **时间耦合 (Temporal Coupling)**：
  - $\text{Jaccard}(A, B) = \frac{|C_A \cap C_B|}{|C_A \cup C_B|}$，$\text{Confidence}(A \to B) = \frac{|C_A \cap C_B|}{|C_A|}$，$\text{Lift} = \frac{P(A \cap B)}{P(A)P(B)}$
- **巴士因子与集中度 (Bus Factor & HHI)**：
  - 将作者按提交占比降序排列，覆盖率达到 $50\%$ 所需的最少作者数即为 Bus Factor；$\text{HHI} = \sum_i p_i^2 \in (0, 1]$。

---

## 运行测试 | Running Tests

确保当前环境已安装 `pytest`：

```bash
python -m pytest -v
```

测试套件会使用 `tmp_path` 动态构造真实的临时 Git 仓库（包含多次提交、重命名、二进制文件、多作者协作与不同时间段提交），对解析器、复杂度计算、分析引擎、多格式渲染与 CLI 退出码进行完整验证。

---

## 开源协议 | License

本项目基于 [MIT License](LICENSE) 开源，版权所有 © 2026 Andyt2666。
