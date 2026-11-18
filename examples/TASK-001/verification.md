# Verification

## Environment

macOS 14.5 / Python 3.12.9 / Qt 6.7.2 / Apple clang 15 / C++17
数据规模：1080p 与 4K 合成帧各 30 秒连续流，2 个消费进程并发。

## Commands

```bash
pytest tests/test_shared_ring.py -q
pytest tests/test_pipe_transport.py -q
python tests/bench/ring_bench.py --resolution 1080p --seconds 30 --consumers 2
python tests/bench/ring_bench.py --resolution 4k --seconds 30 --consumers 2
clang++ -std=c++17 -Wall -Wextra -Werror -fsyntax-only src/ipc/shared_ring*.cpp
```

## Results

| 命令 | 结果 | 关键输出 |
|---|---|---|
| pytest test_shared_ring | PASS | 18 passed, 0 failed, 4.21s |
| pytest test_pipe_transport | PASS | 7 passed（fallback 未回归） |
| ring_bench 1080p | PASS | p50 1.8ms / p99 12.4ms |
| ring_bench 4k | PASS | p50 3.1ms / p99 15.1ms |
| clang++ -Werror | PASS | 0 warning |

## Evidence

```
ring_bench 1080p: frames=900 delivered=900 dropped=0 p50=1.8ms p99=12.4ms
ring_bench 4k   : frames=900 delivered=900 dropped=0 p50=3.1ms p99=15.1ms
pytest: 25 passed in 6.43s
```
ASAN 报告为空（无泄漏）。日志：`.workflow/state/bench-1080p.log`。

## Platform Verification

| 平台 | 方式 | 结果 | 未验证项 |
|---|---|---|---|
| macOS 14.5 | 本机实跑 | 通过 | 无 |
| Windows 11 | 未执行 | 未知 | 命名段权限、跨会话可见性 |

## Known Gaps

Windows 未在真机验证，仅编译通过；不能声明 Windows 可用。
