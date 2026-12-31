import time
from dataclasses import dataclass, field

import httpx
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.frames.frames import EndFrame
from pipecat.observers.user_bot_latency_observer import UserBotLatencyObserver
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
)
from pipecat.runner.utils import parse_telephony_websocket
from pipecat.serializers.telnyx import TelnyxFrameSerializer
from pipecat.transports.websocket.fastapi import (
    FastAPIWebsocketParams,
    FastAPIWebsocketTransport,
)
from pipecat.workers.runner import WorkerRunner

from callhandler import telnyx
from callhandler.calllog import CallLog
from callhandler.providers import Providers
from callhandler.settings import Settings
from callhandler.tenants import Tenant
from callhandler.tools import CallContext, build_tool_definitions, dispatch
from callhandler.webhook import ToolResult

SAMPLE_RATE = 8000


@dataclass
class CallDeps:
    calllog: CallLog
    client: httpx.AsyncClient
    settings: Settings
    providers: Providers = field(default_factory=Providers)


def _tools_schema(tenant: Tenant) -> ToolsSchema:
    schemas = []
    for d in build_tool_definitions(tenant):
        fn = d["function"]
        params = fn["parameters"]
        schemas.append(
            FunctionSchema(
                name=fn["name"],
                description=fn["description"],
                properties=params.get("properties", {}),
                required=params.get("required", []),
            )
        )
    return ToolsSchema(standard_tools=schemas)


async def _telnyx_transfer(
    deps: CallDeps, call_control_id: str, to_number: str
) -> bool:
    return await telnyx.transfer(
        deps.client, deps.settings.telnyx_api_key, call_control_id, to_number
    )


async def run_tool(
    tenant: Tenant, call_ctx: CallContext, calllog: CallLog, name: str, arguments: dict
) -> ToolResult:
    started = time.monotonic()
    result = await dispatch(tenant, call_ctx, name, arguments)
    await calllog.add_tool_call(
        call_ctx.call_id, name, arguments, result.ok, int((time.monotonic() - started) * 1000)
    )
    return result


async def run_call(websocket, tenant: Tenant, call_id: str, deps: CallDeps) -> None:
    calllog = deps.calllog
    reason = "hangup"
    try:
        await _run_call(websocket, tenant, call_id, deps)
    except Exception as exc:
        reason = "error"
        await calllog.add_error(call_id, str(exc))
        raise
    finally:
        await calllog.end(call_id, reason)


async def _run_call(websocket, tenant: Tenant, call_id: str, deps: CallDeps) -> None:
    calllog = deps.calllog
    _, call_data = await parse_telephony_websocket(websocket)
    call_control_id = call_data["call_id"]
    has_api_key = bool(deps.settings.telnyx_api_key)

    serializer = TelnyxFrameSerializer(
        stream_id=call_data["stream_id"],
        outbound_encoding=call_data["outbound_encoding"],
        inbound_encoding="PCMU",
        call_control_id=call_control_id,
        api_key=deps.settings.telnyx_api_key or None,
        params=TelnyxFrameSerializer.InputParams(auto_hang_up=has_api_key),
    )
    transport = FastAPIWebsocketTransport(
        websocket,
        FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            add_wav_header=False,
            serializer=serializer,
        ),
    )

    stt = deps.providers.make_stt(tenant.stt, tenant.language)
    tts = deps.providers.make_tts(tenant.tts, tenant.tts_voice, tenant.language)
    llm = deps.providers.make_llm(tenant.llm)

    context = LLMContext(
        messages=[{"role": "system", "content": tenant.system_prompt}],
        tools=_tools_schema(tenant),
    )
    aggregators = LLMContextAggregatorPair(context)

    pipeline = Pipeline(
        [
            transport.input(),
            stt,
            aggregators.user(),
            llm,
            tts,
            transport.output(),
            aggregators.assistant(),
        ]
    )
    latency = UserBotLatencyObserver()
    worker = PipelineWorker(
        pipeline,
        params=PipelineParams(
            audio_in_sample_rate=SAMPLE_RATE, audio_out_sample_rate=SAMPLE_RATE
        ),
        observers=[latency],
    )

    async def transfer() -> bool:
        if not tenant.transfer_number or not has_api_key:
            return False
        return await _telnyx_transfer(deps, call_control_id, tenant.transfer_number)

    async def hangup() -> None:
        await worker.queue_frame(EndFrame())

    call_ctx = CallContext(
        call_id=call_id, transfer=transfer, hangup=hangup, client=deps.client
    )

    async def on_function_call(params) -> None:
        result = await run_tool(
            tenant, call_ctx, calllog, params.function_name, params.arguments
        )
        await params.result_callback(
            result.data if result.ok else {"error": result.error}
        )

    llm.register_function(None, on_function_call)

    @aggregators.user().event_handler("on_user_turn_stopped")
    async def on_user_turn(aggregator, strategy, message):
        if message.content:
            await calllog.add_turn(call_id, "user", message.content)

    @aggregators.assistant().event_handler("on_assistant_turn_stopped")
    async def on_assistant_turn(aggregator, message):
        if message.content:
            await calllog.add_turn(call_id, "assistant", message.content)

    @latency.event_handler("on_latency_measured")
    async def on_latency(observer, seconds):
        await calllog.add_timing(call_id, "user_to_bot", int(seconds * 1000))

    @transport.event_handler("on_client_disconnected")
    async def on_disconnected(transport, client):
        await worker.cancel(reason="hangup")

    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    await runner.run()
