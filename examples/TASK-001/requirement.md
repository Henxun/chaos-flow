# Requirement

## Background

采集进程与 Effect 处理进程之间目前用 pipe 传视频帧。1080p 单帧约 8MB，
pipe 峰值吞吐约 300MB/s，满负荷时帧率从 30fps 掉到 18fps，并且拷贝占用一个核。

## Problem

传输成为瓶颈：拷贝次数多、延迟抖动大（p99 从 12ms 升到 47ms），
高分辨率下无法维持实时。

## Goals

- 1080p@30fps 下帧分发 p99 延迟 < 16ms
- 单帧零拷贝（只在消费端做一次映射）
- 消费端异常退出不影响生产端继续出帧

## Non-Goals

- 不做跨机器传输（仅本机进程间）
- 不改 Effect 算法本身operating institutions
- 不新增 macOS / Windows 之外的平台

## Functional Requirements

| 编号 | 需求 | 优先级 | 备注 |
|---|---|---|---|
| FR-1 | 生产端写入共享环形缓冲，消费端按序号取帧 | must | 支持多消费者 |
| FR-2 | 消费端掉队时丢弃最旧帧而不是阻塞生产端 | must | 策略可配置 |
| FR-3 | 进程重启后自动重建共享内存段 | must | 带残留清理 |

## Non-Functional Requirements

- 内存上界：环形缓冲固定 64 帧，约 512MB 上限
- 启动耗时增加 < 50ms
- Windows 与 macOS 行为一致

## Constraints

Python 3.12 + PySide6 + pybind11 + C++；Nuitka 打包；两平台都要过。

## Dependencies

- 现有 `ipc/pipe_transport.cpp`
- `frame_pool` 已存在的 Buffer Pool 状态机

## Acceptance Criteria

- AC-1 帧不丢
- AC-2 1080p p99 延迟 < 16ms

## Risks

共享内存生命周期管理容易泄漏；Windows 上命名段权限差异。

## Assumptions

| 假设 | 依据 | 若不成立的影响 |
|---|---|---|
| 消费端数量 ≤ 4 | 现有架构只有 Effect + 预览两路 | 需要扩环形缓冲容量 |
