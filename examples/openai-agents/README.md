# OpenAI Agents SDK · 从现有工具接入

Run one real Agents SDK loop with a local model transport. Compare the original tool, observation, permission granted and permission denied. No provider account required.

## 从零验证

在仓库根目录用 Python 3.12 建独立环境。此集成使用 `openai-agents==0.28.0` 和 `openai==3.48.0`。主开发环境的 `requirements-dev.lock` 与 `sdk/python[openai]` 使用 3.33.0，请分开安装。核心 SDK 不需要安装 Agents SDK。

```sh
python -m venv .venv-agents
# macOS / Linux
source .venv-agents/bin/activate
# Windows PowerShell
# .venv-agents/Scripts/Activate.ps1
python -m pip install ./sdk/python ./policy-engine "./runtime[openai-agents]"
python -m pip check
python scripts/doctor.py --profile openai-agents
python examples/openai-agents/agent.py
```

打开 [Trace Lab](../../docs/trace-lab.md)，载入 `artifacts/openai-agents/weather.jsonl`。基线在 SDK 初始化前运行。后三次写入同一文件，重复运行请传新的 `--output` 路径。时间分辨率不足时短调用可能显示 0 ns。可点击「治理变化」查看工具权限决策。

| 模式 | 模型回合 | 天气函数实际执行 | 节点 | 验收条件 |
| --- | ---: | ---: | ---: | --- |
| 原版 Runner | 2 | 1 | 0 | 提供工具返回值、最终回答的对照 |
| 观测 | 2 | 1 | 4 | 两项结果均与基线相同 |
| 放行 | 2 | 1 | 4 | 结果相同且记录 allow |
| 拒绝 | 1 | 0 | 3 | 回调前抛出 ActionDenied，模型无第二轮 |

[示例](agent.py) 用真实 Runner 解析工具请求并传回工具结果，HTTP 响应由进程内 MockTransport 构造。模型名、Token 和等待时间都不能用作线上性能或计费数据。每次模型调用返回固定的 11 个输入和 4 个输出 Token。运行 `python examples/openai-agents/test_adapter.py -v` 可进一步验证同步入口、并发隔离、取消及异常。

## 接入你已有的 Agent

保持函数、工具 schema 和业务代码。把 `await Runner.run(agent, question)` 换成下面的入口。仅观察时省略 `runtime` 和 `permissions`，同步调用用 `openai_agents.run_sync`。用应用认证得到的业务身份初始化 Runtime。

```python
import aegis
from aegis_policy import Policy, Rule
from aegis_runtime import Runtime, ActionDenied, openai_agents

async def answer(agent, question):
    policy = Policy("weather-v1", (
        Rule("forecast", "allow", ("support",), ("get_weather",), ("weather.read",)),
    ))
    try:
        result = await openai_agents.run(
            agent, question,
            runtime=Runtime(policy, subject="support"),
            permissions={"get_weather": "weather.read"},
        )
    except ActionDenied as exc:
        return {"blocked": True, "reason": exc.decision.reason}
    return result.final_output
```

在应用启动时调用一次 `sdk = aegis.init("weather", output_path="artifacts/weather.jsonl")`。在宿主退出路径上调用 `sdk.flush()` 和 `sdk.shutdown()` 并检查返回值。Runtime 不依赖追踪初始化。要看到模型耗时，在创建 Agent 的模型时显式包装自己的异步客户端。

```python
from agents import OpenAIChatCompletionsModel
from aegis.openai import wrap_openai

model = OpenAIChatCompletionsModel(model_name, wrap_openai(async_client))
agent = agent.clone(model=model)
```

需要写到本机工作台时，额外安装 `python -m pip install "./sdk/python[otlp]"`，在本机设置 Collector 的 `AEGIS_API_TOKEN`，执行 `python examples/openai-agents/agent.py --endpoint http://127.0.0.1:8000`。打开执行追踪，按 `weather-agent` 筛选。该路径不会另写 JSONL。

## 使用官方工具复核

本次还使用了 [v0.28.0 原始工具示例](https://github.com/openai/openai-agents-python/blob/bc66eb31a815c818e1b5c22a712114dfd0e725a2/examples/basic/tools.py)。如需复现，把该版本的可信官方源码按原样解压到 `tmp/openai-agents-python-0.28.0`，先审阅其代码。以下脚本仅适用于这份源码，在仓库根目录的独立解释器中运行。它保留上游工具定义和 Agent，跳过上游付费入口。

```python
import asyncio, hashlib, runpy, sys
from pathlib import Path

base = Path("tmp/openai-agents-python-0.28.0").resolve()
source = base / "examples/basic/tools.py"
digest = hashlib.sha256(source.read_bytes()).hexdigest()
if digest != "d254af5b829ee2bc0a595207ac3d07434043398aff9397011d23d870ca3cc1d5":
    raise ValueError("Unexpected example bytes")
sys.path[:0] = [str(Path("examples/openai-agents").resolve()), str(base / "src")]
import agent, agents

if not Path(agents.__file__).is_relative_to(base):
    raise ValueError("Restart with a clean interpreter")
template = runpy.run_path(str(source))["agent"]
out = Path("artifacts/openai-agents/official.jsonl")
out.parent.mkdir(parents=True, exist_ok=True)
if out.exists():
    raise FileExistsError(out)
print(asyncio.run(agent.matrix(template, {"output_path": out}, "[debug] get_weather called")))
agent.verify_file(out)
```

## 遇到问题时

- 安装冲突时先确认解释器和预检结果。该预检只检查直接版本，依赖关系用 `pip check` 核对。
- 只有 Agent 和工具节点时，确认实际模型使用了包装后的客户端。适配器不扫描全局客户端。没有显式传入 RunConfig 时关闭上游追踪，传入时尊重宿主配置，需由宿主检查外部追踪与内容披露。
- 只支持单个原生 Agent 的新非流式运行，静态工具列表中的普通本地 FunctionTool。重复名称、治理映射不完整或多余、原生审批、超时、命名空间、托管/委派工具、MCP、handoff 和恢复状态会在启动前失败。宿主必须信任自身的工具、回调和守卫，禁止运行时替换或绕开受控入口。
- 框架可将工具内部异常转成模型可见的结果。要保留异常传播，可在定义工具时设置 `failure_error_function=None`。并发时拒绝只阻止对应回调，其他已放行的动作没有回滚保证。
- 普通 Runtime 的 require_approval 会阻止工具，申请快照不能证明创建了审批单。需要人工决定与领取保护请用[独立审批示例](../external_react_agent/README.md)。
