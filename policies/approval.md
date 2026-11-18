# Approval Policy

## 谁能批准

只有用户本人。Agent 之间不得互相批准，也不得「推定」用户批准。

## 何时必须停

- 风险等级 R3：无条件停。
- R2 且命中条件（架构基线、破坏性兼容、安全边界、不可逆迁移）：停。
- 操作级矩阵要求 `approve`：停（例如 `git_push` 在任何等级都要批准）。
- 自动化模式（非交互）遇到需要审批的动作：**让任务失败并暂停**，不得绕过、
  不得降级为自动执行。

## 如何申请

```
chaos approve <TASK-ID> --grant          # 批准
chaos approve <TASK-ID> --reject --note '理由'   # 驳回
```

审批记录落在 `.workflow/state/approvals/<TASK-ID>.json`，含申请人、时间、
理由、等级、操作和结论，并同时写 `approval.requested` /
`approval.granted` / `approval.rejected` 事件。

## 驳回之后

任务停在 `WAITING_APPROVAL`，不得继续。
责任人需要回到 `DESIGNING` 修改方案并重新申请。
