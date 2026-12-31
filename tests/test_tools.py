import httpx
import pytest
import respx

from callhandler.tenants import Tenant, ToolSpec
from callhandler.tools import CallContext, build_tool_definitions, dispatch


def make_tenant(tools=None) -> Tenant:
    return Tenant(
        id="pizza",
        phone_number="+3612345678",
        system_prompt="x",
        language="hu",
        stt="s",
        tts="t",
        tts_voice="v",
        llm="l",
        tools=tools
        if tools is not None
        else [
            ToolSpec(
                name="create_order",
                description="Rendelés",
                parameters={"type": "object", "properties": {}},
                webhook_url="https://app.example/tool",
            )
        ],
        webhook_secret="secret",
        transfer_number="+36301234567",
    )


def names(defs):
    return [d["function"]["name"] for d in defs]


def test_builtin_tools_always_present():
    defs = build_tool_definitions(make_tenant(tools=[]))
    assert set(names(defs)) == {"transfer_to_human", "end_call"}


def test_custom_tool_included_with_schema():
    defs = build_tool_definitions(make_tenant())
    d = next(d for d in defs if d["function"]["name"] == "create_order")
    assert d["type"] == "function"
    assert d["function"]["parameters"] == {"type": "object", "properties": {}}


def test_name_collision_raises():
    t = make_tenant(
        tools=[
            ToolSpec(
                name="end_call",
                description="d",
                parameters={},
                webhook_url="https://a/b",
            )
        ]
    )
    with pytest.raises(ValueError, match="end_call"):
        build_tool_definitions(t)


@pytest.fixture
def ctx_parts():
    state = {"transferred": 0, "hungup": 0}

    async def transfer():
        state["transferred"] += 1
        return True

    async def hangup():
        state["hungup"] += 1

    return state, transfer, hangup


@respx.mock
async def test_dispatch_routes_custom_tool_to_webhook(ctx_parts):
    _, transfer, hangup = ctx_parts
    route = respx.post("https://app.example/tool").mock(
        return_value=httpx.Response(200, json={"order_id": 7})
    )
    async with httpx.AsyncClient() as client:
        ctx = CallContext("c1", transfer, hangup, client)
        res = await dispatch(make_tenant(), ctx, "create_order", {"a": 1})
    assert route.called
    assert res.ok and res.data == {"order_id": 7}


async def test_dispatch_transfer_calls_callback(ctx_parts):
    state, transfer, hangup = ctx_parts
    async with httpx.AsyncClient() as client:
        ctx = CallContext("c1", transfer, hangup, client)
        res = await dispatch(make_tenant(), ctx, "transfer_to_human", {})
        assert res.ok and state["transferred"] == 1
        res = await dispatch(make_tenant(), ctx, "end_call", {})
        assert res.ok and state["hungup"] == 1


async def test_failed_transfer_returns_error(ctx_parts):
    _, _, hangup = ctx_parts

    async def transfer():
        return False

    async with httpx.AsyncClient() as client:
        ctx = CallContext("c1", transfer, hangup, client)
        res = await dispatch(make_tenant(), ctx, "transfer_to_human", {})
    assert not res.ok


async def test_unknown_tool_returns_error_result(ctx_parts):
    _, transfer, hangup = ctx_parts
    async with httpx.AsyncClient() as client:
        ctx = CallContext("c1", transfer, hangup, client)
        res = await dispatch(make_tenant(), ctx, "nope", {})
    assert not res.ok and "nope" in res.error
