# Changelog

记录用户可感知变化、兼容影响和验收入口；历史过程见 SPEC，不逐项复制内部实现步骤。

## Unreleased — 计划 v0.0.1

下一次常规交付在 SPEC-051–055 完成并验收后。当前尚未创建版本标签或 GitHub Release。

- 建立从 v0.0.1 开始的版本约定；每五个 SPEC 常规同步一次远端，逐个 SPEC 本地提交。
- 版本与同步审查纳入日常交付，不单列 SPEC；具体规则见 [版本维护](docs/versioning.md)。

### 已有源码预览基线

2026-11-06，SPEC-050 已将 SDK、Runtime、Policy、Collector、Dashboard、合成示例和历史 SPEC 整理为 Apache-2.0 公开源码预览。基础能力、502 项本机回归、真实 PostgreSQL、三项远端 CI 与干净源码三服务验收见 [050](specs/050-public-preview/tasks.md)。

该基线没有编号标签。现有组件的 0.1.0.dev0 / 0.1.0-dev.0 是旧开发占位值，首个编号发布前统一调整为 0.0.1 并重新验收安装。后续变化从此基线累计；本节不代表 051–055 已实现。
