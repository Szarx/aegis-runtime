# 持久采集与恢复

默认 SDK 仍使用内存队列。需要保存已经结束、等待发送的遥测时，在 OTLP 初始化时显式提供本机目录：

```python
sdk = aegis.init("my-agent", endpoint=collector_url + "/v1/traces",
                 headers={"Authorization": "Bearer " + trace_token},
                 durable_path="artifacts/my-agent-queue",
                 max_queue_size=1024, durable_max_bytes=16 * 1024 * 1024)
sdk.start_health_reporting(collector_url + "/v1/health", token=trace_token)
```

需要 SDK 的 otlp 可选依赖。持久通道仅使用显式 endpoint / headers，不继承 OTEL_* 凭证或系统 HTTP 代理；远程连接使用 HTTPS。不能和 JSONL / 自定义 exporter 一起使用；批大小配置保留原验证，持久模式逐条发送原始 OTLP 请求。每次 on_end 同步 SQLite 事务（FULL），会增加本地 I/O 和有限锁等待；采集失败计数并丢弃该条，不改变原业务返回值/异常。

## 确认与重启

持久化成功的记录只在收到可解码的完整 OTLP 200 确认、且无 partial_success 拒绝后删除。网络/408/429/5xx 按 1、2、4…最多 30 秒间隔重试；丢确认可能重复发送，Collector 按原 Trace/Span 主键去重。它是至少一次遥测传输，不提供业务副作用恰好一次。

相同服务名与完整 endpoint 绑定同一目录；重启会发送原有记录，不运行原函数。更换服务/目标会拒绝打开旧队列；不能通过改目标将旧数据误发到其他系统。凭证只存在进程内，修正 token 后可用相同服务/目标/目录重启。

目录仅允许一个活跃进程，OS 锁在进程退出后释放。SDK shutdown 有界，超时可能仍有网络线程持锁；保留 SDK handle 再等待关闭，确认旧进程退出后才能重启。不能通过删除 owner.lock 绕过独占。不同进程/服务使用独立目录，不支持网络文件系统、fork 后共用实例或跨机器共享。

flush 等待待发送清零；瞬时网络故障恢复后可成功，不因历史重试永远返回失败。但本进程出现容量丢弃/存储写入失败时仍返回 false，必须看累计诊断。shutdown 可返回 false 并保留积压，这不是已持久记录被删除。运行中/落盘前的 Span、容量拒绝、磁盘故障不具备零丢失保证。

## 查看与排障

`sdk.delivery_diagnostics()` 返回存量条数、protobuf 逻辑字节数、容量、恢复条数、写入失败、暂停类别与重试倒计时。原七项 `diagnostics()` 字段保持，accepted 包含本次恢复的条数，待发送和已确认之和一致；历史累计计数只属于当前 SDK 进程。

健康上报增加可选 delivery 快照，“运行与采集健康”页展示相同分类及下一步。健康本身仍是 Collector 单进程的最近快照，可能过期；不上传目录、凭证、异常正文或队列内容。老版本 SDK 的无 delivery 心跳继续可读；新 SDK 配新 Collector 才能上报扩展字段，旧 Collector 会拒绝该额外字段，遥测队列本身不受心跳失败影响。

| 类别 | 行为与处理 |
| --- | --- |
| network | 保留积压、退避重试；检查网络与 Collector 就绪 |
| authentication | 暂停；核对 Trace token，修正后关闭旧 SDK 并重启，保留目录 |
| protocol / rejected | 暂停；核对 endpoint、代理、映射和服务版本。不要循环强制重发 |
| capacity | 新条目被丢弃并累计计数；恢复发送或下次启动合理扩大容量 |
| storage | 写入失败会丢弃新条目；读取/删除失败暂停。检查磁盘与权限，保留文件 |
| corrupt | 检查和校验失败；保留目录隔离调查，不自动删库、清空或重建替代 |

启动坏库、绑定不符、容量比已有积压小、目录被占用会失败闭锁。行校验失败在发送前暂停。默认逻辑上限 16 MiB / 1024 条，单记录不能超过剩余逻辑容量；SQLite 主库另有页数上限，约两倍逻辑容量加固定开销（最小 256 KiB），临时回滚 journal 仍可能需要另一份主库空间。不是整个磁盘的配额。满盘测试不使用真实系统盘填充，而对专用 SQLite 设置页上限。

队列保存将要导出的 protobuf，默认模型/工具输入输出不采集；应用自己添加的属性可能敏感。目录不含 exporter 凭证，但需要宿主设置适当 ACL、加密/备份和保留策略。类 Unix 新目录请求 0700，Windows 权限由宿主管理。不要把目录、SQLite/journal、原始队列或备份提交到 GitHub。

## 合成恢复配方

先在本机设置 AEGIS_API_TOKEN。Collector 不可达时执行下列命令，会保留队列并返回非零；启动同一地址的 Collector 后使用第二条命令：

```text
python examples/durable-delivery/agent.py --endpoint http://127.0.0.1:8000/v1/traces
python examples/durable-delivery/agent.py --endpoint http://127.0.0.1:8000/v1/traces --recover-only
```

第二次 business_calls 为 0，只重传原记录。可加 `--health-endpoint http://127.0.0.1:8000/v1/health` 查看队列快照；短进程不保证最后一次心跳送达，持续宿主中按周期观察。返回非零先阅读诊断，不重复运行第一条来“修复”旧业务。完整验收见 [SPEC-052](../specs/052-durable-delivery/tasks.md)。
