# examples/ —— 一次真实的完整运行

这不是手写编造的演示数据。这些文件是 `chaos` 在本地一个临时项目目录里跑完
TASK-001（「视频帧跨进程分发：pipe 改共享内存环形缓冲」）之后原样拷出来的。

## 里面有什么

| 文件 | 说明 |
|---|---|
| `TASK-001/task.yaml` | 任务元数据：risk、execution、10 条 history |
| `TASK-001/requirement.md` … `acceptance.md` | 8 个阶段的产物 |
| `events.jsonl` | 29 条 JSONL 事件（含门禁失败的完整输出） |
| `TASK-001.report.md` | `chaos report` 生成的交付报告 |

## 这次运行的真实轨迹

```
CREATED → ANALYZING → DESIGNING → TEST_PLANNING → TDD → IMPLEMENTING
                                                         ↓
                                                       REVIEWING ← 第一轮
                                                         ↓ CHANGES REQUESTED
                                                       IMPLEMENTING ← 返工（review_cycles 1/3）
                                                         ↓
                                                       REVIEWING → VERIFYING → COMPLETED
```

风险判定：`compatibility=high` + `ipc_protocol_change` → 加权 60 分（R2），
硬规则把等级抬到 R2，未命中条件审批，所以自动推进；`mitigation` 两条是必填。

## 门禁在这条路上拒绝过 11 次

| 次 | 拒绝原因 |
|---|---|
| 1 | `requirement.md` / `analysis.md` 缺失 |
| 2–5 | 从模板原样复制，`<<FILL>>` 还在 |
| 6 | `thresholds` 文本只有 394 字符，低于 400 |
| 7 | `design.md` 缺 `Data Flow`（合并写了「7-8.」） |
| 8–9 | `code-review.md` 缺失 |
| 10 | review 结论是 `CHANGES REQUESTED` |
| 11 | 验收覆盖表没覆盖 AC-2（空格差异导致短期不匹配） |

每一次 `gate.failed` 都带完整原因，落在 `events.jsonl` 里。这就是"不能只知道自己最后说了什么"的意思。

## 复现

```bash
mkdir cf-run && cd cf-run && git init -q
chaos --root . init --project-id demo
chaos --root . new "…" --tags ipc_protocol_change --criteria "…"
# 按 templates/ 写产物，然后
chaos --root . next TASK-001 --apply
chaos --root . gate TASK-001
```

## 注意

`examples/` 里的路径来自本地临时目录，不是你的机器。
`test-plan.md` 里引用的 `tests/test_shared_ring.py` 等文件属于**该示例项目**的设想，
不是本仓库的文件 —— 本仓库的测试在 `tests/test_*.py`（56 个）。
