# Trace Lab · 找出两次 Agent 运行的差异

先打开合成示例找变慢的模型，再导入自己的 JSONL。无需注册或模型账户。完整 Dashboard 的「轨迹实验室」与独立包使用同一套比较逻辑。

## 构建一次，离线打开

在源码根目录，使用 Node 22.12+（22.x）或 24+。首次安装需要 npm 源。

```sh
cd dashboard
npm ci
npm run lab
cd ..
```

双击 `dashboard/build/aegis-lab.html`。CSS、脚本、合成案例与许可证都在文件里，不需要启动服务。独立页面通过内容安全策略禁用网络连接。浏览器必须支持 BigInt。命令行版本为 `dashboard/build/aegis-compare.mjs`，分发命令行文件时保留同目录的 `NOTICES.txt`。构建产物无需提交 Git。

需要重新打包时，从 dashboard 目录运行 `node tests/lab-build.mjs`。回到仓库根目录后运行 `python scripts/package_lab.py`，输出到 artifacts。压缩包仅包含 HTML、命令行、声明和[启动说明](trace-lab-start.md)。已存在同版本文件时请另存原文件。

## 第一次排查

1. 默认展示退款助手原版与改版。点「耗时增幅最大」查看 `atlas-mini` 切到 `atlas-large`，模型耗时增加 1.35 秒。再选「新增异常」查看首次查询超时。
2. 在「治理变化」点选退款节点。原规则允许，候选规则阻止。右侧的「在候选轨迹中查看」可核对决策与耗时，再用「返回对比」回到原筛选。按 Tab、Enter 操作，轨迹内使用方向键。
3. 把 B 改成审批版。出现申请快照只能说明曾请求审核，不能据此断言批准或执行。切换 A、B 会重置当前节点和筛选。
4. 「复制汇总 Markdown」只包含计数、时长、用量和固定文字。剪贴板不可用时提供文本供手动选择。指标本身也可能敏感，发布前先检查。

## 用真实 SDK 和 Runtime 生成两条运行

按 [README](../README.md) 安装 Python 环境中的本地包，或在空白虚拟环境执行以下命令。示例不需要 Collector、外部模型或真实退款接口。

```sh
python -m pip install ./sdk/python ./policy-engine ./runtime
python examples/trace-lab/agent.py
```

点击「打开 JSONL」，选择 `artifacts/trace-lab/orders.jsonl`。第一次查询成功并允许往内存列表写入一次。第二次查询先超时再重试，Runtime 在写入前拒绝。总计两条运行、七个节点、一次退款函数调用。等待时间是演示注入的，不用来评估 SDK 开销。重复运行请指定新的 `--output` 文件。

已有应用可使用 `aegis.init(service_name="orders", output_path="artifacts/orders.jsonl")`，退出前调用 `aegis.shutdown()`。也可打开 [quickstart](quickstart.md) 生成的 traces.jsonl。只打开来源可信、允许在本机展示的文件。

- 支持 SDK 调试格式 aegis.span.v1–v5。OTLP、治理事件导出、备份包或普通日志不能直接导入。UTF-8，每行一个节点，单行不超过 32,768 个 UTF-16 码元。
- 每次一至两份文件，每份最多 4 MiB、200 条 Trace、2,000 个节点，单条最多 500 个节点。请在生产端按完整 Trace 拆分。跨文件相同 Trace ID 或同一 Trace 内重复 Span ID 会被拒绝。
- 只有一条时直接看轨迹。每份文件内按开始时间升序，相同时间按首次出现顺序。两份文件默认各取第一条，一份文件默认首尾。文件错误时原视图保留，先处理错误再复制报告。
- 文件只在当前页面内存解析。导入不会写回数据库、调用工具、访问审批或把内容加入链接。刷新、切走页面或点击「清除并返回示例」释放当前视图。节点复制按钮会复制所选标识，请区分汇总复制与节点复制。

## 只有一次运行时怎么查

选择只有一条 Trace 的文件，或进入任一运行的详细视图。「运行诊断」可直接定位被阻止的工具、审批请求、异常、异常后同名调用、重复调用、用量缺口和耗时最长的模型或工具。先切换证据序号，再点名称跳转。定位会清除节点过滤条件。树每页显示 50 个节点，仍按整条 Trace 的时长刻度绘制。

```sh
python examples/trace-lab/long_run.py
node dashboard/build/aegis-compare.mjs --inspect artifacts/trace-lab/large.jsonl
node dashboard/build/aegis-compare.mjs --inspect artifacts/trace-lab/large.jsonl --max-repeat 3
```

该 500 节点样例有意逐分区查询，注入一次超时，最后尝试一次没有权限的删除。可以看到拒绝、同名工具的后续调用和耗时证据。短调用在部分时钟上起点可能相同，连续长度随实测时间变化。也可以在设置本机采集凭证后使用 `--endpoint http://127.0.0.1:8000`。

连续计数只纳入父链完整、直属父节点相同、同服务同名且起点递增的不重叠相邻工具。拒绝与申请会打断计数。三次起展示连续提示。相邻两次中前一次异常时，提示检查是否重试。没有采集参数，无法区分重试和不同分区的正常批处理。拒绝和申请的时间不作为已执行工具参与慢调用排行。

单文件有多条记录时加 `--candidate-index 1` 等序号。`--max-repeat N` 接受 1–999999，严格超过 N 返回 1，也可选 `--fail-on-error`。启用检查时，缺父或循环返回 2。报告只含聚合数据。更多样例见 [OpenAI Agents SDK](../examples/openai-agents/README.md)。

## 在线运行

在「执行追踪」连接后勾选两条记录，可翻页或调整筛选。第一次选中为 A，第二次为 B。点击「对比运行」后用当前查询凭证读取两次详情。链接带两条 Trace ID，分享前确认允许披露，接收人仍需查询权限。切换顺序只影响当前视图，刷新后按链接原顺序读取。断开会清空已选项。若有数据迟到可重新读取两条，记录已清理则返回列表重新选择。两次读取没有跨请求的数据库快照保证。

## 回归检查与 PR 摘要

```sh
node dashboard/build/aegis-compare.mjs artifacts/trace-lab/orders.jsonl artifacts/trace-lab/orders.jsonl --base-index 1 --candidate-index 2
```

两个位置参数分别为基线和候选文件。每份只有一条时不用索引。多条时显式指定从 1 开始的序号，可两次使用同一文件。默认输出英文 Markdown 到标准输出。以下命令在演示中应返回 1。

```sh
node dashboard/build/aegis-compare.mjs artifacts/trace-lab/orders.jsonl artifacts/trace-lab/orders.jsonl --base-index 1 --candidate-index 2 --fail-on-error --fail-on-policy-change
```

| 选项 | 触发条件 |
| --- | --- |
| `--max-slowdown 25` | 总耗时增加严格超过 25%，以纳秒整数比较，接受 0–999999 的整数百分比 |
| `--fail-on-error` | 候选含任何 ERROR 节点，包括被拒绝、已捕获或已重试的异常 |
| `--fail-on-policy-change` | 受控节点新增、移除，或决策、原因、规则、策略版本、权限、主体、审批阶段变化 |

退出 0 表示成功生成报告且未触发所选检查。1 表示触发至少一项。2 表示参数或文件无效、启用检查时父链残缺或有环、或使用相对阈值时基线为零。CI 应将 1 和 2 都作为失败处理。以下步骤适用于已检出仓库、已设置 Node、已准备两个单轨迹文件的 GitHub Actions Linux 任务。

```yaml
- run: npm ci && npm run lab
  working-directory: dashboard
- name: Compare observed runs
  run: node dashboard/build/aegis-compare.mjs artifacts/base.jsonl artifacts/candidate.jsonl --fail-on-error --max-slowdown 25 >> "$GITHUB_STEP_SUMMARY"
```

## 指标边界

使用完整的已收节点起止范围，不累加嵌套和并行耗时。只在已匹配的父路径下按操作、名称和出现次序比较，模型忽略名称以发现模型切换。节点按开始时间排序，同一时刻用 Span ID 打破平局。工具重命名显示为增减。重复调用、并行、重试和逻辑变化可能使配对错位。不同服务、主体和输入的样本需自行确认可比性。

虚线标记拒绝或审批申请。它们不参与工具耗时增减。变化最大只看成功配对的模型和工具耗时差，未判定根因。缺失任一输入或输出计数时该方向显示问号，单条轨迹可核对覆盖。没有模型节点时显示「无模型」。异常节点数会包含向上层传播的错误。单样本阈值会受调度抖动影响，不能替代多次基准测量。
