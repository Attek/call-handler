import json

import httpx
import pytest
from pipecat.processors.frame_processor import FrameProcessor
from starlette.websockets import WebSocketState

from callhandler.calllog import CallLog
from callhandler.pipeline import CallDeps, run_call
from callhandler.providers import Providers
from callhandler.settings import Settings
from callhandler.tenants import Tenant


class FakeLLM(FrameProcessor):
    def __init__(self):
        super().__init__()
        self.handlers: dict = {}

    def register_function(self, name, handler, **kwargs):
        self.handlers[name] = handler


class FakeWebSocket:
    """Telnyx-style socket that sends the handshake and then hangs up."""

    def __init__(self):
        self.client_state = WebSocketState.CONNECTED
        self.application_state = WebSocketState.CONNECTED
        self.headers = {}
        self.sent: list = []

    async def iter_text(self):
        yield json.dumps({"event": "connected"})
        yield json.dumps(
            {
                "event": "start",
                "stream_id": "stream-1",
                "start": {
                    "call_control_id": "cc-1",
                    "from": "+3620111222",
                    "to": "+3612345678",
                    "media_format": {"encoding": "PCMU", "sample_rate": 8000},
                },
            }
        )

    async def iter_bytes(self):
        return
        yield

    async def receive(self):
        return {"type": "websocket.disconnect"}

    async def send_text(self, data):
        self.sent.append(data)

    async def send_bytes(self, data):
        self.sent.append(data)

    async def close(self, code=1000, reason=None):
        self.client_state = WebSocketState.DISCONNECTED
        self.application_state = WebSocketState.DISCONNECTED


def tenant() -> Tenant:
    return Tenant(
        id="pizza",
        phone_number="+3612345678",
        system_prompt="Te a pizzéria asszisztense vagy.",
        language="hu",
        stt="fake",
        tts="fake",
        tts_voice="v",
        llm="fake",
        tools=[],
        webhook_secret="s",
        transfer_number="",
    )


async def test_run_call_ends_log_when_socket_closes(db_pool):
    calllog = CallLog(db_pool)
    await calllog.start("c1", "pizza", "+3620111222")
    created = {}

    def stt(name, language):
        created["stt"] = (name, language)
        return FrameProcessor()

    def tts(name, voice, language):
        created["tts"] = (name, voice, language)
        return FrameProcessor()

    def llm(name):
        created["llm"] = name
        return FakeLLM()

    async with httpx.AsyncClient() as client:
        deps = CallDeps(
            calllog=calllog,
            client=client,
            settings=Settings(
                database_url="postgresql://x",
                public_base_url="https://x",
                telnyx_api_key="",
            ),
            providers=Providers(make_stt=stt, make_tts=tts, make_llm=llm),
        )
        await run_call(FakeWebSocket(), tenant(), "c1", deps)

    call = await calllog.get("c1")
    assert call["ended_at"] is not None
    assert call["end_reason"] == "hangup"
    assert created == {
        "stt": ("fake", "hu"),
        "tts": ("fake", "v", "hu"),
        "llm": "fake",
    }


async def test_run_call_logs_error_and_closes_log_on_unknown_provider(db_pool):
    from callhandler.providers import UnknownProviderError

    calllog = CallLog(db_pool)
    await calllog.start("c2", "pizza", "+3620111222")
    t = tenant().model_copy(update={"stt": "nope"})

    async with httpx.AsyncClient() as client:
        deps = CallDeps(
            calllog=calllog,
            client=client,
            settings=Settings(
                database_url="postgresql://x",
                public_base_url="https://x",
                telnyx_api_key="",
            ),
        )
        with pytest.raises(UnknownProviderError):
            await run_call(FakeWebSocket(), t, "c2", deps)

    call = await calllog.get("c2")
    assert call["end_reason"] == "error"
    assert [e["kind"] for e in call["events"]] == ["error"]
