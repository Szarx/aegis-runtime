# Changelog

记录用户可感知变化、兼容影响和验收入口；历史过程见 SPEC，不逐项复制内部实现步骤。

## Unreleased

## 0.0.1 · 2026-12-21 · 早期预览

本批覆盖 SPEC-051–055。发布状态以 [GitHub Releases](https://github.com/Szarx/aegis-runtime/releases) 为准。

- 增加 [OpenAI Agents SDK 可选集成](examples/openai-agents/README.md)。单 Agent 本地工具可观测与拦截，附无密钥用例、独立环境预检和官方模板复核步骤。与原版客户端依赖分开安装。
- 增加单轨迹诊断、证据跳转、树分页和 CLI 重复阈值。预览边界与分套验收见 [055](specs/055-agent-integration/tasks.md)。
- 支持[动作核验与处置](docs/action-workbench.md)、[可选持久采集与恢复](docs/durable-delivery.md)、[本地维护、备份和独立恢复](docs/data-maintenance.md)。升级旧库请先核对备份，再应用迁移 5、6。审批和已消费的执行权不会随 Trace 清理重置。
- Python 组件和 Dashboard 统一为 0.0.1。由旧开发版升级时建议重建虚拟环境，避免版本占位值影响依赖解析。

- 增加 [Trace Lab](docs/trace-lab.md)。离线单文件可直接打开 SDK JSONL，在线工作台可跨页选择两条运行。新增命令行阈值检查与合成退款示例，复用已有查询 API，无需迁移。
- 建立从 v0.0.1 开始的版本约定；每五个 SPEC 常规同步一次远端，逐个 SPEC 本地提交。
- 版本与同步审查纳入日常交付，不单列 SPEC；具体规则见 [版本维护](docs/versioning.md)。
- 051–055 按完整工作流交付，每项验收首次使用、状态阅读、错误恢复与实际页面操作。进度见 [路线图](ROADMAP.md)。

### 已有源码预览基线

2026-11-06，SPEC-050 已将 SDK、Runtime、Policy、Collector、Dashboard、合成示例和历史 SPEC 整理为 Apache-2.0 公开源码预览。基础能力、502 项本机回归、真实 PostgreSQL、三项远端 CI 与干净源码三服务验收见 [050](specs/050-public-preview/tasks.md)。

该基线没有编号标签。0.1.0.dev0 / 0.1.0-dev.0 是当时的开发占位值。

- SPEC-051（已验证，本地待批次同步）：动作检索、跨 Trace 证据、持久追加核验与冲突提示；新增迁移 5，执行授权保持独立。

- SPEC-052（已验证，本地待批次同步）：可选本机持久 OTLP 队列、重启续传、失败分类和健康页恢复指引。

- SPEC-053 增加数据维护页与迁移 6。操作者可核对存储和迁移、预览并确认整条 Trace 清理、验证数据备份并建立拒绝审批写入的独立恢复副本。使用与验收见 [维护手册](docs/data-maintenance.md)。
