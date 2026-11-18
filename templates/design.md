# Technical Design

> 填写说明：把每一节的 `<<FILL>>` 换成你的实际内容，全部替换掉才算完成（门禁会检查残留占位符）。

> 由 Architect Agent 填写。只读分析 + 设计，不改业务代码。

## 1. Background
<<FILL>>

## 2. Existing Architecture
<<FILL>>

必须描述当前真实实现（模块、边界、数据流），用来证明设计不是凭空造出来的。

## 3. Proposed Architecture
<<FILL>>

方案总体形态，以及与现状的差异。

## 4. Module Responsibilities
<<FILL>>

| 模块 | 职责 | 不负责什么 |
|---|---|---|
|  |  |  |

## 5. Class Design

关键类/结构体的字段与方法签名。

## 6. Interface Definitions
<<FILL>>

对外与内部接口契约：参数、返回值、错误、版本兼容策略。

## 7. Data Structures

## 8. Data Flow
<<FILL>>

从入口到落地的完整路径，含失败分支。

## 9. Thread and Process Model
<<FILL>>

线程/进程边界、消息传递、同步原语、阻塞点。

## 10. Resource Ownership
<<FILL>>

每个资源（线程、句柄、共享内存、GPU 上下文、连接）由谁创建、谁释放、异常时如何回收。

## 11. Error Handling
<<FILL>>

错误分类、传播方式、重试策略、用户可见行为。

## 12. Performance Considerations

预期量级、基准方式、退化风险。

## 13. Security Considerations

输入校验、权限、敏感数据、外部写入。

## 14. Cross-platform Compatibility
<<FILL>>

Windows 与 macOS 的差异点，以及各自的验证方式。

## 15. Migration Strategy
<<FILL>>

旧数据/旧协议/旧调用方如何迁移，是否需要版本字段。

## 16. Rollback Strategy
<<FILL>>

出问题时如何回退，回退是否可逆。

## 17. Risks
<<FILL>>

| 风险 | 触发条件 | 影响 | 缓解 |
|---|---|---|---|
|  |  |  |  |

## 18. Alternatives Considered

| 方案 | 优点 | 缺点 | 为何不选 |
|---|---|---|---|
|  |  |  |  |
