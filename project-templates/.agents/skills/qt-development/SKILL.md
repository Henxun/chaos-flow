---
name: qt-development
description: PySide6/Qt development in this project — threading, signals, widget lifetime and UI test patterns.
---

# Qt Development (project-specific)

## Objective

Change Qt UI and worker code without breaking thread safety or widget lifetime.

## Project Facts

- UI 与 worker 的边界：见 `docs/architecture/ui-worker-boundary.md`
- 阻塞操作的允许清单：见下方 Allowed Blocking
- pytest-qt 夹具：`tests/conftest.py` 的 `qtbot`

## Allowed Blocking

只在 worker 线程里允许阻塞调用（文件 IO、FFmpeg、网络）。
UI 线程只允许纯计算小于 8ms 的操作。

## Execution Steps

1. 确认改动落在哪一侧（UI / controller / service / worker）。
2. 跨线程只用 signal/slot 或队列，不用共享可变状态。
3. worker 必须有明确的启动、停止、join 路径。
4. 用 `qtbot.waitSignal` 做异步断言，不用 `sleep`。
5. 新 UI 行为必须有 pytest-qt 用例。

## Constraints

- 不得在 worker 里直接操作 QWidget。
- 不得引入新的线程原语（如自建 lock）绕过既有模式。
- 不得为了测试通过而把等待超时放宽到无意义的值。

## Output Artifacts

代码改动 + pytest-qt 用例 + 若涉及生命周期则补 verification 记录。

## Quality Criteria

- 关闭窗口时没有未 join 的 worker。
- 异步断言不依赖固定 sleep。
- 无跨线程直接 widget 访问。

## Failure Handling

若既有架构无法支持需求（例如需要新的进程边界），停止并回到 design 阶段，
不要在实现里临时造一层架构。
