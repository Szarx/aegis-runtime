# 本地数据维护

适用于本地 PostgreSQL 部署。运维人员在 Dashboard 选择“数据维护”，使用当前工作区的查询凭证查看迁移进度、Span 表占用、最早接收时间和最近一次清理。可从终端查看完整预检和近期回执。实际清理、备份与恢复使用 Collector 主机上的 CLI。

## 确认目标和迁移

在已安装 Collector 的环境中运行以下命令。通过本地环境设置 `AEGIS_DATABASE_URL`，自定义 schema 时同时设置 `AEGIS_DB_SCHEMA`。Compose 的默认库为 `aegis`，默认回环端口为 5433；运行 `docker compose port postgres 5432` 可核对实际映射。CLI 与本实例使用相同数据库配置。

```text
python -m aegis_collector maintenance status
```

检查输出中的 `database`、`schema`、`applied_versions` 和 `expected_versions`。`uninitialized` 表示未找到本 schema 的迁移记录，`migration_required` 表示可识别的旧版本，`unsupported_schema` 表示未知版本或迁移缺号。确认安装和目标后按现有流程运行 `python -m aegis_collector migrate`，Compose 则重建并启动 Collector。状态检查可以在现有 Trace 查询尚未就绪时运行。数据库连接与权限故障请在相同终端核对。

迁移 6 增加两个维护表和三个索引。现有 Span 和审批按原记录保留；索引建立期间会争用写锁，有较多记录时安排在低流量时段。清理和恢复需要数据库写权限。查询凭证不授权数据库操作。

## 从预览到清理回执

先按下一节建立备份。以下日期是示例，运行前替换为要保留的截止日。清理以 Collector 接收时间为准，只有所有 Span 都早于该日 UTC 零点的 Trace 可入选。

```text
python -m aegis_collector maintenance retention-preview --before 2026-10-01 --limit 100
```

预览选择一个批次，最多 500 条 Trace 和 10,000 个 Span。确认报告中的数据库名、schema、截止日期和以下计数。超过 10,000 个 Span 的单条 Trace 保留，并计入 `oversized_traces`。

| 输出 | 含义 |
| --- | --- |
| `trace_count`、`span_count` | 本次选中的整条 Trace 和 Span 数 |
| `protected_traces` | 早于截止日期且被审批引用，或包含动作 ID / 治理 Span 的 Trace 数 |
| `eligible_traces` | 早于截止日期且未受前述保护的 Trace 数，包含超大和本批未选中的记录 |
| `id`、`expires_at` | 可提交的预览 ID 与 15 分钟有效期。无选中条目时没有 ID |

核对后，将预览报告里的 UUID 填入第一个命令。成功会输出 `applied` 及实际删除计数。刷新 Dashboard 核对，或查询近期回执。

```text
python -m aegis_collector maintenance retention-apply --confirm PREVIEW_UUID
python -m aegis_collector maintenance retention-history --limit 20
```

同一 ID 的成功提交可安全重查。遇到 `preview_changed` 或 `preview_expired`，重新预览后确认。遇到 `database_busy`，等写入平稳后重试；命令使用短时拿锁，清理事务失败或中断时删除和回执一起回滚。已存在的审批绑定、审批、回执、处置记录和治理 Trace 保留。提交后新到达的遥测可以进入 Collector，已清理的早期节点可能成为缺失父节点。排查仍在导出的宿主时，可先查看“运行与采集健康”。PostgreSQL 会复用删除形成的空闲空间，文件和宿主卷不一定立即缩小。

## 建立并校验备份

在本机私有目录创建新备份。将 `artifacts/backup-first` 改成一个尚不存在的目录，父目录须已存在。

```text
python -m aegis_collector maintenance backup --output artifacts/backup-first
python -m aegis_collector maintenance backup-check artifacts/backup-first/backup.aegis.zip
```

备份从同一只读 PostgreSQL 快照流式导出 Span、审批、执行状态、处置和已提交清理记录。支持 2 GiB 未压缩表数据。包里保存每张表的行数和 SHA-256；`backup-check` 可脱离数据库检查包格式、大小、行数和摘要。中间文件只在成功结束后改为正式包名。请保存可验证的完整包和对应源码版本；已有目录不会被覆盖。

包是应用数据，可能包含宿主披露的审批参数和人工核验文字。用受访问控制的本机路径和备份介质，保留 Windows 目录 ACL 或相应系统的文件权限。摘要用于检查意外损坏，备份来源和保管由操作者确认。SDK 本机队列、图 checkpoint、策略文件、运行心跳、账号配置和外部业务数据使用各自的备份流程。

## 在独立 PostgreSQL 中核对恢复

用与备份版本匹配的 Collector，并新建一份空的 PostgreSQL 数据库。Compose 示例从模板库创建隔离数据库；普通 PostgreSQL 也可由管理员执行同名操作。

```text
docker compose exec postgres createdb -U aegis --template=template0 aegis_recovery_first
```

将 `AEGIS_RESTORE_DATABASE_URL` 设为这份空库的连接串，数据库名须以 `aegis_recovery_` 起头。恢复从备份读取 schema 名，使用仓库迁移建表，按固定表导入数据并校验行数。它不会使用普通的 `AEGIS_DATABASE_URL` 作为恢复目标。再次恢复需要另一份空库。

```text
python -m aegis_collector maintenance restore artifacts/backup-first/backup.aegis.zip --confirm-database aegis_recovery_first
```

成功后用独立 Collector 进程和回环端口读取副本。此时为该进程单独设置 `AEGIS_DATABASE_URL` 和恢复输出的 `schema`；按需要设置新的本机查询/审核凭证，再运行 `python -m aegis_collector serve --port 8011`。开发 Dashboard 可用 `AEGIS_COLLECTOR_URL` 指向此回环实例，打开“数据维护”确认“只读恢复副本”，再核对已知的 Trace、审批和处置。恢复不需要把业务宿主切到副本。

恢复与数据库写保护同一事务提交。检索中会保留快照所记录的审批状态；即使某一项在快照中显示已批准且未领取，副本仍拒绝新的领取。只读副本用于排查，外部业务动作是否执行仍需查业务系统。数据库管理员权限仍由 PostgreSQL 管理。备份技术依据见 [PostgreSQL COPY](https://www.postgresql.org/docs/16/sql-copy.html) 与 [事务和表锁](https://www.postgresql.org/docs/16/explicit-locking.html)；实际验收见 [SPEC-053](../specs/053-data-lifecycle/tasks.md)。
