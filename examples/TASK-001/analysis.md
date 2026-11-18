# Analysis

## Repository Analysis

- 入口：`src/ipc/pipe_transport.cpp` 的 `PipeTransport::send_frame`
- 调用链：`CaptureService::on_frame` → `PipeTransport::send_frame` → `EffectWorker::recv_frame`
- 数据流：采集 → 格式转换 → pipe 写出 → 读端反序列化 → Effect
- 已有测试：`tests/test_pipe_transport.py` 覆盖单帧往返，无并发与压力用例
- 冲突点：`frame_pool` 已有一套 buffer 状态机，共享内存必须复用它 的所有权语义，不能再造一套

实测：pipe 路径单帧 8.0MB，吞吐 300MB/s；30fps 需要 240MB/s，
加反序列化拷贝后约 480MB/s，超出现有上限 → 这就是掉帧的原因。

## Impact

| 区域 | 影响 | 是否需改动 | 风险 |
|---|---|---|---|
| ipc 传输层 | 换实现 | 是 | 高，涉及两进程协议 |
| frame_pool | 复用并扩展 | 是 | 中，所有权语义必须一致 |
| Effect worker | 读取方式改变 | 是 | 中 |
| 打包 | 新增共享内存段命名规则 | 是 | 低 |

## Reuse Opportunities

`frame_pool` 的状态机（FREE/WRITING/READY/IN_USE）可直接复用；
`tests/fixtures/frame_gen.py` 可生成合成帧做压力测试。

## Open Questions

1. 消费端掉队策略默认值？建议 drop-oldest。
2. 环形缓冲容量是否按分辨率自适应？建议固定 64 帧，先测。
