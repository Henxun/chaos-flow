# chaos-flow 架构

## 分层

```
Developer Control Layer        你：目标 · 技术决策 · 风险审批 · 验收标准
        │
Workflow Orchestration Layer   任务状态机 · 阶段调度 · Agent 路由 · 风险判断 · 事件日志
        │                      （本仓库 src/chaos_flow —— 代码，不是提示词）
Knowledge Layer                长期项目记忆：SQLite + FTS5 + 向量检索 + Curator
        │                      （src/chaos_flow/memory）
Capability Layer               Skills / MCP / 脚本
        │                      （codex/skills, project-templates/.agents/skills）
Execution Layer                Codex 主 Agent + Subagents + Git Worktree 隔离
        │                      （codex/global/agents）
Quality & Governance Layer     产物门禁 · 测试证据 · 审批矩阵 · Git 策略
                               （checks.py, policies/, schemas/）
```

## 为什么把编排做成代码

Skill 是喂给模型的指令文本，模型可能跳过、可以绕开、会随上下文漂移。
状态机的"能不能从 REVIEWING 进 VERIFYING"必须是一个**确定的函数返回值**，
而不是模型的判断。所以：

| 关注点 | 落点 | 是否可被模型绕过 |
|---|---|---|
| 阶段流转判定 | `state_machine.py` | 否 |
| 产物门禁 | `policy/artifact_validator.py` | 否 |
| 重试预算 | `state_machine.RETRY_EFFECTS` | 否 |
| 风险评分 + 硬规则 | `policy/risk_engine.py` | 否 |
| 审批权限 | `policy/approval_engine.py` | 否 |
| 治理收紧方向 | `config.py:_merge_hardened` | 否 |
| 记忆写入权限 | `memory/server.py:_check` | 否 |
| 怎么做事 | `codex/skills/*/SKILL.md` | 是（提示词） |
| 谁来做 | `codex/global/agents/*.toml` | 是（提示词） |

## 数据流：一个任务

```
chaos new "目标" --tags ...
  → 风险引擎评分（6 因子加权 → 分数 → 硬规则上调 → 审批判定）
  → .workflow/tasks/TASK-00N/task.yaml（schema 校验后写入）
  → events.jsonl: task.created, risk.assessed, [approval.requested]

每个阶段：
  Agent 按 templates/ 填产物（占位符必须全部替换）
  → chaos gate  → 跑该阶段门禁检查，写 gate.passed / gate.failed
  → chaos next --apply → 校验目标阶段产物齐全 → 流转 → task.transitioned

完成：
  → acceptance / verification 门禁
  → chaos report → .workflow/reports/TASK-00N.md
  → memory 代理 memory.search（去重）→ memory.create（PROPOSED）
```

## 产物门禁的语义

「阶段 X 的产物，在**进入 X** 时就必须齐备」。只校验目标状态，不校验来源。
这与流程图读起来一致：`CREATED → ANALYZING` 要求 `requirement.md` + `analysis.md`
已经写好，因为"需求分析"是走到 ANALYZING 之前的工作。

`code-review.md` 因此属于 `REVIEWING` 状态：审查做完才有结论，结论没写就不能离开审查。

## 记忆检索

```
Score = 0.35·semantic + 0.25·keyword + 0.15·importance + 0.15·confidence + 0.10·recency
```

- `keyword`：SQLite FTS5（优先 trigram 分词器，中文可子串匹配；不可用时回落 unicode61）
- `semantic`：默认 `HashEmbedding`（确定性特征哈希，离线、零依赖、跨机器可复现）。
  它做的是词形近似，不是真语义。需要真语义就换 `embedding.external = "module:callable"`，
  接口不变。
- `SUPERSEDED` / `INVALID` 默认不返回；状态过滤发生在检索之后、排序之前。

## 边界（明确不做）

- 不做会话动态压缩引擎（Context Manager 单独模块，不推翻现有架构）。
- 不做 Web 服务 / 桌面管理平台；`chaos` 是本地 CLI。
- 门禁不评判代码质量，只评判"证据是否存在、结论是否明确"。
