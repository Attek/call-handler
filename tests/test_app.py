import httpx
import pytest
from fastapi.testclient import TestClient

from callhandler.app import create_app
from callhandler.settings import Settings
from callhandler.tenants import Tenant


def make_tenant(tid: str, number: str, transfer: str = "+3611111111") -> Tenant:
    return Tenant(
        id=tid,
        phone_number=number,
        system_prompt="p",
        language="hu",
        stt="deepgram",
        tts="elevenlabs",
        tts_voice="v",
        llm="claude",
        tools=[],
        webhook_secret="s",
        transfer_number=transfer,
    )


class FakeTenants:
    def __init__(self, *tenants):
        self.by_number = {t.phone_number: t for t in tenants}

    async def get_by_number(self, number):
        return self.by_number.get(number)


class FakeLog:
    def __init__(self):
        self.started = []
        self.errors = []

    async def start(self, call_id, tenant_id, from_number):
        self.started.append((call_id, tenant_id, from_number))

    async def add_error(self, call_id, message):
        self.errors.append((call_id, message))


SETTINGS = Settings(
    database_url="postgresql://x",
    public_base_url="https://calls.example.com",
    telnyx_api_key="k",
)


def build(run_call, *tenants):
    log = FakeLog()
    app = create_app(
        SETTINGS,
        FakeTenants(*tenants),
        log,
        run_call=run_call,
        client=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200))),
    )
    return TestClient(app), log


def voice(client, to, call_id="c1"):
    return client.post(
        "/telnyx/voice", data={"To": to, "From": "+36301234567", "CallSid": call_id}
    )


def test_voice_webhook_returns_stream_twiml_for_known_number():
    client, log = build(None, make_tenant("pizza", "+3612345678"))
    r = voice(client, "+3612345678")
    assert r.status_code == 200
    assert "<Connect>" in r.text
    assert 'url="wss://calls.example.com/telnyx/stream/c1"' in r.text
    assert log.started == [("c1", "pizza", "+36301234567")]


def test_voice_webhook_unknown_number_says_sorry_and_hangs_up():
    client, log = build(None)
    r = voice(client, "+3699999999")
    assert "<Say" in r.text and "<Hangup/>" in r.text
    assert "<Stream" not in r.text
    assert log.started == []


def test_stream_dispatches_to_correct_tenant():
    seen = []

    async def fake_run(ws, tenant, call_id, deps):
        seen.append((tenant.id, call_id))

    client, _ = build(fake_run, make_tenant("a", "+361"), make_tenant("b", "+362"))
    voice(client, "+361", "call-a")
    voice(client, "+362", "call-b")
    with client.websocket_connect("/telnyx/stream/call-b"):
        pass
    with client.websocket_connect("/telnyx/stream/call-a"):
        pass
    assert sorted(seen) == [("a", "call-a"), ("b", "call-b")]


def test_stream_unknown_call_is_rejected():
    client, _ = build(None)
    with pytest.raises(Exception):
        with client.websocket_connect("/telnyx/stream/nope"):
            pass


def test_pipeline_exception_triggers_transfer_and_logs_error():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200)

    async def failing_run(ws, tenant, call_id, deps):
        raise RuntimeError("boom")

    log = FakeLog()
    app = create_app(
        SETTINGS,
        FakeTenants(make_tenant("a", "+361")),
        log,
        run_call=failing_run,
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    client = TestClient(app)
    voice(client, "+361", "call-x")
    with client.websocket_connect("/telnyx/stream/call-x"):
        pass
    assert len(requests) == 1
    assert requests[0].url.path == "/v2/calls/call-x/actions/transfer"
    assert any("boom" in m for _, m in log.errors)


def test_healthz():
    client, _ = build(None)
    assert client.get("/healthz").json() == {"status": "ok"}
