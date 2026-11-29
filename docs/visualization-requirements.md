# chaos-flow 可视化面板 · 需求（V1）

状态：stage 1 需求，待 Chief 核对后进架构。
本文只定义「要做到什么、什么算做到」，不含实现方案；实现由 FlowArch 在 stage 2 决定。

## 1. 目标与目标用户

一条命令启动本地 Web 面板，在浏览器里看清三件事：任务卡在状态机哪个位置、门禁在哪条边上拦过、单任务是怎样一步步推进和被拦截的。

目标用户是使用 chaos-flow 的开发者本人（单用户、本机）。不是团队协作系统，不是 CI 报表。

**核心价值**：`chaos events` 和 `chaos status` 是逐条文本；面板把同一批数据变成可一眼定位的结构。判据是——看一眼就能回答「哪个阶段最常拦、拦在什么原因、哪个任务返工最多」。

## 2. 数据源事实（已核对，非推测）

| 事实 | 核对方式与结果 |
|---|---|
| 事件总数 | `examples/events.jsonl` 29 行，全部通过 JSON 解析 |
| 事件类型分布 | `gate.failed` 11、`task.transitioned` 10、`gate.passed` 5、`task.created` 1、`risk.assessed` 1、`task.completed` 1 |
| 字段全集 | `event_id` `task_id` `timestamp` `agent` `event_type` `stage` `artifact` `risk_level` `result` `details` |
| 事件级 `risk_level` | R2 出现 20 次，null 9 次（`gate.passed`/`gate.failed`/`task.completed` 上为 null） |
| 任务 | `examples/TASK-001/task.yaml`：status=COMPLETED、type=feature、risk R2/score 60.0、`execution.history` 10 条、`review_cycles: 1` |
| 报告 | `examples/TASK-001.report.md` 209 行，含执行轨迹表（10 行）、风险评估、产物清单、事件统计、审查结论、验收结论 |
| `examples/` 目录布局 | **不是 `.workflow/` 布局**：`events.jsonl` 与 `TASK-001/` 直接位于 `examples/` 根，仓库内只有 `project-templates/.workflow` 一个 `.workflow` 目录 |
| CLI 子命令 | `init new list status transition next gate quality risk approve report events validate template memory worktree install`，无 `panel`/`ui`/`serve` 同名冲突 |

**`gate.failed` 有两种互不相同的 details 形状**，这是本需求最容易做错的一点：

- 形状 A（产物门禁拒绝流转）`details = {attempted, code, reasons, violations[]}`。`stage` 是**当前**阶段，被阻断的边是 `stage → details.attempted`。本例 9 条。
- 形状 B（质量门禁检查不过）`details = {gate, checks[]}`，**没有 `attempted` 字段**。被阻断的边要由 `details.gate` 经 `config/workflow.yaml: gates[].after` 反查阶段后推出。本例 2 条（`review`、`acceptance`）。

真实拒绝边分布（按上述规则算得，供验收对照）：

| 阶段 → 目标 | 类型 | 次数 |
|---|---|---|
| CREATED → ANALYZING | A | 3 |
| ANALYZING → DESIGNING | A | 1 |
| IMPLEMENTING → REVIEWING | A | 1 |
| REVIEWING → VERIFYING | A | 3 |
| VERIFYING → COMPLETED | A | 1 |
| REVIEWING（gate=`review`） | B | 1 |
| COMPLETED（gate=`acceptance`） | B | 1 |

阶段停留（按第 5 节公式算得，TASK-001）：CREATED 166s、ANALYZING 106s、DESIGNING 20s、TEST_PLANNING 0s、TDD 0s、IMPLEMENTING 105s（66+39 两次进入）、REVIEWING 107s（40+67 两次进入）、VERIFYING 156s、COMPLETED 0s，合计 660s，与 `created_at`→`updated_at` 的 660s 一致。（勘误 E1：初稿把 IMPLEMENTING/REVIEWING 的第二段 39s 与 67s 互换写成 133/79，2026-11-29 经 FlowArch 双源交叉验证与 FlowPM 区间法独立复核后修正；产生原因是初稿探针把「到下一条 transition 的间隔」误配给了出发阶段而非到达阶段。）

## 3. 视图一：状态机流程图

### 用户故事
作为开发者，我想看到 14 个状态的真实形状和任务当前所在节点，以及每条被门禁拒绝过的边，这样我不必读 JSONL 就知道流程卡在哪。

### 信息层级
1. **节点**：14 个状态全部画出（来自 `config/workflow.yaml: states`），不用「只画走过的」——没走过的状态也是信息。
2. **边**：来自 `transitions`，共 51 条有向边（含回退边 `REVIEWING → IMPLEMENTING`、`BLOCKED → *` 等；14 个状态的出边合计，已实测）。
3. **任务位置**：当前 `status` 节点高亮；多任务时按任务列出，颜色区分状态类别（正常推进 / 异常态 / 终态）。
4. **拒绝边**：叠加在边上的红色计数徽标，数字取第 2 节规则算出的次数。
5. **边详情**（悬停/点击）：拒绝原因分类 `details.code`、`details.reasons` 全文、`details.violations[].artifact/kind/detail`、形状 B 的 `details.checks[]`。

### 交互要点
- 拒绝边必须能区分 A/B 两种形状：A 标注「产物不齐」，B 标注「检查未过」并在 tooltip 里显示检查项名（如 `acceptance_criteria_closed`）。不区分会让人误以为 `REVIEWING → VERIFYING` 那 3 次是同一类问题。
- 边权重视觉 = 拒绝次数，次数 0 的边用默认灰。
- 点击节点筛选右侧详情为「该阶段出发的拒绝事件」，点击边筛选为「该边全部拒绝事件」。
- 任务高亮支持多任务，且必须标出 `history` 里出现过回退的任务（TASK-001 有 1 次 `REVIEWING → IMPLEMENTING`）。

## 4. 视图二：质量看板

### 用户故事
作为开发者，我想知道门禁到底拦了多少、拦在什么原因、哪个阶段最耗时，这样我能判断门禁是真在拦还是在放水。

### 指标清单与选取依据

| 指标 | 计算口径 | 选取依据 |
|---|---|---|
| 门禁通过/拒绝比 | `gate.passed` : `gate.failed`。本例 5 : 11 | 唯一能直接回答「门禁在不在拦」的比率；拒绝为 0 是可疑信号 |
| 拒绝次数按阶段 | `gate.failed` 按 `stage` 计数。本例 REVIEWING 4、CREATED 3、IMPLEMENTING 1、ANALYZING 1、VERIFYING 1、COMPLETED 1 | 定位哪道工序最容易卡 |
| 拒绝原因分类 | A 形状取 `details.code`（本例全为 `artifact_missing`）与 `violations[].kind`（`missing_file`/`too_short`/`placeholder_left`/`missing_section`）；B 形状取 `details.checks[].name` 中 `passed=false` 者 | 区分「产物没写」与「质量不过」，这是两类完全不同的返工 |
| 失败检查项 TOP | `details.checks[].name` where `passed=false`，降序 | 直接指出哪条检查最常拦，本例 `review_result_ok`、`acceptance_criteria_closed` |
| 风险分布 | 任务级 `task.risk.level`（R0–R3）；事件级 `risk_level` 非空的计数 | 风险分级是本系统治理核心；同时展示事件级 null 数量，避免把 null 当 R0 |
| 阶段停留 | 第 5 节公式，按阶段聚合（多次进入求和） | 找瓶颈；本例 VERIFYING 156s 最长，而 DESIGNING 只有 20s，能看出验证是真花时间的 |
| 返工次数 | `execution.review_cycles`、`implementation_retries`、`test_retries`，以及 `history` 中 `REVIEWING→IMPLEMENTING` 出现次数 | 返工率是流程质量的直接指标；本例 review_cycles=1，与 history 的 1 次回退一致，可交叉校验 |
| 验收条件覆盖 | `request.acceptance_criteria` 条数 vs `acceptance.md` Requirement Coverage 判定 | 反映门禁之外的人工验收量；V1 只显示条数，不解析表格结论 |

### 交互要点
- 每个指标必须显示**分子分母原始计数**，不只显示百分比——29 条事件的面板里，百分比会骗人。
- 允许按任务筛选；全局视图与单任务视图数字必须自洽（全局拒绝数 = 各任务之和）。
- 拒绝原因和失败检查项可点击，联动跳转到时间线对应拦截点。

## 5. 视图三：任务时间线

### 用户故事
作为开发者，我想按时间顺序看某个任务每一次状态推进和每一次被拦，这样我能复盘「它到底在哪一步被挡了几次、为什么」。

### 信息层级与泳道
1. **泳道**：每个 `agent` 一条泳道（本例出现 orchestrator、risk-engine、requirement、architect、tester、developer、reviewer、qa、memory；`gate.*` 事件的 agent 为 null，归入「门禁」泳道）。左侧固定泳道名，右侧时间轴。
2. **推进点**：`task.transitioned`，用 `details.from → details.to` 画箭头，`agent`、`details.reason` 作标签。本例 10 个。
3. **拦截点**：`gate.failed`，用红色标记钉在时间轴上，标出被拦的边与原因码。本例 11 个，其中 3 次连续拦在 `CREATED → ANALYZING`（23:53:48 / 23:54:12 / 23:54:39），必须能被看出是同一阶段反复重试，而不是 3 个独立问题。
4. **门禁通过点**：`gate.passed` 用绿色对勾，本例 5 个。
5. **起终点**：`task.created`（23:52:20）到 `task.completed`（00:03:20），总时长 11 分钟。
6. **阶段停留条**：时间轴下方叠加一条横向带状图，每段长度 = 该阶段停留时长。

### 阶段停留计算口径（必须写死，否则实现各自发明）
- 阶段 S 停留 = 进入 S 的时间 → 离开 S 的时间。
- 首次进入：`CREATED` 用 `task.created_at`，其余用 `details.from == S` 的 `task.transitioned.timestamp`。
- 离开：第一次 `details.from == S` 的 `task.transitioned.timestamp`，其中首个 transition 即离开 CREATED。
- 多次进入同一阶段（本例 IMPLEMENTING、REVIEWING 各两次）**求和**，并在 tooltip 标注次数。
- 终态 `COMPLETED` 的停留 = `task.updated_at - 最后一次 transition.timestamp`，本例 0s。
- 同一时间戳的连续流转（本例 `23:57:12` 有 DESIGNING/TEST_PLANNING/TDD 三条）停留记为 0s，不显示为负或异常。
- 无 `events.jsonl` 时降级用 `execution.history[].at`（字段一一对应），并在页面上标注「数据源：task.yaml history」。

### 交互要点
- 时间轴支持缩放；同一秒内的多个事件要能展开（本例存在同秒事件）。
- 拦截点点击展开 `details` 原文（violations / checks 明细），不截断。
- 泳道可折叠；默认全部展开。
- 时间线必须能由 URL 直接定位到某个任务。

## 6. 数据映射表

### 6.1 events.jsonl → 视图元素

| 字段 | 视图元素 | 说明 |
|---|---|---|
| `event_id` | 详情锚点 | 仅用于定位/去重，不直接展示 |
| `task_id` | 全局任务筛选器、时间线选择器、看板分组键 | |
| `timestamp` | 时间轴 x 坐标、停留时长计算、看板「最近拦截时间」 | 格式 `2026-11-17T23:52:20Z`（UTC） |
| `event_type` | 图标与配色；决定归入哪个视图 | 6 种已出现类型 + schema 中 16 种枚举，未知类型须降级为灰色「其他」而不报错 |
| `stage` | 状态图节点归属、看板「按阶段拒绝」、时间线拦截点所在阶段 | A 形状是当前阶段，B 形状是门禁所属阶段 |
| `result` | 成功绿 / 失败红 | 本例 success 18、failure 11 |
| `risk_level` | 风险色带、看板风险分布 | 20 个 R2 + 9 个 null；null 不得渲染为 R0 |
| `agent` | 时间线泳道归属 | null → 「门禁」泳道 |
| `details.attempted` | 状态图拒绝边终点（仅 A 形状） | 缺失时走 6.1 下一行的 B 路径 |
| `details.code` | 拒绝原因分类（看板）、拦截点标签 | 本例全为 `artifact_missing` |
| `details.reasons[]` | 拦截点 tooltip 文本 | |
| `details.violations[].artifact` | 拦截点详情：涉及产物 | |
| `details.violations[].kind` | 看板「拒绝原因分类」的细分 | `missing_file`/`too_short`/`placeholder_left`/`missing_section` |
| `details.violations[].detail` | 拦截点详情原文 | 如「仅 394 字符，阈值 400」 |
| `details.gate` | 反查 B 形状被阻断的阶段（经 `gates[].after`） | 取值 `design`/`implementation`/`review`/`verification`/`acceptance` |
| `details.checks[].name` | 看板「失败检查项 TOP」、拦截点详情 | |
| `details.checks[].passed` | 该检查项红/绿 | |
| `details.checks[].detail` | 拦截点详情原文 | 如「未覆盖：['1080p p99 延迟&lt;16ms']」 |
| `details.checks[].advisory` | 标记「仅报告不拦截」 | 质量基线已保证 gates.checks 无 advisory 项 |
| `details.from` / `details.to` | 时间线推进箭头、状态图走过的边 | |
| `details.reason` | 推进点标签 | 如「修 high 项与 medium 项」 |
| `details.score` / `details.factors` | 看板风险分与六因子明细 | 来自 `risk.assessed` |
| `details.history_len` | 时间线终点标注 | 来自 `task.completed`，本例 10，可与 history 条数交叉校验 |

### 6.2 task.yaml → 视图元素

| 字段 | 视图元素 |
|---|---|
| `status` | 状态图当前高亮节点、任务卡片状态 |
| `type` | 任务卡片标签（feature/bugfix/...） |
| `title` | 任务卡片与时间线标题 |
| `created_at` / `updated_at` | 首尾停留、总时长 |
| `request.acceptance_criteria[]` | 看板「验收条件条数」 |
| `request.tags[]` | 任务卡片标签（如 `ipc_protocol_change`） |
| `risk.level` / `risk.score` / `risk.factors` | 看板风险分布与因子明细 |
| `risk.reasons[]` | 看板风险依据 |
| `risk.approval_required` / `risk.approval.kind` | 看板「是否需审批」 |
| `execution.history[].from/.to/.at/.agent/.reason` | 时间线降级数据源、停留时长交叉校验 |
| `execution.review_cycles` / `implementation_retries` / `test_retries` | 看板返工次数 |
| `execution.current_agent` | 状态图「当前执行者」 |
| `execution.autonomous` | 任务卡片标记 |

### 6.3 TASK-001.report.md → 视图元素

| 报告章节 | 视图元素 | 备注 |
|---|---|---|
| 头部（状态/风险/类型/项目） | 任务卡片摘要 | 与 task.yaml 重复，以 task.yaml 为准 |
| `## 执行轨迹` 表 | 时间线降级源 | 10 行，列 = 时间/从/到/Agent/说明 |
| `## 风险评估` | 看板风险卡 | |
| `## 产物` | 看板产物清单 | 含字符数 |
| `## 事件统计` | 看板交叉校验 | 报告称 29 事件 / 11 failed / 5 passed，须与实测一致 |
| `## 验证证据`、`## 审查结论`、`## 验收结论` | 时间线终态详情面板 | V1 只做只读展示，不解析判定 |

## 7. V1 边界清单

**做**
- 静态历史数据渲染：读已有的 `events.jsonl`、`task.yaml`、`*.report.md`。
- 一条命令启动、只绑 `127.0.0.1`、浏览器访问。
- 三个视图 + 任务筛选。
- 用 `examples/` 真实数据可完整渲染（见 8.1 的数据集选项）。

**不做（明确排除，写进实现与文档）**
1. 实时事件流 / 文件 tail / 自动刷新。
2. 多工作流目录对比。
3. 任何写操作：不能从面板触发 `transition`、`gate`、`approve`、`memory` 写入。
4. 用户系统与鉴权——只绑回环地址，不做登录。
5. 历史趋势与跨提交对比（只呈现当前目录的数据）。
6. memory / 记忆库视图。
7. 导出（PDF/CSV/PNG）。
8. 移动端适配；桌面浏览器（Chrome/Safari/Firefox 近两版）为验收目标。
9. 解析 markdown 正文语义（除 6.3 的降级用途外，不判定内容质量）。

**工程约束**
- 能零依赖就零依赖；新增任何运行时依赖必须由 FlowArch 在 stage 2 论证并记录理由，且 `pyproject.toml` 的 `dependencies` 现状为 `["PyYAML>=6.0"]`，改动需 Chief 批准。
- 仍用 `unittest`，不引入 pytest。
- 可视化改动的 commit 与质量基线分开（goal 规则）。

## 8. CLI 子命令命名建议

推荐主命令：`chaos panel`

```
chaos panel [--root PATH] [--examples] [--host 127.0.0.1] [--port 8765] [--no-open]
```

理由：
- 仓库现有动词都是「对单个对象做事」（`status`/`gate`/`report`），没有「起服务」语义，需要一个新词；`panel` 直接对应「面板」，比 `ui`（过泛）、`serve`（只描述动作不描述产物）、`web`（像开关）更准确。
- 与现有 15 个子命令无前缀冲突（`p` 前缀目前只有 `panel` 本身，不会歧义）。
- `--host` 默认 `127.0.0.1` 且**只接受回环地址**，传非回环值直接报错退出（满足「不开放端口」）。
- `--port 0` 由系统分配并打印实际 URL，便于测试与并行。
- `--no-open` 供 CI/测试；默认尝试打开浏览器，失败不报错只打印 URL。

### 8.1 examples 数据集（必须解决的真实问题）
`examples/` 不是 `.workflow/` 布局。因此 `--examples` 是一个显式数据集开关：把数据源指向 `examples/events.jsonl` 与 `examples/TASK-001/`、`examples/TASK-001.report.md`，不要求用户搬目录。默认（无 `--examples`）读 `<root>/.workflow/logs/events.jsonl` 与 `<root>/.workflow/tasks/`。

不做 `--data-dir` 之类的通用参数堆叠；V1 只要两种模式：项目模式与 examples 模式。

### 8.2 路由建议（便于验收与直达）
- `/flow`、`/quality`、`/timeline/<task_id>` 三个地址各自可直达；`/` 重定向到 `/flow`。
- `--json` 不适用于 `panel`（它是服务）；数据以 JSON 接口形式提供，供测试断言：`/api/summary`、`/api/tasks`、`/api/timeline/<task_id>`。

## 9. 验收条件（可测）

- **A1 启动**：`chaos panel --examples --no-open --port 0` 启动后 stdout 含形如 `http://127.0.0.1:<port>/` 的 URL；`--host 0.0.0.0` 以非 0 退出且不监听。
- **A2 状态机完整**：`/flow` 返回 200，页面节点数 = `config/workflow.yaml` 的 `states` 数（14），边数 = `transitions` 展开后的有向边总数（51）。
- **A3 拒绝边**：`/api/summary` 中拒绝边与第 2 节表格逐条一致（7 条边、合计 11 次），且 A/B 两类可区分。
- **A4 看板数字**：`gate.failed=11`、`gate.passed=5`、`REVIEWING` 阶段拒绝 4 次、`risk_level=null` 计数 9 且不渲染为 R0。
- **A5 时间线**：`/api/timeline/TASK-001` 返回 10 个推进点、11 个拦截点，阶段停留与第 2 节数值逐一相等（CREATED 166 / ANALYZING 106 / IMPLEMENTING 105 / REVIEWING 107 / VERIFYING 156，总 660；E1 勘误后数值）。
- **A6 绑定**：服务监听地址只能是 `127.0.0.1`（测试断言 socket 绑定参数）。
- **A7 零新依赖**：`pyproject.toml` 的 `[project].dependencies` 仍为 `["PyYAML>=6.0"]`。
- **A8 降级**：删除/改名 `examples/events.jsonl` 后，时间线仍能用 `task.yaml` 的 `history` 渲染 10 个推进点，并显示数据源标注。
- **A9 只读**：面板进程对 `.workflow/` 与 `examples/` 无写操作（测试比对运行前后文件 mtime/hash）。
- **A10 回归**：现有 96 个 unittest 全绿，新增面板测试同样用 `unittest`。

## 10. 未验证与风险

- 未验证：任何实现（本阶段只有需求）；浏览器兼容性、并发访问表现均未测。
- 风险：`examples/` 数据只有 1 个任务、29 条事件，面板在「多任务」下的布局与聚合没有真实数据可依，V1 需用合成任务补测多任务场景，并在文档标注该数据为合成。
- 风险：时间戳全部为 UTC `Z` 后缀，浏览器本地时区渲染会让「23:52」变「07:52」。需求要求：**默认按 UTC 展示并在页面标注时区**，提供本地时区切换；否则与 `events.jsonl` 原文对不上，复盘会出错。