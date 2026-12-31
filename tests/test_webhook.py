import hashlib
import hmac
import json

import httpx
import pytest
import respx

from callhandler.tenants import Tenant, ToolSpec
from callhandler.webhook import call_tool, sign

URL = "https://app.example/tools/order"


@pytest.fixture
def tool():
    return ToolSpec(name="order", description="d", parameters={}, webhook_url=URL)


@pytest.fixture
def tenant(tool):
    return Tenant(
        id="pizza", phone_number="+3612345678", system_prompt="p", language="hu",
        stt="x", tts="y", tts_voice="v", llm="z", tools=[tool],
        webhook_secret="s3cret", transfer_number="+36301234567",
    )


async def run(tenant, tool):
    async with httpx.AsyncClient(timeout=0.5) as client:
        return await call_tool(tenant, tool, "call-1", {"a": 1}, client)


@respx.mock
async def test_success_returns_json_data(tenant, tool):
    respx.post(URL).respond(200, json={"ok": True, "n": 5})
    r = await run(tenant, tool)
    assert r.ok and r.data == {"ok": True, "n": 5} and r.error is None


@respx.mock
async def test_signature_header_matches_sign(tenant, tool):
    route = respx.post(URL).respond(200, json={})
    await run(tenant, tool)
    req = route.calls.last.request
    ts = req.headers["X-Timestamp"]
    expected = hmac.new(b"s3cret", ts.encode() + b"." + req.content, hashlib.sha256).hexdigest()
    assert req.headers["X-Signature"] == expected == sign("s3cret", ts, req.content)
    assert json.loads(req.content) == {
        "tenant_id": "pizza", "call_id": "call-1", "tool": "order", "arguments": {"a": 1},
    }


@respx.mock
async def test_timeout_retries_once_then_error(tenant, tool):
    route = respx.post(URL).mock(side_effect=httpx.ReadTimeout("slow"))
    r = await run(tenant, tool)
    assert not r.ok and r.error
    assert route.call_count == 2


@respx.mock
async def test_5xx_retries_once(tenant, tool):
    route = respx.post(URL).mock(side_effect=[httpx.Response(503), httpx.Response(200, json={"x": 1})])
    r = await run(tenant, tool)
    assert r.ok and r.data == {"x": 1}
    assert route.call_count == 2


@respx.mock
async def test_invalid_json_is_error(tenant, tool):
    respx.post(URL).respond(200, content=b"not json")
    r = await run(tenant, tool)
    assert not r.ok and r.error


@respx.mock
async def test_oversized_response_is_error(tenant, tool):
    respx.post(URL).respond(200, content=b'{"a":"' + b"x" * 70_000 + b'"}')
    r = await run(tenant, tool)
    assert not r.ok and "large" in r.error
