"""Run with the optional environment, independently of the core dependency lock."""

import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agents import Agent, Runner, UserError, function_tool
import httpx2
from openai import AsyncOpenAI

from agent import WeatherModel, OpenAIChatCompletionsModel, local_agent, matrix, verify_file
from aegis_policy import Policy, Rule
from aegis_runtime import ActionDenied, Runtime, openai_agents


def governed(effect):
    rule = Rule("weather", effect, ("support",), ("get_weather",), ("weather.read",))
    return dict(runtime=Runtime(Policy("forecast", (rule,), "aegis.policy.v2"), subject="support"),
                permissions={"get_weather": "weather.read"})


def model_pair():
    transport = WeatherModel()
    raw = AsyncOpenAI(api_key="synthetic", base_url="https://local.invalid/v1", max_retries=0,
                      http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(transport), trust_env=False))
    return raw, OpenAIChatCompletionsModel("local-weather", raw), transport


class Adapter(unittest.IsolatedAsyncioTestCase):
    async def test_installed_agent_loop(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "records.jsonl"
            result = await matrix(local_agent(), {"output_path": path})
            self.assertTrue(result["equivalent"])
            verify_file(path)

    async def test_incomplete_bindings_and_unsupported_targets_never_dispatch(self):
        agent = local_agent()
        rule = governed("allow")
        with patch.object(Runner, "run") as runner:
            for config in [dict(permissions=rule["permissions"]), dict(runtime=rule["runtime"]),
                           dict(runtime=rule["runtime"], permissions={}),
                           dict(runtime=rule["runtime"], permissions={"get_weather": "orders read"}),
                           dict(runtime=rule["runtime"], permissions={"get_weather": "read", "other": "read"})]:
                with self.assertRaises(ValueError):
                    await openai_agents.run(agent, "hello", **config)
            with self.assertRaises(TypeError):
                await openai_agents.run(agent, object(), **rule)
            with self.assertRaises(ValueError):
                await openai_agents.run(agent.clone(handoffs=[Agent(name="other")]), "hello", **rule)
            agent.tools[0].needs_approval = True
            with self.assertRaises(ValueError):
                await openai_agents.run(agent, "hello", **rule)
            runner.assert_not_called()

    async def test_require_approval_fails_closed_without_sdk(self):
        raw, model, transport = model_pair()
        async with raw:
            with self.assertRaises(ActionDenied) as exc:
                await openai_agents.run(local_agent().clone(model=model), "hello", **governed("require_approval"))
            self.assertEqual(exc.exception.decision.effect, "require_approval")
            self.assertEqual(transport.calls, 1)

    async def test_business_error_remains_framework_user_error(self):
        @function_tool(failure_error_function=None)
        async def get_weather(city: str):
            raise LookupError("synthetic")

        raw, model, _ = model_pair()
        async with raw:
            with self.assertRaises(UserError) as exc:
                await openai_agents.run(Agent(name="test", tools=[get_weather], model=model), "hello", **governed("allow"))
            self.assertIsInstance(exc.exception.__cause__, LookupError)

    async def test_cancellation_while_in_model(self):
        started = asyncio.Event()

        async def wait(request):
            started.set()
            await asyncio.Event().wait()

        async with AsyncOpenAI(api_key="synthetic", base_url="https://local.invalid/v1",
                               http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(wait))) as raw:
            agent = local_agent().clone(model=OpenAIChatCompletionsModel("local-weather", raw))
            task = asyncio.create_task(openai_agents.run(agent, "hello", **governed("allow")))
            await asyncio.wait_for(started.wait(), timeout=10)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

    async def test_same_template_concurrent_independent_policies(self):
        one, model_a, first = model_pair()
        two, model_b, second = model_pair()
        template = local_agent()
        async with one, two:
            results = await asyncio.gather(
                openai_agents.run(template.clone(model=model_a), "hello", **governed("deny")),
                openai_agents.run(template.clone(model=model_b), "hello", **governed("allow")),
                return_exceptions=True,
            )
            self.assertIsInstance(results[0], ActionDenied)
            self.assertTrue(results[1].final_output)
            self.assertEqual((first.calls,second.calls), (1,2))


class Sync(unittest.TestCase):
    def test_sync_entry(self):
        raw, model, transport = model_pair()
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            with self.assertRaises(ActionDenied):
                openai_agents.run_sync(local_agent().clone(model=model), "hello", **governed("deny"))
            self.assertEqual(transport.calls, 1)
        finally:
            loop.run_until_complete(raw.close())
            loop.close()
            asyncio.set_event_loop(None)


if __name__ == "__main__":
    unittest.main()
