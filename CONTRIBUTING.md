# Contributing to Aegis

先阅读 [README](README.md)、[架构](ARCHITECTURE.md)、[能力边界](docs/capabilities.md) 和 [路线图](ROADMAP.md)。公开源码是早期预览，不代表生产支持或包注册发布。

## Spec 先行

完整功能先建立 `specs/<编号>/spec.md`、`plan.md`、`tasks.md`，需要时增加契约。明确用户场景、行为、失败和信任边界，再实现与验证；按验收编号记录实际结果。不要为凑增量拆分微小任务，不把未验证事项勾选完成。

历史 SPEC 保留当时证据，不用新结果改写旧验收；当前行为在用户文档维护。兼容性变更需说明旧接口与数据影响。第三方资料记录官方来源和版本，外部内容只作参考。

公开后的 SPEC 按完整用户工作流划定范围。需求必须说明目标用户、入口、任务步骤、完成结果和主要失败路径；计划覆盖完成场景所需的接口/存储、SDK、页面、示例、文档与兼容性，适用的层一起交付。单个字段、按钮或接口作为场景中的任务，不以代码行数、文件数或测试数判断交付量。不得为扩大范围拼接互不相关的功能。

用户体验是同一 SPEC 的验收内容：首次使用/空状态、加载反馈、权限与错误、数据不完整/过期、恢复步骤、状态含义、返回导航，以及受影响页面的键盘和窄屏操作。实际运行核心任务并修正发现的问题；无前端的后台功能验证配置、CLI 输出与可操作排障说明。人工新用户体验只有实际参与时才记为已验证。

## 版本与远端同步

每完成一个 SPEC，维护文档、实际验收与 [Unreleased](CHANGELOG.md)，审查后本地提交；每五个 SPEC 常规同步 GitHub。下一批为 051–055，首个编号版本计划 v0.0.1。批次末统一版本/内部依赖，检查实际提交和可达历史、完整回归，快进推送后等待同一提交 CI 通过，再创建不可移动的标注标签与版本说明。日常版本维护不单列 SPEC，完整规则见 [版本维护](docs/versioning.md)。

## 开发环境

Python 3.11+（CI 为 3.12）、Node 22.12+ 或 24+、PostgreSQL 16。创建并激活 venv 后，在根目录执行：

```text
python -m pip install -r requirements-dev.lock
python -m pip install --no-build-isolation --no-deps -e ./sdk/python -e ./policy-engine -e ./runtime -e ./collector
python -m pip check
npm --prefix dashboard ci
```

通过本机环境变量 `AEGIS_TEST_DATABASE_URL` 提供专用测试数据库，允许测试创建/删除独立 schema，不能指向生产。

```text
python scripts/check.py --postgres
python scripts/check_dashboard.py
python scripts/public_check.py
python scripts/repository_check.py --history
```

需要固定候选摘要可用 [snapshot_check](docs/snapshot-check.md)。Node 不在 PATH 时前端检查器接受 `--node`。报告、截图、缓存、venv 与临时文件留在忽略目录，不能用旧报告替代本次验证。

## 实现与评审

Python 使用 src 布局，组件 tests 验证组件，根 tests 验证跨模块行为。SDK 核心不强制框架/模型依赖；Runtime 执行工具，Dashboard 不执行工具、不直接访问数据库。输入输出默认不进遥测；审批完整参数、永久领取和未知结果边界不得弱化。

按变更选择验证：适配器检查返回/异常/取消和上下文，Exporter 检查队列/超时/重传，Runtime 用副作用计数证明拒绝和重复恢复不执行，页面检查实际工作流与窄屏。纯文档无需增加空洞业务测试。

PR 描述包含具体问题、最终行为、验证范围和剩余限制。普通问题通过 GitHub Issues / PR 讨论；安全问题按 [安全说明](SECURITY.md) 私下报告。请勿提交真实凭证、业务轨迹、审批参数、checkpoint、本机配置或下载缓存。

贡献采用 [Apache-2.0](LICENSE)，第三方材料保持各自许可证与署名。本仓库未另设 CLA。
