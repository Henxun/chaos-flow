# chaos-flow

以 **Codex CLI 为执行引擎**、**Git 为变更基础**、**SQLite 为长期项目记忆**、
**风险分级为治理机制**的个人 AI 软件研发工作流。

目标只有一个：你提出开发目标，Codex 自主完成需求分析、代码理解、架构设计、
测试设计、实现、审查和验证；只有高风险决策、重大架构变化和不可逆操作才叫你来。

它不是一个 Prompt 集合将就的个人配置目录，而是一套可版本化、可测试的研发基础设施。

## 30 秒上手

```bash
git clone https://github.com/Henxun/chaos-flow.git && cd chaos-flow
./install.sh --dry-run                     # 先看会做什么
./install.sh                               # 装包 + 铺全局 Codex 资产

cd ~/Projects/CameraStudio
chaos init --with-codex-templates           # 初始化 .workflow/ 与项目级 .codex/.agents
chaos new "实现视频帧跨进程分发" --type feature \
  --tags ipc_protocol_change \
  --criteria "帧不丢;延迟<16ms" \
  --mitigation "refcount 超时回收" \
  --factor architecture_impact=high --factor compatibility=high
chaos status TASK-001                      # 看当前该做什么
```

然后在 Codex 里说目标。`workflow-orchestrator` skill 会驱动整个生命周期；
`chaos` 负责判定阶段能不能过。

## 文档目录

全局 Codex 资产（本仓库 `codex/` → `install.sh` 复制到机器上）：

| 本仓库路径 | 安装到 | 说明 |
|---|---|---|
| `codex/global/AGENTS.md` | `~/.codex/AGENTS.md` | 全局研发规则 |
| `codex/global/config.toml` | `~/.codex/config.toml` | 模型/审批/沙盒/Subagents/MCP |
| `codex/global/agents/*.toml` | `~/.codex/agents/*.toml` | 8 个专项 Agent |
| `codex/skills/*/SKILL.md` | `~/.agents/skills/*/SKILL.md` | 12 个全局 Skill（注意不是 `~/.codex/skills`） |
| `project-templates/` | 项目根（`chaos init --with-codex-templates`） | 项目级 AGENTS.md、`.codex/`、`.agents/skills/` |

## 四个核心概念

| 概念 | 是什么 | 在本仓库里 |
|---|---|---|
| **Agent** | 谁来做 | `codex/global/agents/*.toml`：orchestrator、requirement、repository-explorer、architect、developer、tester、reviewer、qa、memory |
| **Skill** | 怎么做 | `codex/skills/*/SKILL.md`：12 个，按需加载 |
| **Workflow** | 什么时候能做 | `src/chaos_flow/`：状态机、门禁、风险、审批、事件、记忆 |
| **Policy** | 谁能批、什么必须停 | `policies/`、`config/risk-policy.yaml` |

三者不混用。Skill 是提示词，可能被跳过；Workflow 是代码，跳不过。

## Workflow 引擎

```
CREATED → ANALYZING → DESIGNING → TEST_PLANNING → TDD → IMPLEMENTING
        → REVIEWING → VERIFYING → COMPLETED
```

再加异常态：`WAITING_APPROVAL` `NEEDS_REDESIGN` `BLOCKED` `FAILED` `CANCELLED`。

**不是每个任务都跑完十个阶段。** `workflow.flows` 按任务类型给出阶段子集：

| type | 阶段子集 |
|---|---|
| `bugfix` | CREATED → ANALYZING → TDD → IMPLEMENTING → REVIEWING → VERIFYING → COMPLETED |
| `feature` | 全流程 |
| `refactor` | 全流程 |
| `architecture` | 全流程，DESIGNING 后强制 WAITING_APPROVAL |
| `debugging` | CREATED → ANALYZING → IMPLEMENTING → REVIEWING → VERIFYING → COMPLETED |
| `dependency_upgrade` | CREATED → ANALYZING → DESIGNING → TEST_PLANNING → IMPLEMENTING → VERIFYING → COMPLETED |
| `chore` | CREATED → IMPLEMENTING → VERIFYING → COMPLETED |

一个文案小改不需要产出一份架构设计；但涉及 IPC 协议和线程模型的变更，不能跳过设计。

## 产物门禁

阶段 X 的产物必须在**进入 X** 时齐备（`config/workflow.yaml: artifacts.required`）。
门禁检查是确定性的，它只问四个问题：

1. 文件在不在？
2. 空不空？
3. **还留着 `<<FILL>>` 占位符没有？**（复制了模板没填 = 没过）
4. 必需的章节标题在不在？（容忍 `## 1. Background` 这种编号）

它**不评价内容质量**。内容质量由 Reviewer 和你的验收负责。这是刻意的：
确定性的门禁不会因为模型换一种措辞就误判。

模板与门禁必须对齐，`chaos validate` 会校验这一点（快照进测试）。

## 风险分级 R0–R3

**分数** = 六个加权因子 × 权重（合计 100）：

| 因子 | 权重 |
|---|---|
| data_safety 数据安全 | 25 |
| architecture_impact 架构影响 | 20 |
| security 安全影响 | 20 |
| compatibility 兼容性 | 15 |
| reversibility 可逆性 | 10 |
| scope 修改范围 | 10 |

**等级**：0–19 R0，20–39 R1，40–69 R2，70–100 R3。

**硬规则优先于分数，且只能上调。** 一个 15 分的任务只要碰到生产密钥就是 R3：

```yaml
hard_rules:
  - { match: secret_or_signing_key, minimum: R3 }
  - { match: ipc_protocol_change,   minimum: R2 }
```

**R2 不是一律审批。** 只有命中条件（架构基线变更、破坏性兼容、安全边界、不可逆迁移）
才停下；否则带上影响分析与回滚方案自动推进。

| 操作 | R0/R1 | R2 | R3 |
|---|---|---|---|
| 读文件 / 改普通代码 | 自动 | 自动 | 自动 |
| 装新依赖 | 白名单 | 审批 | 审批 |
| 删文件 | 仅任务内可恢复 | 审批 | 审批 |
| git commit | 自动 | 门禁 | 审批 |
| git push | 审批 | 审批 | 审批 |
| 发布 / 生产操作 | 禁止 | 禁止 | 审批 |

## 长期记忆

SQLite + FTS5 + 向量检索，另以 Markdown 文档为事实来源（数据库只是索引）。

```bash
chaos memory create --type Decision --title "帧分发改用共享内存" --content "..."
chaos memory search "共享内存 帧分发"
chaos memory verify mem-xxx --note "已由 design.md 确认"
chaos memory supersede mem-old --by mem-new --reason "协议升到 v2"
chaos memory export
```

- 新记忆默认 `PROPOSED`，有证据才升 `VERIFIED`。内容相同则 `DUPLICATE` 不写入。
- 被新决策取代的记忆标 `SUPERSEDED` 而不是删除，检索默认不返回它。
- 只有 `memory` Agent 有写权限。权限由 **MCP 服务端校验**，不是靠提示词自觉。

作为 MCP server 接入（Codex 的 `~/.codex/config.toml` 已由 `install.sh` 写好）：

```toml
[mcp_servers.chaos_memory]
command = "chaos-memory-mcp"
args = ["--project", "."]
```

## 命令

`examples/` 里是一次真实完整运行的产物，可以在动任何配置前先照着看一遍：
一次真实任务记录、10 次阶段流转、11 次门禁拒绝、两次审查（CHANGES REQUESTED → APPROVED）、
29 条 JSONL 事件，以及填充后的全部阶段文档。

```bash
chaos init [--with-codex-templates]    # 初始化 .workflow/
chaos new "目标" --type bugfix         # 创建任务（自动评分）
chaos list / chaos status <ID>          # 看任务与下一步
chaos gate <ID> [--gate design]         # 跑门禁
chaos next <ID> [--apply]                # 预览/推进下一阶段
chaos transition <ID> <STATE>           # 指定流转（受门禁约束）
chaos risk <ID> --factor k=v --tag t    # 重评风险
chaos approve <ID> --grant|--reject      # 人工审批
chaos report <ID>                       # 交付报告
chaos events [<ID>] [--stats]            # JSONL 事件日志
chaos validate                          # 自检配置/模板/schema/任务文件
chaos template design                   # 输出文档模板
chaos worktree create <ID> <role>       # Git Worktree 隔离
chaos panel [--examples]                # 本地可视化面板（只读，仅绑回环）
chaos memory ...                        # 记忆检索与维护
```

全部命令支持 `--json`（可放在子命令前后）。

## 目录

```
chaos-flow/
├── config/            workflow.yaml · risk-policy.yaml · agent-routing.yaml · memory.yaml
├── schemas/           task / risk / approval / event / memory 的 JSON Schema
├── templates/         八个阶段产物模板（含 <<FILL>> 占位符）
├── policies/          security / git / testing / approval
├── src/chaos_flow/    工作流引擎：state_machine · task_manager · policy/ · memory/ · cli
├── codex/             global/AGENTS.md · config.toml · agents/ · skills/
├── project-templates/ 项目级 AGENTS.md · .codex/ · .agents/skills/ · .workflow/
├── docs/              architecture/ · decisions/
├── tests/             166 个用例（unittest，零额外依赖）
└── install.sh
```

每个项目初始化后长这样：

```
my-project/
├── AGENTS.md
├── .codex/{config.toml,agents/desktop-specialist.toml}
├── .agents/skills/qt-development/SKILL.md
└── .workflow/
    ├── project.yaml
    ├── state/{tasks.db,memory.db,approvals/}
    ├── tasks/TASK-001/{task.yaml,requirement.md,...,acceptance.md}
    ├── logs/events.jsonl
    └── reports/TASK-001.md
```

## Git Worktree 与并行

```bash
chaos worktree create TASK-001 developer   # .workflow/worktrees/TASK-001-developer
chaos worktree create TASK-001 tester
chaos worktree remove TASK-001 developer --delete-branch
```

规则（`config/agent-routing.yaml`）：

- 同一时刻，一个文件只能有一个**写入者 Agent**。
- Reviewer 不得修改被审查代码；Architect 设计阶段不得改业务实现。
- 只读 Agent 不需要 Worktree。
- 文件衔接必须由 orchestrator 确认；主控负责整合分支并重跑完整测试。

**Worktree 只隔离文件树，不隔离端口、数据库、设备和构建产物目录。**
两个 Agent 并行跑测试必须各自声明独占这些资源，否则会互相踩。
（更麻烦的：两个会话会互相 `pkill`，先到自己隔离的端口和目标进程再动手。）

## 执行日志

所有重要事件追加到 `.workflow/logs/events.jsonl`：

```json
{"event_id":"evt-…","task_id":"TASK-001","timestamp":"2026-11-17T14:19:59Z",
 "agent":"reviewer","event_type":"gate.failed","stage":"REVIEWING",
 "artifact":"code-review.md","risk_level":"R2","result":"failure",
 "details":{"code":"review_result_ok","reasons":["审查结论未通过"]}}
```

`chaos events --stats` 统计事件分布、失败次数、审批次数。它回答的不是
“Codex 最后说了什么”，而是“它做了什么、在哪一步失败过”。

## 可视化面板

一条命令起本地只读面板，在浏览器里复盘任务怎么走的、在哪被门禁拦下：

```bash
chaos panel --examples        # 用 examples/ 里的真实运行数据渲染，无需初始化项目
chaos panel                   # 读当前项目的 .workflow/
chaos panel --port 0 --no-open  # 随机端口、不自动开浏览器（适合脚本/远程）
```

三个视图：

| 视图 | 路径 | 看什么 |
|---|---|---|
| **状态机流程图** | `/flow` | 14 个状态节点与 51 条流转边；当前任务位置高亮，被门禁拒绝的边标红并标注次数 |
| **质量看板** | `/quality` | 门禁拒绝统计（按阶段/门禁码）、风险分布、各阶段停留时长 |
| **任务时间线** | `/timeline` | 按时间轴铺开单任务的 29 个事件点：推进、拦截与通过；同秒事件折叠成簇，点开看 `violations/checks` 原文；下方是阶段停留带状图 |

约束：

- **只绑定回环地址。** 只接受 `127.0.0.1` / `::1` / `localhost`，其他主机名直接拒绝退出（exit 2），不监听任何外部接口；服务 GET-only、只读，没有写操作面。
- **零新依赖。** 只用标准库 `http.server`，前端是包内静态资产，不需要 Node 或构建步骤。
- **V1 是静态历史数据面板。** 每次请求重读事件文件，刷新即见最新数据；不做实时事件流推送（tail），也不做多工作流目录对比。
- 数据源为 `examples/` 或当前项目 `.workflow/`；单个 `task.yaml` 解析失败时该任务被跳过，其余任务照常统计，页面顶部黄条列出被跳过的任务与原因。

## 测试

```bash
cd chaos-flow && PYTHONPATH=src python3 -m unittest discover -s tests -q
```

166 个用例，只依赖标准库的 `unittest`（Python 3.10+，SQLite 需带 FTS5）。
`tests/test_cli.py` 与 `tests/test_memory.py` 里的 MCP 用例以子进程方式真跑 CLI 与 MCP server。

## 明确不做的

- 不做会话动态压缩引擎（Context Manager 是独立后续模块，不推翻现有架构）。
- 不做 Web 服务或桌面管理平台（唯一的网络面是只读、仅绑回环的 `chaos panel`）。
- 不评价代码质量，不自动合并，不自动发布。`git_push` 在任何风险等级都要人工批准。
