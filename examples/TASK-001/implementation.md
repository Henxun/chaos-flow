# Implementation

## 改动摘要

- 新增 `src/ipc/shared_ring.cpp` / `.h`：RingHeader 布局、槽位分配、seq 推进
- 新增 `src/ipc/shared_ring_transport.cpp`：平台分支（macOS shm_open / Windows CreateFileMappingW）
- `frame_pool` 增加共享内存后端开关，复用原状态机
- 启动参数新增 `--ipc=ring|pipe`，默认 ring

## 与设计的偏差

1. 设计写"不使用信号量"，实现中 macOS 上等待 FREE 槽位用了 1ms 退避轮询而非条件变量，
   仍无信号量，但比设计描述的"纯轮询"多一层退避，避免空转占核。
2. 原计划 64 槽位固定，实测 8K 下单帧 33MB 太大，改为按启动时最大分辨率推导容量，
   上限仍是 512MB。

## 未解决

- Windows 跨会话可见性还没在真机验（CI 只跑单会话）。
