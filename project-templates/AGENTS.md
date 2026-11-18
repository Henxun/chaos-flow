# Project Engineering Rules

> 放进项目根目录。这是示例（跨平台桌面音视频项目），按你的真实技术栈改写，
> 但保留结构：技术栈 / 架构边界 / 线程 / IPC / 资源 / 平台 / 测试 / 打包 / 完成定义。

## Project Overview

This project is a cross-platform desktop application.

Primary technologies:
- Python 3.12
- PySide6
- C++
- pybind11
- FFmpeg
- Nuitka
- Windows and macOS

## Architecture

Follow the existing architecture.

Typical boundaries:
- UI
- Application Controller
- Business Services
- Worker Threads
- Worker Processes
- Native SDK
- OS Integration

Do not introduce new architectural layers without justification.

## Threading

- Never block the UI thread.
- Use explicit worker lifecycle management.
- Synchronize shared state.
- Avoid implicit cross-thread widget access.
- Ensure safe shutdown.

## IPC

- Document message formats.
- Define ownership of shared memory.
- Define buffer states.
- Handle producer and consumer failures.
- Validate process restart behavior.

## Resource Management

Explicitly manage:
- QThread
- QProcess
- Shared memory
- GPU resources
- FFmpeg contexts
- Native handles
- Camera extensions

## Platform Compatibility

All relevant changes must consider:
- Windows
- macOS

Do not assume platform APIs behave identically.
Declare which platform you actually ran on; the other is unverified until CI proves it.

## Testing

Use:
- pytest
- pytest-qt
- Static analysis
- Native build tests
- UI automation
- Screenshot validation

## Packaging

Verify Nuitka packaging and runtime dependencies when packaging-related behavior changes.

## Definition of Done

- Design matches implementation.
- Tests cover changed behavior.
- No critical review findings.
- Required platform verification completed.
- Resource cleanup verified.
- Documentation updated.
