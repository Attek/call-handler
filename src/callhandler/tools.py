from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx

from callhandler.tenants import Tenant
from callhandler.webhook import ToolResult, call_tool

EMPTY_PARAMS = {"type": "object", "properties": {}}

BUILTIN_TOOLS = {
    "transfer_to_human": "Átkapcsolás emberi munkatárshoz, ha a hívó kéri vagy nem tudsz segíteni.",
    "end_call": "A hívás befejezése, miután a hívó ügyét lezártuk.",
}


@dataclass
class CallContext:
    call_id: str
    transfer: Callable[[], Awaitable[bool]]
    hangup: Callable[[], Awaitable[None]]
    client: httpx.AsyncClient


def build_tool_definitions(tenant: Tenant) -> list[dict]:
    for t in tenant.tools:
        if t.name in BUILTIN_TOOLS:
            raise ValueError(f"tool name collides with builtin: {t.name}")
    defs = [
        {
            "type": "function",
            "function": {"name": n, "description": d, "parameters": EMPTY_PARAMS},
        }
        for n, d in BUILTIN_TOOLS.items()
    ]
    defs += [
        {
            "type": "function",
            "function": {
                "name": t.name,
                "description": t.description,
                "parameters": t.parameters,
            },
        }
        for t in tenant.tools
    ]
    return defs


async def dispatch(
    tenant: Tenant, call_ctx: CallContext, name: str, arguments: dict
) -> ToolResult:
    if name == "transfer_to_human":
        ok = await call_ctx.transfer()
        return ToolResult(ok=ok, error=None if ok else "transfer failed")
    if name == "end_call":
        await call_ctx.hangup()
        return ToolResult(ok=True)
    spec = next((t for t in tenant.tools if t.name == name), None)
    if spec:
        return await call_tool(
            tenant, spec, call_ctx.call_id, arguments, call_ctx.client
        )
    return ToolResult(ok=False, error=f"unknown tool: {name}")
