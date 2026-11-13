# 方案

新增独立 DurableSpanProcessor，复用 activity/diagnostics 外观；持久模式不创建内存批队列，不先经过丢失窗口。每行存一个官方编码的 OTLP 请求和 SHA256，单连接受 Condition 保护，线程不持锁进行网络 I/O。DELETE 仅发生于完整有效且无 partial_success 拒绝的确认后；重复原始 Trace/Span 由 Collector 现有主键去重。

独占 OS 文件锁跨进程自动释放，SQLite DELETE journal + FULL 同步，启动 integrity_check 与 schema/binding 检查。逻辑容量按 protobuf 字节/条数限制，SQLite 页数另设上限以限制文件增长。未知/认证/协议错误分类固定不包含异常正文。恢复计数属于本进程；待发送为当前磁盘存量。

原七项 diagnostics 字段保持。新增 sdk.delivery_diagnostics 与健康可选 delivery 字段，不修改原健康 OpenAPI 形状（手动 JSON 解析）；前端严格验证可选快照并给出操作建议。先冻结需求，再实现/故障测试与完整回归。
