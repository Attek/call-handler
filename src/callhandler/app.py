from xml.sax.saxutils import escape, quoteattr

import httpx
from fastapi import FastAPI, Form, WebSocket
from fastapi.responses import Response

from callhandler import telnyx
from callhandler.pipeline import CallDeps, run_call as default_run_call
from callhandler.settings import Settings

SORRY = "Elnézést, jelenleg nem tudjuk fogadni a hívását. Kérjük, hívjon később."


def _twiml(body: str) -> Response:
    xml = f'<?xml version="1.0" encoding="UTF-8"?><Response>{body}</Response>'
    return Response(xml, media_type="application/xml")


def create_app(
    settings: Settings,
    tenants,
    calllog,
    run_call=default_run_call,
    client: httpx.AsyncClient | None = None,
) -> FastAPI:
    app = FastAPI()
    http = client or httpx.AsyncClient(timeout=settings.webhook_timeout_s)
    deps = CallDeps(calllog=calllog, client=http, settings=settings)
    pending: dict[str, object] = {}  # call_id -> Tenant, between webhook and stream

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok"}

    @app.post("/telnyx/voice")
    async def voice(
        To: str = Form(...), From: str = Form(""), CallSid: str = Form(...)
    ):
        tenant = await tenants.get_by_number(To)
        if tenant is None:
            return _twiml(f'<Say language="hu-HU">{escape(SORRY)}</Say><Hangup/>')
        await calllog.start(CallSid, tenant.id, From or None)
        pending[CallSid] = tenant
        host = settings.public_base_url.split("://", 1)[-1].rstrip("/")
        url = quoteattr(f"wss://{host}/telnyx/stream/{CallSid}")
        return _twiml(f"<Connect><Stream url={url}/></Connect>")

    @app.websocket("/telnyx/stream/{call_id}")
    async def stream(websocket: WebSocket, call_id: str):
        tenant = pending.pop(call_id, None)
        if tenant is None:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        try:
            await run_call(websocket, tenant, call_id, deps)
        except Exception as exc:
            await calllog.add_error(call_id, f"pipeline failed: {exc}")
            ok = False
            if tenant.transfer_number and settings.telnyx_api_key:
                try:
                    ok = await telnyx.transfer(
                        http, settings.telnyx_api_key, call_id, tenant.transfer_number
                    )
                except httpx.HTTPError as err:
                    await calllog.add_error(call_id, f"transfer failed: {err}")
            if not ok:
                await calllog.add_error(call_id, "caller not transferred")
            try:
                await websocket.close()
            except RuntimeError:
                pass

    return app
