import importlib.util
import json
import os
import uuid
from pathlib import Path

import httpx
import psycopg
from psycopg.conninfo import make_conninfo

from callhandler import cli
from callhandler.calllog import CallLog
from callhandler.tenants import Tenant, TenantStore
from callhandler.tools import CallContext, dispatch
from callhandler.pipeline import run_tool

ROOT = Path(__file__).parent.parent
SECRET = "s3cret"


def _load_stub():
    spec = importlib.util.spec_from_file_location(
        "stub_server", ROOT / "examples/stub_app/server.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tenant() -> Tenant:
    example = json.loads((ROOT / "examples/tenant.example.json").read_text())
    example["webhook_secret"] = SECRET
    for tool in example["tools"]:
        tool["webhook_url"] = f"http://stub/{tool['name']}"
    return Tenant(**example)


async def test_e2e_text_mode_tool_roundtrip(db_pool):
    stub = _load_stub()
    app = stub.create_app(SECRET)
    tenant = _tenant()
    await TenantStore(db_pool).upsert(tenant)
    calllog = CallLog(db_pool)
    await calllog.start("c1", tenant.id, "+36301234567")

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client:
        ctx = CallContext(
            call_id="c1", transfer=_never, hangup=_never_none, client=client
        )
        # scripted LLM: the caller orders, the model calls place_order
        await calllog.add_turn("c1", "user", "Egy margheritát kérnék")
        result = await run_tool(
            tenant, ctx, calllog, "place_order", {"items": ["margherita"]}
        )
        assert result.ok
        await calllog.add_turn("c1", "assistant", "Rendben, felvettem.")
        bad = await run_tool(tenant, ctx, calllog, "nope", {})
        assert not bad.ok

    call = await calllog.get("c1")
    kinds = [e["kind"] for e in call["events"]]
    assert kinds.count("turn") == 2
    tool_events = [e["data"] for e in call["events"] if e["kind"] == "tool_call"]
    assert tool_events[0]["name"] == "place_order" and tool_events[0]["ok"]
    assert tool_events[1]["ok"] is False
    assert app.state.orders == [{"items": ["margherita"]}]


async def test_stub_rejects_bad_signature():
    stub = _load_stub()
    app = stub.create_app(SECRET)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://stub"
    ) as client:
        resp = await client.post(
            "/lookup_menu",
            content=b"{}",
            headers={"X-Timestamp": "1", "X-Signature": "bad"},
        )
    assert resp.status_code == 401


def test_cli_tenants_add_and_list(monkeypatch, capsys, tmp_path):
    base = os.environ.get(
        "TEST_DATABASE_URL",
        "postgresql://callhandler:callhandler@localhost:55432/callhandler_test",
    )
    schema = f"t_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(base, autocommit=True) as admin:
        admin.execute(f'CREATE SCHEMA "{schema}"')
    try:
        monkeypatch.setenv(
            "DATABASE_URL", make_conninfo(base, options=f"-c search_path={schema}")
        )
        monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.test")
        monkeypatch.setenv("TELNYX_API_KEY", "k")
        cfg = tmp_path / "tenant.json"
        cfg.write_text((ROOT / "examples/tenant.example.json").read_text())
        assert cli.main(["tenants", "add", str(cfg)]) == 0
        assert cli.main(["tenants", "list"]) == 0
        out = capsys.readouterr().out
        assert "pizza" in out
        assert cli.main(["purge-logs"]) == 0
    finally:
        with psycopg.connect(base, autocommit=True) as admin:
            admin.execute(f'DROP SCHEMA "{schema}" CASCADE')


async def _never() -> bool:
    return False


async def _never_none() -> None:
    return None
