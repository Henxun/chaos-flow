# Technical Design

## 1. Background

pipe 传输在 1080p 下成为瓶颈，需要换成本机共享内存 + 环形缓冲。

## 2. Existing Architecture

`CaptureService` 在工作线程产出帧，经 `PipeTransport` 序列化写出到 pipe；
`EffectWorker` 在自己的进程里读取并反序列化。
`frame_pool` 当前只在单进程内使用，管理一组定长 buffer，状态机为
FREE → WRITING → READY → IN_USE → FREE。所有权规则：写入者负责把 buffer
从 WRITING 推进到 READY；读取者负责在释放时回到 FREE。
跨进程传输是唯一把帧拷出进程的地方。

## 3. Proposed Architecture

新增 `SharedRingTransport` 取代 `PipeTransport`：生产端把帧写入命名共享内存中的
固定槽位环形缓冲，消费端按 `sequence` 水位读取。槽位状态复用 `frame_pool` 的状态机，
但状态字段放在共享内存头部的原子整数里 Holt，避免再引入锁。

## 4. Module Responsibilities

| 模块 | 职责 | 不负责什么 |
|---|---|---|
| SharedRingTransport | 段创建/映射、槽位分配、水位推进 | 帧格式转换 |
| RingHeader | 头部布局、原子状态、容量与 seq | 业务语义 |
| FramePool 扩展 | 提供共享内存后端 | 跨进程信号 |

## 5. Class Design

`RingHeader { uint32_t magic; uint32_t version; uint32_t capacity; uint32_t slot_size; uint64_t write_seq; uint64_t read_seq[4]; SlotMeta slots[64]; }`
`SlotMeta { std::atomic<uint32_t> state; std::atomic<uint32_t> refcount; uint64_t seq; uint32_t bytes; }`

## 6. Interface Definitions

- `bool write_frame(const FrameView&)`：返回 false 表示缓冲满（已按策略丢弃最旧帧）。
- `bool read_frame(FrameView& out, uint64_t& seq)`：非阻塞，返回 false 表示暂无新帧。
- 错误以 `RingStatus` 枚举返回，不跨进程抛异常。

## 7. Data Structures

头部 + 64 个定长槽位；槽位大小按最大分辨率预分配，避免运行时重分配。

## 8. Data Flow

采集线程 → 取一个 FREE 槽位 → 标记 WRITING → memcpy → 标记 READY 并推进 write_seq
→ 消费端轮询 write_seq → 命中则标记 IN_USE、读完 → 标记 FREE。

## 9. Thread and Process Model

生产端单写线程；消费端各自一个读线程，互不阻塞。跨进程只用共享内存 + 原子操作，
不使用信号量，避免 macOS 与 Windows 的语义差异。

## 10. Resource Ownership

共享内存段由生产端创建，在最后一个消费者断开后释放；消费者只映射不创建。
段名带项目前缀与用户 SID，避免多用户冲突。

## 11. Error Handling

- 段创建失败 → 降级回 pipe，并记录一次告警
- 槽位耗尽 → drop-oldest
- 读端超时 → 回收槽位

## 12. Performance Considerations

零拷贝：消费端只在解码时做一次映射，无 memcpy。目标 p99 < 16ms，
基准用 `tests/bench/ring_bench.py`。

## 13. Security Considerations

段名不含用户输入；映射大小固定，越界读由头部校验拦截。

## 14. Cross-platform Compatibility

Windows 用 `CreateFileMappingW`，macOS 用 `shm_open` + `mmap`；
原子操作统一用 `std::atomic<uint32_t>`（两平台均 lock-free）。

## 15. Migration Strategy

保留 `PipeTransport` 作为 fallback，启动参数 `--ipc=ring|pipe` 切换，默认 ring。
头部带 `magic` + `version`，旧版本读端直接拒绝并提示升级。

## 16. Rollback Strategy

参数切回 `--ipc=pipe` 即可回退，无需回滚数据；共享内存段在退出时清理。

## 17. Risks

| 风险 | 触发条件 | 影响 | 缓解 |
|---|---|---|---|
| 槽位泄漏 | 消费端崩溃 | 生产端卡住 | refcount 超时回收 |
| Windows 权限差异 | 多用户会话 | 段创建失败 | 带 SID 命名 + 降级回 pipe |

## 18. Alternatives Considered

| 方案 | 优点 | 缺点 | 为何不选 |
|---|---|---|---|
| 继续优化 pipe | 改动小 | 拷贝无法消除 | 达不到 16ms |
| socket + sendfile | 跨机器可用 | 本机仍要拷贝 | 需求不含跨机 |
