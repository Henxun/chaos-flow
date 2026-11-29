# chaos-flow 质量基线需求

来源：stage 1 由 FlowPM 在协作群定义；stage 3 按 Chief 的 D5 裁决修订 Q6，并由 FlowPM 补定 Q7 的业务口径。
本文件是验收口径的唯一来源；架构实现见 `docs/architecture/quality-gate-design.md`，本文件不描述怎么做。

## 修订记录

- stage 3 / D5：Q6① 由「产生 warning」改为「治理键近拼写必须抛 ChaosError 且 `chaos validate` 非 0」；warning 路径换用非治理键 `workflow.telemetry.enable`。
- stage 3 / Q7：收窄 `DUPLICATE` 的业务定义到「词形近乎相同」，保持 0.92 阈值与内置 provider 不变；语义等价改写不归本轮范围。

---

## Q1 工具基线

**现状事实**：`pyproject.toml` 的 dev extra 只有 `jsonschema`；`.github/workflows/ci.yml` 只跑 `chaos validate`、`unittest`、`install.sh --dry-run`；本地 ruff/mypy/coverage 均未安装。

**要做到**：`ruff`、`mypy`、`coverage[toml]` 只进 dev extra 并锁定精确版本；运行依赖保持 `["PyYAML>=6.0"]`；CI 现有 3 OS × py3.12/3.13 六个矩阵各新增 Lint、Type check、Coverage 三个 step。

**验收条件**
1. `pyproject.toml` 中三条依赖是精确版本 `==X.Y.Z`，不是范围。
2. `[project].dependencies` 仍等于 `["PyYAML>=6.0"]`。
3. `ruff check src tests` exit 0，输出 0 行违规。
4. `mypy src/chaos_flow` exit 0，输出 `Success: no issues found in N source files`，N 等于 `src/` 下 `.py` 文件数。
5. 六个矩阵的 Lint / Type check / Coverage 三步全绿。

## Q2 覆盖率门槛

**要做到**：`coverage run -m unittest discover -s tests -p "test_*.py"` + `coverage report --fail-under=60` 进入 CI；门禁代码设更高下限。

**验收条件**
1. 总行覆盖率 ≥ 60%。
2. coverage json 中 `src/chaos_flow/checks.py` 与 `src/chaos_flow/policy/*.py` 每个 `percent_covered` ≥ 85%。
3. 有一个 unittest 断言配置中的两个下限数字不得被调低。
4. 56 个既有用例一个不删。
5. 证据为 `coverage report -m` 全文。首次实测低于下限只补测试，不许改数字让 CI 变绿。

## Q3 门禁项必须真能拦截

**现状事实**：`checks.py:217` 为 `passed = all(r.passed or r.advisory ...)`；`design_conformance`、`no_unrelated_changes`、`static_analysis` 三个永远 `advisory=True`，列在 gates 里但结构上无法拦截任何输入。

**要做到**：`config/workflow.yaml` 的 `gates.checks` 共 11 个名字，每个都有「构造失败输入 → `run_gate` 返回 False」的 unittest。

**验收条件**
1. `design_conformance` 去掉 advisory；`implementation.md` 去空白后 < 40 字符则 FAIL。
2. `static_analysis` 去掉 advisory；真跑 ruff 与 mypy，`verification.md` 的 Results 段没有两者各一条退出码 0 的记录则 FAIL。
3. `no_unrelated_changes` 从 `gates.implementation.checks` 移到报告的 report-only 项，在 README 注明「不拦截」。
4. 一个 unittest 遍历配置，断言 `gates.checks` 中不存在 advisory 项。
5. 11 条失败用例全绿。

## Q4 章节提取不得静默失效

**现状事实**：`checks._section` 找不到标题返回空串；`review_result_ok` 有 `or review[-400:]` 回退，标题写错时可能凭尾部文本误判通过；`config/workflow.yaml:91` 注释称「前缀匹配」，`artifact_validator.py:85-87` 实为规范化后精确相等；`normalize_heading` 只剥一级编号（`2.1 Results` → `1 results`）。

**要做到**：章节匹配统一为「规范化后精确相等，容忍 1..N 级数字编号」，写进配置注释和 README；去掉尾部回退；重复标题宁可 FAIL 不取第一个。

**验收条件**（每条一个 unittest，断言 passed 值与理由码）
1. `## Results` 命中。
2. `## 1. Results` 命中。
3. `## 2.1 Results` 命中。
4. `## 2.1.3 Results` 命中。
5. `**Results**` 不命中，依赖它的 check FAIL，detail 含 `section_not_found:Results`。
6. `##Results`（无空格）同上。
7. 同文档两个 `## Results` → FAIL，含 `duplicate_section:Results`。
8. 章节存在但正文 strip 后 < 20 字符 → FAIL，含 `empty_section:Results`。
9. `3D Rendering` 不得被误剥数字编号。
10. `code-review.md` 标题写成 `**Review Result**` 时 `review_result_ok` 必须 FAIL，不得回退后 PASS。

## Q5 门禁不能只查「章节在不在」

**验收条件**（三条 golden case）
1. `verification.md` 的 Commands 写 `echo hello`、Results 写 `ok` → `tests_executed` FAIL（命令须匹配 unittest / pytest / coverage run，Results 须含退出码 0）。
2. Evidence 段写 20 个「证」字 → `evidence_present` FAIL（须含至少一行形如 `Ran N tests` 或 `OK` 的真实输出）。
3. `acceptance.md` 的 Requirement Coverage 中某条验收条件对应行的结论列为「否 / 未满足 / 未达成」→ `acceptance_criteria_closed` FAIL；保留现有 squash 以兼容 `test_coverage_matching_ignores_whitespace`。

## Q6 配置合并未知键不得静默（D5 修订版）

**现状事实**：`config.py:143-145` 只对顶层未知键 warn；`config.py:199-208` 对未知嵌套键直接写入且无告警；治理常量 `FORBIDDEN_OVERRIDES`、`TIGHTEN_ONLY_BOOLS`、`TIGHTEN_NUMBERS`、`APPEND_ONLY_LISTS` 按路径精确匹配；`cli.py:399` 会过滤含「未找到」的 warning。

**D5 裁决（Chief，fail-closed）**：Q6④ 优先于原 Q6①。`workflow.autonomus` 与治理键 `workflow.autonomous` 编辑距离 1，必须抛 `ChaosError`，不能只 warning。

**验收条件**
1. project.yaml 写 `workflow.autonomus: false` → `load_bundle` 抛 `ChaosError`，错误信息含正确键名 `workflow.autonomous`；`chaos validate` exit code 非 0。原「仅 warning」断言作废。
2. project.yaml 写 `workflow.git.autocommit: true` → 同样抛 `ChaosError`；`auto_push` 等治理键仍保持框架值 false。
3. 非治理键未知路径（用 `workflow.telemetry.enable: true`）→ `bundle.warnings` 含 `unknown_config_key:workflow.telemetry.enable`，且 `chaos validate` exit 非 0；warning 文本不得含「未找到」，否则被 `cli.py:399` 过滤。
4. 对 `TIGHTEN_ONLY_BOOLS` / `FORBIDDEN_OVERRIDES` 中任一路径的近拼写错误（编辑距离 ≤ 2）抛 `ChaosError`，错误信息含正确键名。
5. 合法覆盖（如 `workflow.limits.max_review_cycles: 2`、`risk.execution.R2.require_review: true`）行为不变，56 个既有用例全绿。

## Q7 HashEmbedding 0.92 阈值校准（FlowPM 业务决定）

**现状事实**：`curator.py:41` 默认 0.92，`config/memory.yaml:34` 写死 0.92；唯一相关既有测试用完全相同的字符串，相似度恒为 1，证明不了阈值。
FlowArch 只读探针（dim=256）：标点差异 1.0000、单字同义「使用→用」0.9469；扩写 0.8060、语序 0.7233、近义改写 0.6334、中英混排 -0.0833。

**业务决定**：保持 0.92，不降阈值，不换 provider。
依据：`docs/architecture/overview.md:72-73` 已声明 `HashEmbedding` 做的是词形近似、不是真语义。因此 `DUPLICATE` 的业务定义收窄为「词形近乎相同的记忆」，语义等价改写不属于本轮去重范围。把阈值降到约 0.60 会把近义改写强行并成同一条记忆，是不可接受的误合并；换外部 provider 会破坏离线零依赖，如将来需要真语义去重，走 `embedding.external` 并另立 ADR，不改 0.92 来假装支持。

**验收条件**
1. 新增 golden set ≥ 12 对。duplicate ≥ 6 对，其中 ≥ 4 对不是完全相同的字符串，限定为：仅标点差异、仅空格差异、单字同义替换、大小写或全半角差异；distinct ≥ 6 对，至少覆盖扩写、语序变化、近义改写、中英混排、标题同内容不同、不同主题各一对。
2. 在 `config/memory.yaml` 当前阈值下，12 对全部与人工标签一致：duplicate → `propose` 返回 `DUPLICATE` 且 similarity ≥ 阈值；distinct → `PROPOSED` 且 similarity < 阈值。不允许抽样断言。
3. 至少一对 duplicate 落在 `[阈值, 阈值+0.05]`，至少一对 distinct 落在 `[阈值-0.12, 阈值)`，证明阈值处于真实分离带而非恒真/恒假。
4. 若出现「distinct 相似度 ≥ 最低 duplicate 相似度」的重叠，测试必须明确失败并输出重叠对，禁止私下调阈值掩盖；由 FlowPM 重新裁定并另立 ADR。
5. 逐对打印标题摘要、similarity、标签、判定。
6. 阈值唯一来源是 `load_bundle()` 读到的 `memory.curation.dedupe_similarity`；测试中禁止写死第二个阈值。
7. 语义等价改写与中英混排不被去重，作为 Known Limitation 写入验收材料与 ADR。

## Q8 收口

Q1–Q7 每条验收条件都要有一次真实运行输出；stage 5 收口时由 FlowPM 逐条对证据，缺一条不 pass。不提交、不推送、不合并，除非 Chief 明确授权。
