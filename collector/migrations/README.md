# 数据库迁移位置

SQL 随 Collector Python 包分发，唯一维护位置为 [storage/migrations](../src/aegis_collector/storage/migrations)。001–005 建立追踪、模型、审批、领取及处置记录，[006_maintenance.sql](../src/aegis_collector/storage/migrations/006_maintenance.sql) 加入本地维护状态、清理回执和查询索引。

仓库根目录配置 `AEGIS_DATABASE_URL` 后执行 `python -m aegis_collector migrate`；启动时也可用 `serve --migrate`。readiness 要求完整的 1–6 版本记录。升级前运行 `python -m aegis_collector maintenance status`。迁移持有事务与 advisory lock，遇到不支持的记录回滚。运维及恢复见[维护手册](../../docs/data-maintenance.md)。
