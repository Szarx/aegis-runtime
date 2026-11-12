# 实施方案

复用 reviewed_actions 的永久消费语义，新增独立 action_reconciliations 表，所有追加与原动作共用行锁；以单动作递增 revision 提供并发保护，request_id 重试只在同内容时返回原记录。人工结论始终是独立证据，不更新执行表。

新接口挂在 /api/v1/reviewed-actions/workbench，继承 reviewer 认证、不共享 Trace token。查询投影不含完整参数/HMAC，证据只含 Action 匹配的治理白名单；时间用原始纳秒字符串。页面复用工作台外壳，在审核卡片及主导航提供入口，查询和写入均有超时/取消，写入结果不明先刷新并保留同一提交标识。

迁移事务/advisory lock 保持，旧数据库升级 5；旧 OpenAPI 删除新增路径后需字节等价于 049。不修改原工具/claim/complete 路径。实际 PG 测试覆盖两者竞态、迟到回执及再领拒绝。
