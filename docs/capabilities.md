# 当前能力与限制

当前源码基线包含 SPEC-001–055。公开交付记录见 [050](../specs/050-public-preview/tasks.md)，051–055 按五项批次同步。历史 SPEC 中的待办保留当时状态。

| 层 | 可运行范围 | 主要限制 |
| --- | --- | --- |
| SDK | 原生同步/异步 Agent / Tool，JSONL / OTLP，有界队列与诊断 | 显式接入；内存队列异常退出可丢失；装饰器不支持普通生成器 |
| 模型 | OpenAI Chat/Responses 支持矩阵、DeepSeek Chat，同步/异步和流 | 真实 DeepSeek 仅 005 限定验收，真实 OpenAI 未验收；无内部思维、费用估算或首 Token 延迟保证 |
| [OpenAI Agents SDK](../examples/openai-agents/README.md) | 0.28.0，单 Agent 非流式 run / run_sync，普通 FunctionTool 授权或观测，可单独接入模型计时 | 独立环境。无 handoff、MCP、托管工具或原生审批恢复。回调以外的操作仍由宿主管理 |
| 图 | LangGraph 四类显式调用；单根审批中断、本机 SQLite 跨进程恢复 | 不自动全节点投影；无多机 checkpoint、任意多中断或跨系统恰好一次 |
| Runtime / Policy | 显式工具、宿主身份、三类决策、配置 v4、同步/异步 | 宿主可绕过；不是用户认证；无通用风险评分、注入检测或沙箱 |
| 审批 | 参数/版本/身份/策略绑定，独立人工决定、宿主单次领取并报告 | 批准不执行；完整参数会持久化；未知不可自动重试，支持独立人工核验与证据工作台，核验不释放执行权 |
| Collector | Aegis OTLP 映射、去重、持久查询、治理/审批，迁移 1–6 | 面向 Aegis 映射。查询和角色仍用静态 token，多租户与用户权限待实现 |
| [Trace Lab](trace-lab.md) | 离线 HTML、SDK JSONL、单轨迹诊断、在线双轨迹与命令行回归比较 | 每条最多 500 个节点，按路径和次序推测配对，缺失或重试会影响对齐 |
| Dashboard | 轨迹/树/时间线、节点深链、用量覆盖、耗时、安全事件、审批与数据维护 | 大 Trace 整体加载；跨 Run 原因排查使用动作和 Trace 关联 |
| 运行健康 | 显式心跳、活动 Trace 和采集计数、45 秒失联 | 单 Collector 进程内存，重启清空；活动是最后快照，失联不等于业务失败 |
| 本地数据维护 | 占用/迁移状态、确认式清理、数据备份核验和独立恢复 | 手动执行。审批绑定与治理证据保留，恢复副本供只读排查 |
| 导出/回放 | 治理 JSONL/CSV、摘要核验、离线候选策略比较 | 哈希不是来源认证；分页不是数据库快照；不重执行原工具 |

## 如何解读验收

模型响应与业务工具多数采用合成服务边界，框架本身使用真实 LangGraph / 官方客户端。外部模板保留固定原图、替换两个服务边界，不声称生产 Agent 或新用户五分钟体验。见 [模板配方](../examples/external_react_agent/README.md)。

计数按测试方法统计。历史记录区分继承回归和完整重跑。轨迹实验室验收见 [054](../specs/054-trace-lab/tasks.md)，当前接入、规模和分套回归见 [055](../specs/055-agent-integration/tasks.md)，上一公开交付验收见 [050](../specs/050-public-preview/tasks.md)。

先本地跑通 [快速开始](quickstart.md) 与 [部署](../deploy/docker/README.md)，再给自己的 Agent 增加观测。拦截/审批用合成操作逐项验证。后续优先事项见 [路线图](../ROADMAP.md)。
