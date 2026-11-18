# Git Policy

## 基本

- 改动前先 `git status`，保留工作区里与任务无关的改动。
- 不 force push，不改写已共享历史，不在无授权时合并。
- 提交信息用中文或英文均可，但必须说明「为什么」，不只是「改了什么」。

## 自动化的边界

本项目默认 `auto_commit: false`、`auto_push: false`、`auto_merge: false`。
项目配置只能关闭，不能打开（`chaos_flow/config.py` 会拒绝打开尝试）。

即使开启了 `auto_commit`，Agent 也只在：

- 门禁全绿，
- 审查结论为 `APPROVED`，
- 验证证据已写入 `verification.md`

这三者同时成立时提交。

## 分支与 Worktree

- 并行任务用 `chaos worktree create <TASK-ID> <role>`。
- 一个文件在同一时刻只能有一个写入者。
- Worktree 只隔离文件树，不隔离端口、设备、数据库；这些由任务自己声明独占资源。
- 主控负责整合分支，并在整合后重跑完整测试。

## 禁止

- 提交 `.env`、密钥、证书、本地数据库。
- 提交与任务无关的格式化噪音。
- 用 `git add -A` 扫进不确定的文件。
