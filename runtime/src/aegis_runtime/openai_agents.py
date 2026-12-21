"""Opt-in adapter for one OpenAI Agent with local function tools.

Only the function dispatch is gated. Model access stays with the host, which
can inject an aegis.openai client at construction. No global monkey patch.
"""

from collections.abc import Mapping
from contextlib import contextmanager
from copy import copy

from aegis import observe, tool
from aegis_policy import identifier

from . import ActionDenied, Runtime

try:
    from agents import Agent, FunctionTool, RunConfig, Runner, UserError
except ModuleNotFoundError as exc:
    if exc.name != "agents":
        raise
    raise ImportError("Install aegis-runtime-control[openai-agents] in a separate environment") from exc


@contextmanager
def _dispatch(runtime):
    try:
        yield
    except UserError as exc:
        # Agents 0.28 wraps non-framework exceptions at the dispatch boundary.
        # Preserve its error type for other failures, including business errors.
        if runtime is not None and isinstance(exc.__cause__, ActionDenied):
            raise exc.__cause__ from None
        raise


def _bind(original, runtime, permission):
    # The SDK invoker may be a callable object, not an async def. Always
    # await it inside the guard so exceptions/cancellation finish the span.
    bound = copy(original)
    callback = bound.on_invoke_tool

    async def invoke(ctx, arguments):
        return await callback(ctx, arguments)

    decorate = runtime.tool if runtime is not None else tool
    bound.on_invoke_tool = decorate(invoke, name=bound.name, permission=permission)
    return bound


def _prepare(agent, input, runtime, permissions, options):
    if type(agent) is not Agent or agent.handoffs or agent.mcp_servers:
        raise ValueError("Expected one Agent without handoffs or MCP servers")
    if not isinstance(input, (str, list)):
        raise TypeError("Expected text or input items; resuming a RunState is not supported")
    if runtime is not None and type(runtime) is not Runtime:
        raise TypeError("Expected an Aegis Runtime")
    tools = tuple(agent.tools)
    if any(type(t) is not FunctionTool or t.needs_approval is not False or t.timeout_seconds is not None
           or t.qualified_name != t.name or t._agent_instance is not None
           or t._mcp_tool_binding is not None for t in tools):
        raise ValueError("Only plain local FunctionTools without native approvals, namespaces or timeouts are supported")
    names = {t.name for t in tools}
    if len(names) != len(tools):
        raise ValueError("Duplicate tool names")
    if runtime is None:
        if permissions is not None:
            raise ValueError("Permission bindings require a Runtime")
        mapping = {}
    else:
        if not isinstance(permissions, Mapping):
            raise ValueError("Provide a permission for every tool")
        mapping = dict(permissions)
        if set(mapping) != names:
            raise ValueError("Permission bindings must match the tool names exactly")
        for value in mapping.values():
            identifier(value)
    if options.get("run_config") is None:
        options["run_config"] = RunConfig(tracing_disabled=True)
    return agent.clone(tools=[_bind(t, runtime, mapping.get(t.name)) for t in tools])


async def run(agent, input, *, runtime=None, permissions=None, **options):
    """Run a fresh non-streaming turn using the official async Runner."""
    bound = _prepare(agent, input, runtime, permissions, options)
    with _dispatch(runtime):
        return await observe(Runner.run, name=bound.name)(bound, input, **options)


def run_sync(agent, input, *, runtime=None, permissions=None, **options):
    """Run a fresh turn using the official Runner.run_sync event loop."""
    bound = _prepare(agent, input, runtime, permissions, options)
    with _dispatch(runtime):
        return observe(Runner.run_sync, name=bound.name)(bound, input, **options)


__all__ = ["run", "run_sync"]
