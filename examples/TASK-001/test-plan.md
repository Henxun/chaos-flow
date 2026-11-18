# Test Plan

## Test Scope

覆盖 SharedRingTransport 的单帧往返、并发多消费者、缓冲写满丢弃策略、
消费端崩溃后的槽位回收，以及降级回 pipe 路径。不覆盖 Effect 算法正确性。

## Test Environment

macOS 14.5 / Python 3.12.9 / Qt 6.7.2 / C++17；Windows 由 CI 覆盖（见 Known Gaps）。

## Unit Tests

| 用例 | 输入 | 预期 |
|---|---|---|
| write_read_roundtrip | 单帧 8MB | 读到的 seq 与字节一致 |
| write_full_drop_oldest | 连续写 70 帧，容量 64 | 最早 6 帧被丢弃，write_seq 连续 |
| header_magic_check | 篡改 magic | 读端返回 RING_BAD_MAGIC |

## Integration Tests

- 生产进程 + 2 个消费进程同时跑 60 秒，帧率 30fps 稳定
- 消费端 kill -9 后，生产端 3 秒内回收槽位并继续出帧

## Boundary Tests

- 帧大小等于槽位上限、超出上限
- 容量为 1 的退化配置

## Failure Tests

- 段创建失败（权限不足）→ 降级 pipe 且只告警一次
- 全部槽位 IN_USE（消费者挂起）→ drop-oldest 不阻塞

## Concurrency Tests

4 个消费者并发读，检查无重复 seq、无读到半写帧。

## Resource Lifecycle Tests

循环创建/销毁 transport 200 次，检查 fd 与共享内存段数量不增长。

## Platform Tests

Windows：命名段权限、跨会话可见性。macOS：shm_open 名称长度限制。

## UI Automation Tests

不涉及 UI，本任务无 UI 改动。

## Screenshot Tests

不涉及。

## Regression Tests

`tests/test_pipe_transport.py` 全量保持绿（fallback 路径不能坏）。

## Expected Results

- 单元与集成测试全绿，0 failure
- 1080p@30fps 连续 60 秒，p99 延迟 < 16ms
- 资源回收用例中段数量在末次循环后回到基线
