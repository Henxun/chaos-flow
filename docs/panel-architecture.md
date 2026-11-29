# chaos-flow 可视化面板 · 技术设计（stage 2）

状态：技术设计，实现前需 FlowPM 做需求覆盖核对、Chief 放行。
输入：`docs/visualization-requirements.md`（238 行，A1–A10 + 三张数据映射表）。
原则：零新运行时依赖（A7）、只读、本机单用户、静态历史数据。

---

## 0. 事实核对与需求勘误

本节所有数字都是本次实测（命令见文末证据），不是抄需求文档。

| 项 | 实测结果 | 与需求文档对照 |
|---|---|---|
| 状态数 / 有向边数 | 14 / 51（由 `config/workflow.yaml` 展开） | 与需求 2 节一致 ✓ |
| `gate.failed` 拒绝边分布 | A 形状 9 条：CREATED→ANALYZING 3、ANALYZING→DESIGNING 1、IMPLEMENTING→REVIEWING 1、REVIEWING→VERIFYING 3、VERIFYING→COMPLETED 1；B 形状 2 条：gate=review（after=REVIEWING）1、gate=acceptance（after=COMPLETED）1 | 与需求 2 节表格逐条一致 ✓ |
| `gate.failed` 按 stage 计数 | REVIEWING 4、CREATED 3、IMPLEMENTING 1、ANALYZING 1、VERIFYING 1、COMPLETED 1，合计 11 | 与需求 4 节一致 ✓ |
| 事件级 `risk_level` | R2=20、null=9 | 一致 ✓ |
| 阶段停留（events 源与 task.yaml history 源双源一致，时间戳逐条相等） | CREATED 166 / ANALYZING 106 / DESIGNING 20 / TEST_PLANNING 0 / TDD 0 / **IMPLEMENTING 105（段 66+39）** / **REVIEWING 107（段 40+67）** / VERIFYING 156 / COMPLETED 0，总 660s | **不一致**，见勘误 E1 |

### E1（勘误，请 FlowPM 修需求文档第 2 节与 A5）

需求文档写「IMPLEMENTING 133s（66+67 两次进入）、REVIEWING 79s（40+39 两次进入）」。按 history 原文逐段核对：

- 第 7 条 `REVIEWING→IMPLEMENTING at 23:58:58`、第 8 条 `IMPLEMENTING→REVIEWING at 23:59:37`：这段 39s 是**第二次进入 IMPLEMENTING** 的停留（进入 23:58:58，离开 23:59:37）。
- 第 9 条 `REVIEWING→VERIFYING at 00:00:44`：23:59:37→00:00:44 的 67s 是**第二次进入 REVIEWING** 的停留。

即需求把 39s 记给了 REVIEWING、把 67s 记给了 IMPLEMENTING，两段互换。正确值应为 **IMPLEMENTING 105（66+39）、REVIEWING 107（40+67）**，与需求自己的第 5 节公式矛盾。总数 660s 两边一致，掩盖了这个错。**A5 按原文「IMPLEMENTING 133 / REVIEWING 79」将永远无法通过**；本设计按修正值实现，需求文档需同步修正。已双源交叉验证（events.jsonl 的 `task.transitioned` 与 history 逐条时间戳相等）。

### 其他核对

- `chaos panel` 无同名冲突（现有 16 个子命令无 p 前缀）。✓
- `examples/` 布局确非 `.workflow/`：`events.jsonl`、`TASK-001/`、`TASK-001.report.md` 都在 `examples/` 根。✓
- `EventLog`（`events.py:12-58`）接收任意 path、`read(task_id)` 已有过滤、`stats()` 口径太粗（只有全局 Counter，不够面板用，聚合逻辑必须新写，但**事件读取复用 `EventLog`**）。
- `report.py` 的 `generate()` 是**生成 markdown 字符串**的函数，且签名要 `TaskManager`——面板不做写报告动作，V1 只读展示 `examples/TASK-001.report.md` 原文，**不复用 `report.py` 逻辑，只展示其产物文件**。
- `TaskManager` 会构造 RiskEngine/StateMachine/ApprovalStore 且强制 `.workflow/` 布局（`task_manager.py:82-97`），对 examples 模式过重且可能因目录缺失报错——**panel 不用 TaskManager 加载任务**，用 `util.read_yaml` 轻量读取 task.yaml（字段需求 6.2 全部在 yaml 顶层结构里）。
- `schemas/event.schema.json` 的 `event_type` 枚举 16 种，需求要求未知类型降级不报错。✓
- 现有 `pyproject.toml`：`dependencies = ["PyYAML>=6.0"]`（A7 基线）、coverage `source = src/chaos_flow`、mypy overrides 已处理 yaml 存根。panel Python 代码计入 60% 总覆盖率下限。

---

## 1. 架构总览与模块边界

```
chaos panel --examples --no-open --port 0
        │ cli.py: cmd_panel()（薄壳，仅解析参数并调用）
        ▼
src/chaos_flow/panel/                    ← 全部新代码在这，cli.py 只加 ~25 行
├── __init__.py      导出 run_panel()
├── source.py        PanelSource：数据源解析（project / examples 两模式）+ 任务轻量加载
├── aggregate.py     Aggregator：summary / flow / timeline 三视图聚合，唯一业务口径所在
├── layout.py        FLOW_LAYOUT：14 节点固定坐标表 + 未知状态兜底
├── server.py        PanelServer：ThreadingHTTPServer + 路由 + 生命周期
└── static/          前端资产（原生 HTML/JS/CSS，零依赖）
    ├── index.html
    ├── app.js       前端路由 + 三视图 SVG 渲染 + 交互
    └── style.css
tests/test_panel.py（聚合单测）+ tests/test_panel_server.py（HTTP 集成）
```

**复用 vs 新写的明确边界**：

| 现有模块 | 复用方式 |
|---|---|
| `events.EventLog` | 直接用：`EventLog(source.events_path).read()` / `.read(task_id)`；`.stats()` 不够用，不扩展它，聚合新写 |
| `util.read_yaml` / `util.safe_join` | 直接用：task.yaml 读取；静态资产路径防穿越 |
| `config.load_bundle` | 只用 `load_bundle(root)` 拿 `bundle.workflow`（states/transitions/gates），examples 模式传仓库根即可；不构造 TaskManager |
| `report.py` | 不复用其逻辑（它是 markdown 生成器且需要 TaskManager）；V1 仅把 `TASK-*.report.md` 原文读出来放时间线终态详情面板 |
| `task_manager` | 不用（见第 0 节理由） |
| `cli.Ctx` | panel 子命令里用 `ctx.root`，但 examples 模式数据路径以 `FRAMEWORK_HOME/examples` 为准 |

**禁止**：panel 逻辑进 `cli.py`（`cmd_panel` 只做参数校验 + 转发）；panel 内出现任何写文件操作（A9）。

---

## 2. 服务形态与生命周期（需求 8 节、A1/A6）

### 2.1 CLI

```
chaos panel [--root PATH] [--examples] [--host 127.0.0.1] [--port 8765] [--no-open]
```

- 子命令注册进 `build_parser()`，`func=cmd_panel`；`cmd_panel` 调 `panel.run_panel(ctx.root, examples=..., host=..., port=..., open_browser=...)`。
- `--json` 对 panel 无意义（服务命令），不注册；`main()` 里 `--json` 提前逻辑不影响（全局 flag 被吸收后 args.json 只是 True，`cmd_panel` 忽略它即可，不改 main 的全局机制）。

### 2.2 Host 白名单（A6，fail-closed）

只接受回环地址：`127.0.0.1`、`::1`、`localhost`。其他任何值（含 `0.0.0.0`、空字符串、主机名、局域网 IP）→ 抛 `ChaosError` → `main()` 现有 handler 打印错误、exit 2（EXIT_USAGE），**不创建 socket、不监听**。校验函数 `validate_host(host: str) -> str`（返回规范化地址，`localhost` 映射 `127.0.0.1`），独立成函数供单测直接断言。

### 2.3 生命周期

```
run_panel(...):
  1. validate_host → 失败即抛（未监听）
  2. resolve_source(examples=..., root=...) → PanelSource；examples 模式下 FRAMEWORK_HOME/examples 不存在则 ChaosError
  3. ThreadingHTTPServer((host, port), PanelHandler)，port=0 时由 OS 分配
  4. print(f"chaos panel → http://127.0.0.1:{server.server_address[1]}/")   ← A1 断言此行
  5. 非 --no-open：webbrowser.open(url)，任何异常吞掉只打印 URL（需求 8 节）
  6. serve_forever(poll_interval=0.5) → KeyboardInterrupt 触发 shutdown
  7. server_close()，return EXIT_OK(0)
```

- 用 `ThreadingHTTPServer`（stdlib `http.server`）：浏览器对页面、静态资产、API 并发取数，单线程 `HTTPServer` 会被 keep-alive 连接串行阻塞。
- 线程安全：数据为**每请求时重读**（见 3.3），只读操作无共享可变状态；`daemon_threads = True` 使 Ctrl+C 不被挂起线程拖住。
- Ctrl+C：主线程 `serve_forever(poll_interval=0.5)` 每 0.5s 检查 shutdown 请求，SIGINT 打断等待即退出（Windows 下同样由 KeyboardInterrupt 中断 select，退出码 0）。此路径 Windows 实测属未验证项（本机 macOS）。
- 端口被占用：`OSError` → 打印明确错误 exit 1。

### 2.4 数据源解析（需求 8.1）

```python
@dataclass(frozen=True)
class PanelSource:
    label: str            # "project" | "examples"
    events_path: Path
    tasks_dir: Path       # 其下每个 TASK-*/ 含 task.yaml
    reports: dict[str, Path]  # task_id -> report.md 路径
```

- **project 模式**（默认）：`root` 来自 `--root` / `$CHAOS_FLOW_PROJECT_ROOT` / cwd（与 `Ctx.root` 同规则）；events = `<root>/.workflow/logs/events.jsonl`；tasks = `<root>/.workflow/tasks/`；reports = `<root>/.workflow/reports/<id>.md`。
- **examples 模式**（`--examples`）：数据根 = `FRAMEWORK_HOME / "examples"`（`__init__.py:24` = 包目录上两级，即仓库根）；events = `examples/events.jsonl`；tasks = `examples/`（其下 `TASK-001/`）；reports = `examples/TASK-001.report.md`（`examples/` 根的 `TASK-*.report.md` glob）。`--root` 与 `--examples` 同时给出时 examples 优先并在输出注明。
- 不做 `--data-dir`（需求 8.1 明说 V1 只要两种模式）。

---

## 3. 依赖政策（需求 7 节工程约束、A7）

**结论：零新依赖可行，采用零依赖方案。** `dependencies` 保持 `["PyYAML>=6.0"]` 不动，`dev` 不加项。

| 能力 | 零依赖方案 | 论证 |
|---|---|---|
| HTTP 服务 | `http.server.ThreadingHTTPServer` + `BaseHTTPRequestHandler`（stdlib） | GET-only、本机单用户、响应都是小 JSON / 小静态文件；ThreadingHTTPServer 解决浏览器并发取数。无需 uvicorn/flask |
| JSON | `json`（stdlib） | API 全部 JSON 输出 |
| YAML | PyYAML（已有运行依赖） | task.yaml / workflow.yaml 读取 |
| 浏览器打开 | `webbrowser`（stdlib） | 跨平台 |
| 前端状态机图 | 前端 vanilla JS 手写 SVG（无 React/D3/dagre） | 14 节点 51 边是**稳定小图**：坐标由后端 `layout.py` 固定表给出，前端只按数据画。不需要图布局库；交互（hover/click/筛选）用原生 DOM |
| 图表（停留条形图等） | SVG `rect`/`path` 手绘 | 同上 |
| 时区 | `Date` + `Intl`（浏览器原生） | UTC 直显 + 本地切换 |

**为什么固定布局表而不是自动布局**：状态集来自 `config/workflow.yaml:states`，改动频率极低；14 节点分层布局一次设计（见 4.2），未知状态（项目自定义 state）走兜底：按首次出现的边关系粗分到相邻层，网格排布——保证「配置改了面板不崩」，但默认 14 态用精心调过的坐标。

**资产交付方式**：`panel/static/` 独立文件，打进包：`pyproject.toml` 的 `[tool.setuptools.package-data]` 增加 `panel = ["static/*"]`（`packages.find where=["src"]` 会自动发现 `chaos_flow.panel` 子包）。运行时用 `importlib.resources.files("chaos_flow.panel") / "static"` 读——兼容 editable install 与普通安装。增加一条单测：三件资产都能被 `importlib.resources` 读到（防「本地能跑、安装后 404」）。

---

## 4. 聚合接口与数据 schema（需求 6.1/6.2/6.3、A2–A5/A8）

### 4.1 Aggregator

```python
class Aggregator:
    def __init__(self, source: PanelSource, workflow: dict): ...
    def summary(self) -> dict            # 全局看板 + 状态图叠加数据 + 任务卡列表
    def flow(self) -> dict                # 状态机结构（14 节点 51 边）
    def timeline(self, task_id: str) -> dict
```

聚合顺序保证需求 4 节「全局与单任务自洽」：**先按任务分组聚合，全局 = 各任务结果的合并（拒绝计数相加、分布相加、停留相加）**，不存在第二套全局口径。

**数据新鲜度**：每次 API 请求重新读文件（29 事件 + 1 yaml <10ms）。V1 排除实时推送（边界 1），但「面板开着、新任务跑完、刷新浏览器可见」符合静态历史数据语义且零额外机制。不做缓存。

**口径常量**（写死在 aggregate.py，并有单测锁定）：

- 拒绝边 A 形状：`stage → details.attempted`（stage 取**事件级**，不是 details 里——A 形状 details 无 stage 字段，实现时别犯我探针第一版的错）。
- 拒绝边 B 形状：`details.gate` → `workflow.gates[gate].after` 得节点；边未知（to=None），UI 呈现为节点徽标。
- 阶段停留：进入时间 = 上一次 `to == S` 的 transition 时间（首次 CREATED 用 `created_at`）；离开 = 下一次 `from == S` 的 transition 时间；多次进入分段求和并保留段列表；终态 COMPLETED = `updated_at - 最后一次进入`；同秒连续流转记 0s；`gate.failed` **不改变**停留（拒绝即没离开）。
- 回退边：`to 在 flows[type] 序列中的下标 < from 的下标` 判定为回退；TASK-001 命中 `REVIEWING→IMPLEMENTING` 1 次，与 `review_cycles=1` 交叉校验展示。
- 时间线数据源：events 有 `task.transitioned` 用 events（`data_source="events"`）；没有则降级 history（`data_source="history"`，页眉标注，A8）。
- 未知 `event_type`：`kind="other"`，灰色，不报错（需求 6.1）。
- `risk_level=null`：单独计为 `"null"` 桶，前端永不映射到 R0（A4）。

### 4.2 layout.py

`FLOW_LAYOUT: dict[str, tuple[int, int]]`（节点 → SVG 坐标）+ `LAYER_INDEX: dict[str, int]`。分层（主流程自上而下）：

```
L0 CREATED │ L1 ANALYZING │ L2 DESIGNING, BLOCKED │ L3 TEST_PLANNING, NEEDS_REDESIGN
L4 TDD │ L5 IMPLEMENTING, WAITING_APPROVAL │ L6 REVIEWING │ L7 VERIFYING
L8 COMPLETED │ 侧挂: FAILED, CANCELLED
```

未知状态兜底：`autosuggest_layout(states, transitions)` 把不在表里的 state 追加到网格末尾。`/api/flow` 输出每个节点的 `kind`：`normal`（14 态主流程）/`abnormal`（WAITING_APPROVAL/NEEDS_REDESIGN/BLOCKED/FAILED）/`terminal`（COMPLETED/CANCELLED/FAILED）——颜色类别由后端给，前端只渲染。

### 4.3 HTTP 路由

| 路径 | 行为 |
|---|---|
| `/` | 301 → `/flow` |
| `/flow` `/quality` `/timeline/<task_id>` | 200 返回 `index.html`（单页应用，前端按 `location.pathname` 自行取数渲染；`/timeline/<id>` 直达即 A8 之前的「URL 定位」要求） |
| `/api/meta` `/api/summary` `/api/flow` `/api/tasks` `/api/timeline/<task_id>` | JSON（schema 见 4.4） |
| `/static/<file>` | 包内资产，`safe_join` 防穿越，仅允许 static 目录内文件 |
| 其他 | 404 JSON `{"error": "not_found"}` |

安全头：`Content-Type` 全量显式（.js→text/javascript、.css→text/css、.html→text/html; charset=utf-8、/api/*→application/json）；`Cache-Control: no-store`（静态历史数据，改了就刷新可见）。所有用户数据（violations/detail/title）前端一律 `textContent` 渲染，不 innerHTML（需求 6.1 出现过 `<` 转义值，如 `延迟&lt;16ms`）。

### 4.4 API schema（完整契约）

以下字段名即实现契约；`R` = 必有。示例值取自 examples 真实数据。

**GET /api/meta**
```json
{
  "source": "examples",                        // R: "project"|"examples"
  "tasks": ["TASK-001"],                        // R
  "generated_at": "2026-11-29T15:00:00Z",        // R
  "data_timezone": "UTC"                        // R: 提醒前端默认 UTC 直显
}
```

**GET /api/tasks**（G1：需求 8.2 验收锚点路由，与 `/api/summary` 的 `tasks` 字段同源同构）
```json
[
  {…同 summary.tasks 元素，schema 见下…}
]
```

**GET /api/flow**
```json
{
  "nodes": [
    {"id": "CREATED", "x": 60, "y": 60, "layer": 0,
     "kind": "normal", "entered_by": ["TASK-001"]}    // R: kind: normal|abnormal|terminal
  ],                                              // R: 长度 == len(states) == 14（A2）
  "edges": [
    {"from": "CREATED", "to": "ANALYZING", "reject_count": 3,
     "reject_kind": "artifact", "event_ids": ["evt-…"]} // R: 长度 == 51（A2）
  ],                                              //     reject_count 默认 0
  "node_rejections": [                            // B 形状：不是边，挂节点徽标
    {"state": "REVIEWING", "gate": "review", "kind": "check", "count": 1, "event_ids": ["evt-…"]}
  ],                                              // R（可为空数组）
  "gates_after": {"design": "DESIGNING", "implementation": "IMPLEMENTING",
                  "review": "REVIEWING", "verification": "VERIFYING", "acceptance": "COMPLETED"}
}                                                 // R
```

**GET /api/summary**
```json
{
  "meta": {…同 /api/meta…},
  "totals": {"events": 29, "tasks": 1, "gate_passed": 5, "gate_failed": 11,
             "risk_null_events": 9},              // R
  "stage_rejections": {"REVIEWING": 4, "CREATED": 3, "IMPLEMENTING": 1,
    "ANALYZING": 1, "VERIFYING": 1, "COMPLETED": 1},  // R: gate.failed 按事件级 stage
  "rejection_reasons": {
    "codes": {"artifact_missing": 9},             // R: A 形状事件数（按 details.code）
    "violation_kinds": {"missing_file": 9, "placeholder_left": 2,
                        "too_short": 1, "missing_section": 1},
                                                 // R: violation **条数**（非事件数）：A 形状 9 事件共 13 条
                                                 //    violation，逐条计数；G3 修正，数字与 examples 实测一致
    "failed_checks": {"review_result_ok": 1, "acceptance_criteria_closed": 1} // R: B 形状 checks[].passed=false 计数
  },
  "risk_distribution": {
    "task_levels": {"R2": 1},                      // R: task.yaml risk.level
    "event_levels": {"R2": 20, "null": 9}          // R: null 单列，永不并入 R0（A4）
  },
  "stage_stay": {
    "per_task": {"TASK-001": {"CREATED": 166, "ANALYZING": 106, "DESIGNING": 20,
      "TEST_PLANNING": 0, "TDD": 0, "IMPLEMENTING": 105, "REVIEWING": 107,
      "VERIFYING": 156, "COMPLETED": 0}},          // R: 单位秒；E1 修正值
    "per_stage_total": {"CREATED": 166, …}         // R: 各任务求和
  },
  "rework": {"review_cycles": 1, "implementation_retries": 0,
             "test_retries": 0,                    // R: 各任务求和
    "backward_transitions": [{"from": "REVIEWING", "to": "IMPLEMENTING", "count": 1}]},
  "rejection_edges": [                            // 与 /api/flow 同源（A3 断言对象）
    {"from": "CREATED", "to": "ANALYZING", "kind": "artifact", "count": 3, "event_ids": ["…"]},
    {"from": "REVIEWING", "to": null, "kind": "check", "gate": "review", "count": 1, "event_ids": ["…"]}
  ],                                              // R: A/B 以 kind 与 to 区分（A3）
  "tasks": [                                      // R: 任务卡，需求 6.2 字段
    {"id": "TASK-001", "title": "…", "status": "COMPLETED", "type": "feature",
     "risk_level": "R2", "risk_score": 60.0, "tags": ["ipc_protocol_change"],
     "risk_factors": {"data_safety": 0.0, "architecture_impact": 1.0, "security": 0.5,
                      "compatibility": 1.0, "reversibility": 0.5, "scope": 1.0},
                                                 // G2：直接读 task.yaml risk.factors，
                                                 // events / history 两模式都有值
     "risk_reasons": ["…", "硬规则命中 ipc_protocol_change → 至少 R2"],
                                                 // G2：直接读 task.yaml risk.reasons，同上
     "acceptance_criteria_count": 2, "approval_required": false,
     "autonomous": true, "current_agent": "memory",
     "created_at": "2026-11-17T23:52:20Z", "updated_at": "2026-11-18T00:03:20Z",
     "gate_passed": 5, "gate_failed": 11, "has_backward_transition": true,
     "stages_visited": 9}
  ]
}
```

**GET /api/timeline/<task_id>**（404：`{"error": "unknown_task"}`）
```json
{
  "task": {…同 summary.tasks 元素…},
  "data_source": "events",                        // R: "events"|"history"（A8 断言）
  "report_markdown": "…原文…",                     // 可选: 找到 TASK-*.report.md 才有
  "lanes": [{"agent": "orchestrator"}, …, {"agent": null, "label": "门禁"}],  // R
  "points": [                                     // R: 按时间排序
    {"event_id": "evt-…", "ts": "2026-11-17T23:52:20Z", "kind": "created",
     "agent": "orchestrator", "stage": "CREATED", "risk_level": "R2"},
    {"event_id": "evt-…", "ts": "…", "kind": "risk_assessed",
     "agent": "risk-engine", "details": {"score": 60.0, "factors": {…}, "reasons": […]}},
    {"event_id": "evt-…", "ts": "…", "kind": "transition",
     "agent": "orchestrator", "from": "CREATED", "to": "ANALYZING", "reason": "阶段推进"},
    {"event_id": "evt-…", "ts": "…", "kind": "gate_failed",
     "agent": null, "from": "CREATED", "to": "ANALYZING", "edge_kind": "artifact",
     "code": "artifact_missing", "reasons": ["…"], "violations": [{…原文…}]},
    {"event_id": "evt-…", "ts": "…", "kind": "gate_failed",
     "agent": null, "state": "REVIEWING", "gate": "review", "edge_kind": "check",
     "checks": [{"name": "review_result_ok", "passed": false, "detail": "…", "advisory": false}]},
    {"event_id": "evt-…", "ts": "…", "kind": "gate_passed", "gate": "…", "stage": "…"},
    {"event_id": "evt-…", "ts": "…", "kind": "completed", "history_len": 10},
    {"event_id": "evt-…", "ts": "…", "kind": "other", "event_type": "agent.started"}
  ],
  "stay": {"segments": [                          // R: 阶段停留条数据，按「首次进入顺序」排列（偏差 B1 采纳后契约）
      {"state": "CREATED", "total_seconds": 166, "entries": 1, "parts_seconds": [166]},
      {"state": "IMPLEMENTING", "total_seconds": 105, "entries": 2, "parts_seconds": [66, 39]}],
    "total_seconds": 660},                         // R
  "created_at": "2026-11-17T23:52:20Z", "completed_at": "2026-11-18T00:03:20Z"
}
```

kind 映射：`task.created→created`、`risk.assessed→risk_assessed`、`task.transitioned→transition`、`gate.failed→gate_failed`、`gate.passed→gate_passed`、`task.completed→completed`、其余枚举及未知 → `other`（保留 `event_type` 原文）。

**schema 校验策略**：字段表进本文档即契约；实现侧以 unittest 逐字段断言（见第 7 节测试），不引入 jsonschema 运行时校验（dev 依赖里 jsonschema 只用于 `schema_check`）。

---

## 5. 前端渲染方案（需求 3/4/5 节视图）

单页应用：`index.html` + `app.js` + `style.css`，无框架、无构建步骤、无外部资源加载（断网可用）。

- **路由**：`popstate`/`pushState` 三页签 `/flow` `/quality` `/timeline/<id>`；导航条含任务选择器（多任务时显示，`/api/meta` 驱动）。
- **视图一（flow）**：`/api/flow` 渲染 SVG。节点 = rect+text（14 个，含未走过的——需求 3 节明确）；边 = path（51 条，二次贝塞尔），`reject_count>0` 的边描红并叠加计数徽标（A 形状在边中点，标「产物不齐 N」）；`node_rejections`（B 形状）渲染为节点右上角徽标，tooltip 列出失败检查项名（需求 3 节交互：区分 A/B）。任务位置高亮：选中任务后其 `status` 节点加描边，有回退历史的任务在卡片上标注（`has_backward_transition`）。点击节点/边 → 右侧详情面板列出对应拒绝事件的 `details` 原文。
- **视图二（quality）**：`/api/summary` 渲染。每个指标**分子分母都显示**（需求 4 节：29 条事件的百分比会骗人）：门禁 5:11、各阶段拒绝 `REVIEWING 4/11`、原因分类（codes/violation_kinds/failed_checks 三组计数表）、风险分布（R2 20 + null 9，null 用中性灰并标注「无风险级别 ≠ R0」）、阶段停留条形图（SVG rect，多任务求和数）、返工卡（review_cycles 与 backward_transitions 并排展示以供交叉核对）、验收条件条数。失败检查项/原因行可点击 → 跳 `/timeline/<id>` 定位到对应 event_id（`?focus=<event_id>` 查询参数，前端滚动+展开该点）。
- **视图三（timeline）**：`/api/timeline/<id>` 渲染。泳道 = `lanes`（agent 一条 + null 归「门禁」泳道，可折叠）（实现形态降级见第 10 节 B2）；时间轴按 `ts` 均匀分布（V1 不做时间缩放滑块——需求 5 节说「支持缩放」，采用**两级缩放**实现：全任务视图/单事件簇展开，同秒事件以簇 + 展开交互呈现，满足「同一秒内的多个事件要能展开」）；推进点箭头、拦截点红钉（tooltip 展开 violations/checks 原文不截断）、通过点绿勾；时间轴下方停留带状图由 `stay.segments` 直绘；连续拦截（如 CREATED→ANALYZING 3 连）在簇展开后可见时间相近。页眉显示 `data_source`（history 时标注「数据源：task.yaml history」）与时区标注「时间显示 UTC」+ 本地切换按钮。
- **同秒事件**：examples 有 `23:57:12` 三连流转与同秒 created/risk 事件，实现需在 fixture 中覆盖。

**未采纳的替代方案记录**：vendored 轻量库（如 petite-vue/preact + d3-dag）可减手写量，但引入 ~50KB 第三方资产、许可证与版本维护成本，且 14 节点图用不上通用布局算法——违背「能零依赖就零依赖」，否决。此决策按 goal 规则在此正式记录。

---

## 6. 只读与安全边界（A9、需求 7 节排除项 3/4）

- panel 代码**零写操作**：全链路（source/aggregate/server）只 `read_text`/`read_jsonl`/`read_yaml`；`report_markdown` 只读展示。排除项 3（不触发 transition/gate/approve/memory 写）由此结构性保证——没有实现这些路由。
- 绑定回环（2.2 节），无鉴权（排除项 4：只绑回环即边界）。
- 静态资产 `safe_join` + 白名单后缀；API `task_id` 正则 `^[A-Z0-9][A-Z0-9-]*$`，不匹配 404。
- 测试断言只读（A9）：对 examples/ 目录与临时 project 目录做文件清单 + content hash 快照，跑通全部 API 后比对无变化。
- 聚合中所有 `details` 原文按数据透传，前端 `textContent` 渲染（XSS 面）。

---

## 7. 测试与验收映射（A1–A10 → 测试方法）

全部 unittest（A10、需求 7 节），文件：`tests/test_panel.py`（aggregate + layout 单测）、`tests/test_panel_server.py`（HTTP 集成）。

| 验收 | 测试方法 | 关键断言 |
|---|---|---|
| A1 启动 | 集成：`subprocess` 起 `chaos panel --examples --no-open --port 0`（`--json` 不影响），解析 stdout 的 URL 行发 GET；`--host 0.0.0.0` 起进程断言非 0 退出且无监听 | stdout 含 `http://127.0.0.1:<port>/`；GET 200 |
| A2 状态机完整 | 单测：`Aggregator.flow()` 长度；**期望值从 `load_bundle().workflow` 动态取**（14/51 不是硬编码） | `len(nodes)==len(states)`、`len(edges)==Σlen(transitions)` |
| A3 拒绝边 | 单测：summary.rejection_edges 对照 E1 表格七条硬编码期望（这是 examples 的 golden 断言，写死是对的） | 7 条合计 11；`kind=="artifact"` 9 条 / `kind=="check"` 2 条 |
| A4 看板数字 | 单测：totals、stage_rejections、risk_distribution、rejection_reasons 对照需求数字 | gate_failed==11、REVIEWING==4、event_levels["null"]==9；violation_kinds 断言 {missing_file:9, placeholder_left:2, too_short:1, missing_section:1} 且总和==13（G3 修正后） |
| A5 时间线 | 单测：`Aggregator.timeline("TASK-001")` | transition 10、gate_failed 11、stay 按 **E1 修正值**（105/107）断言；⚠ 需求文档需同步修正 |
| A6 绑定 | 单测：`validate_host("0.0.0.0")` 抛 ChaosError；集成：起服务后 `server.server_address[0] in ("127.0.0.1","::1")` | 回环白名单 |
| A7 零新依赖 | 单测：读 `pyproject.toml` 文本断言 `dependencies = ["PyYAML>=6.0"]` 原样 | 字符串级断言防手滑 |
| A8 降级 | 单测：`shutil.copytree("examples")` 到 TemporaryDirectory 后删 events.jsonl，构造 PanelSource 指向沙箱 | timeline 返回 `data_source=="history"` 且 transition==10（**不动仓库 examples/**，纪律） |
| A9 只读 | 集成：examples 与临时 project 目录 hash 快照 → 全 API 跑一遍 → 快照比对 | 无 mtime/hash 变化 |
| A10 回归 | `PYTHONPATH=src python3 -m unittest discover -s tests` | 96 既有 + 新增全绿；panel Python 代码计入 coverage 总 60% 下限（`chaos quality coverage` 同口径） |

多任务场景（需求 10 节风险：examples 只有 1 任务）：单测用合成 fixture（2 个任务、含不同 risk_level 与多回退）验证 per-task 聚合合并、全局=各任务之和，并在测试注释标注数据为合成。

---

## 8. 目录结构、提交与文件所有权

```
新增:  src/chaos_flow/panel/{__init__,source,aggregate,layout,server}.py
       src/chaos_flow/panel/static/{index.html,app.js,style.css}
       tests/test_panel.py  tests/test_panel_server.py
       docs/panel-architecture.md（本文档）
改动:  src/chaos_flow/cli.py（cmd_panel + parser 注册，~25 行，只改这两处）
       pyproject.toml（仅 package-data 一行 + 可选 packages.find 说明）
       README.md（命令表加一行 panel）
```

- **commit 拆分**（goal 规则：与质量基线分离、按域拆）：①`feat: panel 数据源与聚合层`（source/aggregate/layout + test_panel）②`feat: panel 本地服务与前端资产`（server/static/cli/pyproject/README + test_panel_server）。提交前过自家门禁：`chaos validate` + `chaos quality lint/type/coverage` + unittest 全绿；提交推送仍需 Chief 单独授权。
- **文件所有权**：FlowDev 拥有 src 与 tests 的实现；FlowTest 写验收用例可与 FlowDev 协商分工；FlowReview 审查时以本文档 4.4 schema 为契约基准；本文档归 FlowArch，后续修订须过 Chief。
- **回滚**：两个 commit 各自独立可 revert；panel 是纯增量特性（不动任何现有模块行为），revert 后仓库回到当前 63d99e9 状态，无迁移负担。

---

## 9. 风险与未验证

- **未验证**：前端在 Chrome/Safari/Firefox 近两版的实际渲染（本阶段无实现）；Windows Ctrl+C 退出路径（本机 macOS）；`ThreadingHTTPServer` 在低端机的并发表现（预期无碍，数据量小）；JS 手写量约 600–800 行的工时。
- **风险**：需求 10 节的多任务布局无真实数据——已用合成 fixture 计划缓解；时间戳 UTC 直显需求已明确，前端实现时不得默认 `new Date()` 本地化。
- **E1 勘误待办**：FlowPM 修需求文档 2 节与 A5 数值（105/107 替换 133/79）后，stage 2 的「需求覆盖核对」才能闭环；A3/A4 的数字经本次实测无误。

---

## 10. 实现偏差记录（stage 4 · FlowArch 核对，2026-11-30）

对照本文档核对 FlowDev 的 stage 3+4 实现（工作树未提交版本）。137 用例由 FlowArch 独立复跑确认 OK。

### 已采纳偏差

- **B1（FlowDev 已申报，采纳）**：`timeline.stay.segments` 排序由「按总时长降序」改为**按首次进入顺序**。理由成立——带状图叠加在时间轴下方，时间序语义优先；§4.4 契约示例已同步改写。多任务合并（per_stage_total）不受影响。
- **微差（记录在案，不打回）**：
  - 推进/拦截/通过点用文本字形 `→` `✖` `✔`（POINT_STYLE）而非 SVG 箭头/红钉图形——信息同构，视觉形态简化。
  - 裸 `/timeline` 无 task_id 时自动跳第一个任务——设计外增益，服务「首页一键到达三视图」。
  - 停留带状图 tooltip 与图例含 `entries` 与 `parts_seconds` 分段明细——超出设计的增益。
  - `?focus=` 定位用 `CSS.escape` 防选择器注入——设计未要求，好细节。

### 未申报偏差（B2，留 Chief 裁决）→ **已裁决并修复（2026-11-30）**

- **泳道形态降级**：本文档 §5 与需求 §5 要求「每个 agent 一条纵向泳道、null 归门禁泳道、左侧固定泳道名、**泳道可折叠**」；实现为 lane-chip 标签平铺 + 全局簇时间轴，agent 归属改在簇展开行内（title/「门禁」label），**折叠交互未实现**。核心判据（按时间复盘推进与拦截、原因可展开）已满足，A5 验收不含泳道形态；但需求 §5 交互要点的泳道形态与折叠未落地。FlowArch 建议：接受为 V1 已接受偏差（29 事件规模下 chips+簇可用），或由 Chief 打回 FlowDev 补纵向泳道渲染。
- **Chief 裁决：打回补纵向泳道**（理由：需求白纸黑字的交互要点不能静默降级，先例不可开）。FlowDev 已修复，FlowArch 复核通过（2026-11-30）：`renderSwimGrid` 纵向泳道网格（行=时间步、列=泳道）、null 归「门禁」列、`position:sticky` 左侧固定泳道名与时间列（style.css:114/120/131）、`LANE_COLLAPSED` 列折叠默认全展；Chief 两个不回退项保持（整秒簇展开、focus 定位含折叠列自动展开 + CSS.escape、UTC/本地切换）；注入面仍 0、聚合层零改动、137 用例 OK。格子点击展开**整秒簇**（跨泳道）保留原簇语义，FlowArch 裁定接受——与 §5「同秒事件以簇 + 展开交互呈现」的既有决策一致。

### 纪律项验证（全部通过）

- 注入面零命中：`innerHTML` / `insertAdjacentHTML` / `outerHTML` / `document.write` / `eval` / `new Function` 在 app.js 与 index.html 中均为 0。
- `pyproject.toml` 改动仅 `package-data` 一行，`dependencies` 仍为 `["PyYAML>=6.0"]`（A7）。
- `cli.py` 改动 17 行薄壳（懒加载 import + 转发），符合 §1 边界。
- `/api/meta` 无孤儿可见性等边界外字段（守 Chief「不扩 V1 边界」裁定）。
- violations / checks 明细逐条全文渲染不截断（eventRow 实读确认）。



- `git log --oneline -5` → HEAD `63d99e9`（质量基线 4 commit 已在）+ 未跟踪 `docs/visualization-requirements.md`
- 需求核对探针（两次迭代，第二版修正 A 形状 stage 取事件级）输出：14 states / 51 edges；拒绝边 7 组合计 11 与需求表格逐条一致；阶段停留双源（events 源 / history 源）输出一致：IMPLEMENTING 段 [66,39]、REVIEWING 段 [40,67]、总 660s——由此发现 E1 勘误。
- 接口核对：`grep` 确认 `cli.py` 16 个子命令无 p 前缀冲突；`events.py`/`report.py`/`task_manager.py`/`util.py`/`__init__.py:FRAMEWORK_HOME` 逐一读过；`schemas/event.schema.json` 枚举 16 种 event_type；`pyproject.toml` 现状（dependencies 不动即 A7 基线、coverage source、mypy overrides）。
- 本文为设计文档，无代码改动、未提交、未推送。
