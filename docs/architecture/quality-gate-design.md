# 质量门禁架构设计（stage 2 · 实现-ready）

> 本文只做设计，不含业务代码改动。所有"新增"接口均为设计契约，当前仓库尚不存在。
> 输入：FlowPM 的 Q1–Q8 需求 + Chief 拍板的 D1–D4。

## 0. 事实基线（逐条来自本次实际读取/运行）

- `docs/architecture/overview.md:81`：「门禁不评判代码质量，只评判证据是否存在、结论是否明确」。
- `docs/decisions/0001-...md:32-33`：门禁只做确定性检查，"内容质量由 Reviewer 与人工验收负责，不假装机器能判断"。
- `checks.py:217`：`passed = all(r.passed or r.advisory for r in results)`。
- `checks.py:91-97 / 112-123 / 126-131`：design_conformance、no_unrelated_changes、static_analysis 三个检查两个分支都 `advisory=True`；`checks.py:170` 还有第四个 advisory 分支（acceptance_criteria_closed 无 criteria 时）。
- `checks.py:136`：`_section(review, "Review Result") or review[-400:]` 尾部回退。
- `checks.py:33-47`：`_section` 找不到标题返回 `""`；重复标题静默取第一段；无空段判定。
- `artifact_validator.py:16`：`HEADING_RE = ^(#{1,6})\s+(.*?)\s*$`，`##Results` 不匹配。
- `artifact_validator.py:41-44`：`normalize_heading` 只剥一级编号。只读探针实测：`normalize_heading("2.1 Results") == "1 results"`，`_section(doc_with_2.1, "2.1 Results") == ""`；`## 2.1 Results` 当前**无法命中**，Q4 验收 today 会失败。
- `config.py:143-145`：仅顶层未知键 warn；`config.py:199-208`：嵌套未知键静默写入。
- `cli.py:23-25`：EXIT_OK=0 / EXIT_FAIL=1 / EXIT_USAGE=2；`cli.py:240-279`：`cmd_gate`；`cli.py:399`：validate 把不含"未找到"的 warnings 计入 problems 并返回 1。
- `pyproject.toml:13`：`dependencies = ["PyYAML>=6.0"]`；`:16`：`dev = ["jsonschema>=4.0"]`。
- `ci.yml:14-30`：3 OS × py3.12/3.13 六矩阵，只有 validate / unittest / install dry-run。
- `curator.py:41` 与 `memory.yaml:34`：0.92。
- `grep run_gate`：`run_gate` 只被 `cli.py:257` 调用；`task_manager.transition` 不跑 checks。改 checks 不影响流转测试的 56 用例路径。
- 只读相似度探针（HashEmbedding dim=256）：标点改动 1.0000、同义单字 0.9469、扩写 0.8060、语序 0.7233、近义改写 0.6334、中英混排 -0.0833。**当前 0.92 下，FlowPM Q7 要求的「≥4 对非完全相同改写/同义/中英混合 duplicate」大概率无法成立**。
- 基线命令：`git status --short` 空、`git rev-parse --short HEAD` → `1e03d7d`；`PYTHONPATH=src python3 -m unittest discover -s tests -q` → `Ran 56 tests` / `OK`。
- 本地 ruff / mypy / coverage 未安装，版本与 CI 结果**未验证**。

## 1. 架构边界变更（R2，需 Chief 知悉）

D1–D3 把架构边界从"门禁只查证据存在"改成"门禁查机器可判定的质量 + 证据真伪"。这是 R2 级改动：改架构边界、配置结构、CLI 行为与 CI。必须同步：

- 改 `docs/architecture/overview.md:81`（边界描述）；
- 改 `README.md:87-88`（"它不评价内容质量"需限定为"不评价需人工判断的内容质量；机器可判定的 lint/type/coverage 与证据真伪由门禁拦截"）；
- **不改**已采纳的 `docs/decisions/0001`，新增 `docs/decisions/0002-quality-gate-boundary.md` 记录边界扩展与理由（ADR 只增不改）。

## 2. 改动面与文件所有权

| 文件 | 改动 | 所有者 |
|---|---|---|
| `src/chaos_flow/quality.py`（新增） | 统一工具执行器：读配置、subprocess、rc→结果、超时 | FlowDev |
| `src/chaos_flow/policy/artifact_validator.py` | 扩展 `normalize_heading`；新增结构化 `extract_section` | FlowDev |
| `src/chaos_flow/checks.py` | 6 个检查改造、report_checks、reason code | FlowDev |
| `src/chaos_flow/cli.py` | 新增 `chaos quality` 子命令；`cmd_gate` 支持 report_checks；`cmd_validate` 用统一章节检查 | FlowDev |
| `src/chaos_flow/config.py` | 嵌套未知键告警 + 近拼写 ChaosError；quality 列入 FORBIDDEN_OVERRIDES | FlowDev |
| `config/workflow.yaml` | `workflow.quality` 段；gates 改造；章节注释改"规范化后精确相等" | FlowDev |
| `pyproject.toml` | dev extra 精确锁 ruff/mypy/coverage[toml]；`[tool.coverage.*]` | FlowDev |
| `.gitignore` | 补 `.mypy_cache/`、`.coverage`、`coverage.json` | FlowDev |
| `.github/workflows/ci.yml` | 六矩阵各加 Lint / Type check / Coverage 三个 step | FlowOps + FlowDev |
| `docs/architecture/quality-gate-design.md`、ADR 0002 | 设计定稿与边界记录 | FlowArch 出稿，FlowDev 落盘 |
| `tests/test_gates_golden.py`（新增） | Q3/Q4/Q5 的 golden case 表 | FlowTest |
| `tests/test_quality_tools.py`（新增） | Q1/Q2 工具与阈值断言 | FlowTest |
| `tests/test_config_unknown_keys.py`（新增） | Q6 告警/近拼写断言 | FlowTest |
| `tests/test_memory_dedupe_golden.py`（新增） | Q7 golden set | FlowTest |

原则：一个文件一个写入者；FlowArch 只写 docs。

## 3. 工具选型与集成（Q1/Q2）

### 3.1 依赖（pyproject.toml）
- `dependencies` 保持 `["PyYAML>=6.0"]`（D1）。
- `dev` 增加三条**精确版本** `ruff==X.Y.Z`、`mypy==X.Y.Z`、`coverage[toml]==X.Y.Z`；另保留 `jsonschema>=4.0`。
- 版本号**未验证**：本地三工具未安装，由 FlowDev 实施时用 `python -m pip index versions <tool>` 取可解析版本并实跑确认，禁止凭记忆写死。
- 不引入 pytest（沿用 unittest）。
- Python 3.10 兼容：运行时**不用 `tomllib`**（3.11+ 才有），工具命令统一放 `config/workflow.yaml`（已有 PyYAML），coverage 自身读 TOML 无此问题。
- 实跑确认的版本（2026-11，pip index versions 取、临时 venv 安装验证）：`ruff==0.17.5`、`mypy==2.4.1`、`coverage[toml]==7.17.3`。

### 3.1b ruff 规则集必须显式钉死（stage 3 返工决策）
- 事实：ruff 0.17.5 即使 `--isolated` 也默认启用 **407 条规则**（近似 ALL）；默认规则集随版本漂移，本地与 CI 口径不可控。设计原文假设的是传统默认，已不成立。
- 决策：`[tool.ruff.lint] select = ["E4", "E7", "E9", "F"]` 写进 `pyproject.toml`，随仓库走。这是 ruff 长期稳定默认：
  - `E4/E7/E9` = pycodestyle 的确定性错误（import 位置、缩进、语句）；
  - `F` = Pyflakes 的真实错误（未定义名、未用导入/变量、重复参数）。
- 为何不是「为绿而弱化」：
  1. 这套规则在钉死当时仍报出 5 个 src 错误（F401×3、F841×2），已逐条真修（删死导入/死变量），未加 `noqa`、未改规则集数量刷零。
  2. 风格类规则（`I`/`UP`/`RUF`/`PL`/`SIM`/`BLE`/`PERF` 等）按 ADR 0001 的边界归人工 Reviewer 判断，门禁只拦机器可确定性判定的质量问题——与本框架「不假装机器能判断语义」一致。
  3. 规则集写进设计文档与 pyproject 双重留痕，FlowReview 可核对。
- `chaos quality lint` 内部执行 `ruff check src tests`（argv 唯一来源在 workflow.yaml），ruff 自动读本 pyproject 的 select，CI 六矩阵同口径。

### 3.2 命令单一来源（config/workflow.yaml，新增段）
```yaml
workflow:
  quality:
    tools:
      lint: { argv: ["ruff", "check", "src", "tests"], timeout: 120 }
      type: { argv: ["mypy", "src/chaos_flow"], timeout: 180 }
    coverage:
      run_argv: ["coverage", "run", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"]
      report_argv: ["coverage", "report", "-m"]
      total_floor: 60
      gate_floor: 85
      json_out: coverage.json
    evidence:
      test_command_patterns: ["unittest", "pytest", "coverage run"]
```
- `("workflow", "quality")` 加入 `config.py:FORBIDDEN_OVERRIDES`，项目层不得改写工具命令或下限（治理基线）。
- `coverage report --fail-under=<total_floor>` 由 runner 动态追加，Q2 的 unit test 断言 `total_floor >= 60`、`gate_floor >= 85` 且等于配置常量，防止下调。
- 缓存副作用：`ruff` 缓存 `.ruff_cache/` 已被忽略；`mypy` 会写 `.mypy_cache/`，加入 `.gitignore`。执行器不改源码，只写缓存与 coverage 数据文件。

### 3.3 新接口（设计契约，尚不存在）
```python
# src/chaos_flow/quality.py
@dataclass(frozen=True)
class ToolRun:
    tool: str            # "ruff" | "mypy" | "coverage"
    argv: tuple[str, ...]
    returncode: int      # 0 成功；非 0 失败；127 视为不可用
    stdout: str
    stderr: str
    available: bool      # FileNotFoundError / returncode==127 → False

def run_tool(name: str, cfg: dict, *, cwd: Path) -> ToolRun: ...
def run_coverage(cfg: dict, *, cwd: Path) -> tuple[ToolRun, ToolRun]: ...
def reason(run: ToolRun) -> str: ...   # tool_unavailable:<tool> / tool_failed:<tool>:rc=<n>
```
- 固定 `cwd = bundle.root or Path.cwd()`，超时取配置，捕获输出，无网络。
- `FileNotFoundError` → `available=False`、`returncode=127`，理由码 `tool_unavailable:<tool>`。

### 3.4 CLI 新子命令 `chaos quality`
```
chaos quality lint | type | coverage
```
- 三个子命令与 `checks.py` 调用**同一个** `quality.run_tool / run_coverage`，保证 CI 与 gate 同口径。
- 退出码：`0` 全过；`1` 工具报错/未安装/覆盖率不足/证据缺失；`2` 未知子命令或配置错误（沿用 `EXIT_USAGE`）。
- `chaos gate` 的退出码语义**不变**：0/1/2（见第 6 节）。

### 3.5 CI 六矩阵
每个矩阵在 `Unit tests` 之后新增三步，全部调用同一 CLI：
```yaml
- name: Lint
  run: chaos quality lint
- name: Type check
  run: chaos quality type
- name: Coverage
  run: chaos quality coverage
```
- `Install` 已是 `pip install -e ".[dev]"`，三工具随 dev extra 进入六个矩阵，无需改安装步。
- FlowPM Q1 验收写的是字面命令 `ruff check src tests` / `mypy src/chaos_flow`；这里由 `chaos quality` 在内部执行**完全相同的 argv**，CI step 名与输出仍可逐条核对。若 Chief 坚持 ci.yml 出现字面命令，可改为字面命令 + 一个 contract test 断言 yaml 内含配置里的 argv；二者择一，推荐前者（单一来源）。

## 4. 章节匹配语义统一（Q4）

### 4.1 新原语（在 artifact_validator.py，替换 checks._section 的重复实现）
```python
@dataclass(frozen=True)
class SectionResult:
    text: str
    code: str     # "ok" | "section_not_found" | "duplicate_section" | "empty_section"
    title: str

def extract_section(text: str, title: str, *, min_chars: int = 1) -> SectionResult: ...
```
契约：
1. 标题识别仍用 `HEADING_RE`（`##Results` 无空格 → 不是标题 → `section_not_found`）。
2. 匹配 = `normalize_heading(标题文本) == normalize_heading(title)`，**精确相等**，不是前缀匹配。
3. `normalize_heading` 扩展为剥 1..N 级数字编号，建议正则 `^\s*\(?\d+(?:\.\d+)*(?:[\.\)]\s*|\s+)`，再折叠 `[\s`*_]+` 并 lower。`2.1 Results` / `2.1.3 Results` / `(2.1) Results` 都要归一到 `results`；`3D Rendering` 不得被误剥（必须用只读单测覆盖）。
4. 同一文档 ≥2 个标题归一到同一 title → `duplicate_section`，`text=""`（宁可 FAIL 不误判）。
5. 找不到 → `section_not_found`；正文 `strip()` 长度 `< min_chars` → `empty_section`。
6. `checks._section` 保留为薄包装 `extract_section(...).text`，供不关心 reason code 的旧检查使用（兼容 56 用例）。
7. `cli.cmd_validate`（`:409-411`）从 `section.lower() not in text.lower()` 改为对每个模板调用 `extract_section`，用 `code` 判断；否则"语义统一"只在门禁成立、validate 仍放水。

### 4.2 配置与文档
- `config/workflow.yaml:91` 注释："大小写不敏感的前缀匹配" → "规范化后精确相等，容忍 1..N 级数字编号"。
- `README.md:85` 同步改为 1..N，并写明 `##Results`（无空格）不算标题。
- 理由码（写进 `CheckResult.detail`）：`section_not_found:<Title>`、`duplicate_section:<Title>`、`empty_section:<Title>`。

## 5. 检查改造（Q3/Q5）

### 5.1 advisory 去除与报告项
- `design_conformance`（`checks.py:91-97`）：去掉两个 `advisory=True`；正文用 `re.sub(r"\s+", "", impl)` 后长度 `< 40` → FAIL，detail `short_section:implementation.md`。
- `static_analysis`（`:126-131`）：去掉 advisory；改为 (a) 调用 `quality.run_tool("lint"/"type")` 真跑，(b) 解析 `verification.md` 的 `Results` 段必须有 `ruff` 与 `mypy` 各一条退出码 0 记录。任一不满足 FAIL。
- `no_unrelated_changes`（`:112-123`）：**保留函数与 CHECKS 注册**，但 `config/workflow.yaml:146` 从 `gates.implementation.checks` 移除；新增 `gates.implementation.report_checks: [no_unrelated_changes]`。
- `acceptance_criteria_closed` 的无 criteria 分支（`:170`）去掉 advisory：无 criteria 时若 Requirement Coverage 存在即可 PASS（保持 `test_coverage_matching_ignores_whitespace` 行为），但不得返回 advisory。
- `run_gate(task, mgr, gate_name)` 签名与返回类型**不变**；内部先跑 `checks`，再跑 `report_checks`（这些结果 `advisory=True`），合并返回。`passed` 表达式仍为 `all(r.passed or r.advisory for r in results)`，但新增约束：`validate_bundle` 断言 `gates.*.checks` 中不存在任何返回 `advisory=True` 的检查（Q3④ 的 unittest 可遍历配置+CHECKS 验证）。
- `cmd_gate` 输出：`checks` 用 ✔/✘，`report_checks` 用 △ 并标注"报告项（不拦截）"；`--json` payload 结构不变（results 里多带 advisory 项）。

### 5.2 结果判定改造
| 检查 | 新判定 | 失败理由码 |
|---|---|---|
| `review_result_ok` | 去掉 `or review[-400:]`；章节缺失直接 FAIL | `section_not_found:Review Result` / `review_rejected` |
| `tests_executed` | Commands 至少一行命中 `evidence.test_command_patterns`；Results 含 `Ran N tests` 与 `OK` 或退出码 0 | `no_test_command` / `evidence_missing:exit_zero:tests` |
| `evidence_present` | 长度 ≥20 **且**含 `Ran N tests` 或 `OK` 的真实输出行 | `evidence_missing:test_output` |
| `acceptance_criteria_closed` |  Requirement Coverage 表格逐行找 criterion；第二列（是否满足）含 `否/未满足/未达成/no/not met` → FAIL | `criteria_unmet:<squash[:40]>` / `missing:<...>` |
- Results 退出码解析统一：把段按行/表格单元格切 token；同一行出现工具名（`ruff`/`mypy`/`tests`）且出现独立 token `0` 记为一条 exit-zero 记录。
- `squash` 逻辑保留（`test_coverage_matching_ignores_whitespace` 依赖它），只增加"结论列"判定。

### 5.3 golden case 组织（tests/test_gates_golden.py）
- 模块级 `SECTION_CASES = [(doc, title, expect_code, expect_pass), ...]`，用 `subTest` 遍历；覆盖 Q4 七条：`## Results` / `## 1. Results` / `## 2.1 Results` 命中；`**Results**`、`##Results` 不命中且 detail 含 `section_not_found:Results`；双标题 FAIL 含 `duplicate_section:Results`；正文 <20 字 FAIL 含 `empty_section:Results`；`**Review Result**` 时 review gate FAIL（不回退）。
- `GATE_FAIL_CASES = [(gate_name, artifact_overrides, expect_fail_check, expect_code), ...]` 覆盖 Q3 11 项各一条失败输入，断言 `run_gate(...)[0] is False` 且对应 `CheckResult.detail` 含理由码。
- `Q5_CASES` 三条：`echo hello`+`ok` → tests_executed FAIL；20 个"证" → evidence_present FAIL；某条验收条件结论列写"未满足" → acceptance_criteria_closed FAIL。
- 复用 `tests/helpers.py:Sandbox / filled / template`，用 `Sandbox.write` 覆写产物；不新增第三方依赖。

## 6. 配置合并未知键（Q6）

### 6.1 契约
- `_merge_hardened(base, override, path, *, warnings: list[str] | None = None)`：新增可选 `warnings` 参数；`_apply_section` 传 `bundle.warnings`。私有函数，无外部 API 破坏。
- 递归 dict 分支（`config.py:199-208`）中 `key not in out` 时：
  1. 计算 `sub_path = path + (key,)`；
  2. 若 `sub_path` 与 `TIGHTEN_ONLY_BOOLS / FORBIDDEN_OVERRIDES / TIGHTEN_NUMBERS / APPEND_ONLY_LISTS` 中任一路径**编辑距离 ≤2**（含末段拼写相近），抛 `ChaosError`，信息含正确键名，理由码 `near_miss:<dotted.path>→<correct.path>`；
  3. 否则追加 warning `unknown_config_key:<dotted.path>`，并**仍写入**该键（保持现有包容行为）。
- warning 文本不得含"未找到"三字，否则被 `cli.py:399` 过滤掉，validate 不会失败。
- `chaos validate` 因此返回 1（非 0），满足 Q6①/②。

### 6.2 需求冲突（需 Chief/FlowPM 拍板，标记 D5）
- Q6① 要 `workflow.autonomus` 产生 `bundle.warnings`；Q6④ 要 TIGHTEN_ONLY_BOOLS 路径的近拼写（编辑距离 ≤2）抛 `ChaosError`。`autonomus` 与 `workflow.autonomous` 距离 1，二者**互斥**。
- 推荐：Q6④ 优先（fail-closed），`autonomus` 抛 ChaosError；警告路径改用非治理键（如 `workflow.telemetry.enable`）。这样 Q6① 的断言改为"load_bundle 抛 ChaosError 且 validate 非 0"。
- 实施前请 FlowPM 确认此调整；FlowDev 按确认结果写断言。

## 7. HashEmbedding 阈值（Q7）

### 7.1 设计
- golden set 放 `tests/test_memory_dedupe_golden.py` 的 `GOLDEN_PAIRS = [(text_a, text_b, "DUPLICATE"|"PROPOSED"), ...]`，≥12 对（duplicate ≥6、distinct ≥6，其中 ≥4 对 duplicate 非完全相同）。
- 阈值**唯一来源** = `load_bundle().memory["curation"]["dedupe_similarity"]`，测试不得写死第二个阈值；用 `MemoryCurator._find_duplicate` 或 `cosine(provider.embed(...))` 判定，断言与人工标签一致，逐对 `print` 摘要/similarity/标签/判定。
- 若需调阈值：改 `config/memory.yaml:34` + `curator.py:41` 默认值，并在 `docs/decisions/0002-...`（或 0003）记录分离区间；**禁止**只在测试里另设阈值绕过配置。

### 7.2 已实测风险（未解决，需 FlowPM/Chief 决策）
只读探针显示 0.92 下非完全相同改写大多落不到 duplicate：
- 标点差异 1.0000（DUP）、同义单字 0.9469（DUP）；
- 扩写 0.8060、语序 0.7233、近义改写 0.6334、中英混排 -0.0833（全部 NEW）。
结论：Q7"≥4 对非完全相同 duplicate 且包含改写/同义/中英混合"在 0.92 下**不可满足**；要满足必须降阈值（约 0.60 附近才可能分离，但会抬高误合并风险）或换 embedding provider（破坏"离线零依赖"边界）。此项不是设计能替业务决定的，建议 FlowPM 收窄 golden set 定义，或 Chief 授权阈值变更并走 ADR。

## 8. 兼容性、迁移与回滚

### 8.1 兼容性
- 56 个既有用例：`run_gate` 仅被 `cli.py` 调用；调用 3 处（test_core 的 review 两例、test_cli 的 coverage 一例）签名与返回结构不变；预期全绿，实施后必须实跑确认，不许口头声称。
- CLI：现有命令与退出码 0/1/2 不变；`chaos gate` 输出多报告项，`--json` 结构兼容；新增 `chaos quality` 为增量。
- 运行时依赖不变（仅 PyYAML）；三工具只在 dev extra。
- Python 3.10：不用 tomllib；CI 仍只跑 3.12/3.13。
- `chaos validate`：沿用"未找到"过滤，新 unknown-key warning 会让 validate 变红（这是 Q6 要的效果）。

### 8.2 迁移顺序（每步独立可 revert，均需 Chief 授权后提交）
1. Q1 工具进 dev extra + `workflow.quality` + `chaos quality` + CI 三步；先只观察不加门禁。
2. Q4 章节原语 + 配置/README/validate 统一；跑 56 用例 + SECTION_CASES。
3. Q3 advisory 去除 + report_checks；跑 GATE_FAIL_CASES。
4. Q5 证据真伪判定；跑 Q5_CASES。
5. Q6 未知键告警/近拼写；跑 Q6 用例，处理 D5。
6. Q7 阈值校准（独立 ADR，最后做，避免牵连前五步）。

### 8.3 回滚
- 代码：按上述六步 `git revert` 单步回滚，不整包回滚。
- 配置：`workflow.quality` 整段删除即回到"门禁不跑工具"；`gates.implementation.checks` 恢复三项即回到旧门禁。
- 阈值：恢复 `config/memory.yaml:34` 与 `curator.py:41` 的 0.92，ADR 留痕不删。
- 禁止的"回滚"：删测试、下调 60/85 数字让 CI 变绿（违反 D2/Q2）。

## 9. 未验证清单（不假装通过）
- ruff/mypy/coverage 精确版本号、CI 六矩阵结果：本地工具未安装，未验证。
- Q3/Q4/Q5/Q6 golden case：尚未实现，未运行。
- 0.92 分离带可行性：已用只读探针证伪"改写类 duplicate 可过 0.92"，但完整 12 对 golden set 尚未构建，未验证最终阈值。
- 所有 56 用例在改造后是否仍绿：改造未实施，未验证。

---
证据：本设计只新增本文件；未改业务代码、未提交、未推送。运行过的命令见第 0 节（git status / rev-parse / unittest / 两个只读 python 探针）。
