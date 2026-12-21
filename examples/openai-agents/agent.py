"""Exercise the real Agents SDK with a deterministic, process-local model transport."""

import argparse
import asyncio
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from agents import Agent, OpenAIChatCompletionsModel, RunConfig, Runner, function_tool
import httpx2
from openai import AsyncOpenAI

import aegis
from aegis.openai import wrap_openai
from aegis_policy import Policy, Rule
from aegis_runtime import ActionDenied, Runtime, openai_agents

PRIVATE = "synthetic-private-prompt"
ANSWER = "Synthetic weather returned."
MODES = ("baseline", "observe", "allow", "deny")


class WeatherModel:
    """Request one tool, then require its actual output before answering."""

    def __init__(self):
        self.calls = 0
        self.output = None

    def __call__(self, request):
        payload = json.loads(request.content)
        self.calls += 1
        if self.calls == 1:
            if [tool["function"]["name"] for tool in payload["tools"]] != ["get_weather"]:
                raise ValueError("Tool schema changed")
            message = {"role": "assistant", "content": None, "tool_calls": [
                {"id": "call_local", "type": "function", "function": {
                    "name": "get_weather", "arguments": json.dumps({"city": "Tokyo"})}}
            ]}
        else:
            item = payload["messages"][-1]
            if self.calls != 2 or item["role"] != "tool" or item["tool_call_id"] != "call_local":
                raise ValueError("Unexpected agent loop")
            self.output = item["content"]
            if "Tokyo" not in str(self.output):
                raise ValueError("Incorrect business result")
            message = {"role": "assistant", "content": ANSWER}
        return httpx2.Response(200, json={
            "id": "chatcmpl_local", "object": "chat.completion", "created": 1, "model": "local-weather",
            "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if self.calls == 1 else "stop"}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 4, "total_tokens": 15},
        })


def local_agent():
    @function_tool(failure_error_function=None)
    async def get_weather(city: str) -> str:
        """Look up a synthetic forecast."""
        print("weather-called")
        return f"Forecast for {city}: clear"

    return Agent(name="weather-agent", tools=[get_weather])


async def exercise(template, mode, marker="weather-called"):
    model = WeatherModel()
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(model), trust_env=False)
    async with AsyncOpenAI(api_key="synthetic", base_url="https://local.invalid/v1",
                           max_retries=0, http_client=client) as raw:
        api = raw if mode == "baseline" else wrap_openai(raw)
        agent = template.clone(model=OpenAIChatCompletionsModel("local-weather", api))
        original = agent.tools[0].on_invoke_tool
        options = {}
        if mode in ("allow", "deny"):
            rule = Rule("forecast-" + mode, mode, ("support",), ("get_weather",), ("weather.read",))
            options.update(runtime=Runtime(Policy("weather-v1", (rule,)), subject="support"),
                           permissions={"get_weather": "weather.read"})
        stdout = StringIO()
        try:
            with redirect_stdout(stdout):
                if mode == "baseline":
                    result = await Runner.run(agent, PRIVATE, run_config=RunConfig(tracing_disabled=True))
                else:
                    result = await openai_agents.run(agent, PRIVATE, **options)
            answer = result.final_output
        except ActionDenied:
            if mode != "deny":
                raise
            answer = None
        if agent.tools[0].on_invoke_tool is not original:
            raise RuntimeError("Host tool was mutated")
        count = stdout.getvalue().count(marker)
        expected = (1, 0, None) if mode == "deny" else (2, 1, ANSWER)
        if (model.calls, count, answer) != expected:
            raise RuntimeError("Unexpected agent result or business call count")
        return {"model_calls": model.calls, "tool_calls": count}, (answer, model.output)


async def matrix(template, settings, marker="weather-called"):
    counts = {}
    counts["baseline"], baseline = await exercise(template, "baseline", marker)
    sdk = aegis.init("openai-agents-demo", **settings)
    try:
        for mode in MODES[1:]:
            counts[mode], business = await exercise(template, mode, marker)
            if mode != "deny" and business != baseline:
                raise RuntimeError("Agent behavior changed")
        flushed = sdk.flush()
    finally:
        stopped = sdk.shutdown()
    health = sdk.diagnostics()
    if not flushed or not stopped or health["exported_spans"] != 11 or health["instrumentation_failures"]:
        raise RuntimeError("Check Collector, credentials, or output path. Expected 11 exported spans.")
    return {"equivalent": True, "modes": counts, "exported_spans": 11, "provider_requests": 0}


def verify_file(path):
    text = path.read_text(encoding="utf-8")
    if any(s in text for s in (PRIVATE, ANSWER, "Tokyo", "call_local")):
        raise RuntimeError("Unexpected payload in trace")
    groups = {}
    for line in text.splitlines():
        s = json.loads(line)
        groups.setdefault(s["trace_id"], []).append(s)
    if sorted(map(len, groups.values())) != [3, 4, 4]:
        raise RuntimeError("Incorrect trace grouping")
    effects = []
    for spans in groups.values():
        root, = [s for s in spans if s["parent_span_id"] is None]
        if any(s["parent_span_id"] != root["span_id"] for s in spans if s is not root):
            raise RuntimeError("Incorrect parentage")
        for s in spans:
            attrs = s["attributes"]
            if attrs["gen_ai.operation.name"] == "execute_tool":
                effects.append(attrs.get("aegis.decision.effect", "observe"))
            if attrs["gen_ai.operation.name"] == "chat":
                if (attrs["gen_ai.usage.input_tokens"], attrs["gen_ai.usage.output_tokens"]) != (11, 4):
                    raise RuntimeError("Missing or incorrect usage")
    if sorted(effects) != ["allow", "deny", "observe"]:
        raise RuntimeError("Missing dispatch decision")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    dest = parser.add_mutually_exclusive_group()
    dest.add_argument("--output", type=Path)
    dest.add_argument("--endpoint", help="Local Collector base URL")
    args = parser.parse_args()
    path = args.output or Path("artifacts/openai-agents/weather.jsonl")
    if args.endpoint:
        url = urlsplit(args.endpoint)
        if (url.scheme != "http" or url.hostname != "127.0.0.1" or not url.port or url.username is not None
                or url.path or url.query or url.fragment or not os.environ.get("AEGIS_API_TOKEN")):
            parser.error("Use http://127.0.0.1:PORT and set AEGIS_API_TOKEN")
        settings = {"endpoint": args.endpoint + "/v1/traces",
                    "headers": {"Authorization": "Bearer " + os.environ["AEGIS_API_TOKEN"]}}
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            parser.error("Choose a fresh --output file")
        settings = {"output_path": path}
    result = asyncio.run(matrix(local_agent(), settings))
    if not args.endpoint:
        verify_file(path)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
