import argparse
import asyncio
import json
import sys
from pathlib import Path

import httpx
import uvicorn

from callhandler.app import create_app
from callhandler.calllog import CallLog
from callhandler.db import apply_schema, create_pool
from callhandler.settings import get_settings
from callhandler.tenants import Tenant, TenantStore


async def _tenants_add(path: str) -> int:
    tenant = Tenant(**json.loads(Path(path).read_text()))
    pool = await create_pool(get_settings().database_url)
    try:
        await apply_schema(pool)
        await TenantStore(pool).upsert(tenant)
    finally:
        await pool.close()
    print(f"tenant saved: {tenant.id}")
    return 0


async def _tenants_list() -> int:
    pool = await create_pool(get_settings().database_url)
    try:
        await apply_schema(pool)
        for t in await TenantStore(pool).list():
            print(f"{t.id}\t{t.phone_number}\t{len(t.tools)} tools")
    finally:
        await pool.close()
    return 0


async def _purge_logs() -> int:
    settings = get_settings()
    pool = await create_pool(settings.database_url)
    try:
        await apply_schema(pool)
        n = await CallLog(pool).purge_older_than(settings.log_retention_days)
    finally:
        await pool.close()
    print(f"purged {n} calls")
    return 0


async def _serve(host: str, port: int) -> int:
    settings = get_settings()
    pool = await create_pool(settings.database_url)
    try:
        await apply_schema(pool)
        async with httpx.AsyncClient(timeout=settings.webhook_timeout_s) as client:
            app = create_app(settings, TenantStore(pool), CallLog(pool), client=client)
            server = uvicorn.Server(uvicorn.Config(app, host=host, port=port))
            await server.serve()
    finally:
        await pool.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="callhandler")
    sub = parser.add_subparsers(dest="cmd", required=True)
    tenants = sub.add_parser("tenants").add_subparsers(dest="action", required=True)
    add = tenants.add_parser("add")
    add.add_argument("file")
    tenants.add_parser("list")
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="0.0.0.0")
    serve.add_argument("--port", type=int, default=8000)
    sub.add_parser("purge-logs")

    args = parser.parse_args(argv)
    if args.cmd == "tenants" and args.action == "add":
        return asyncio.run(_tenants_add(args.file))
    if args.cmd == "tenants":
        return asyncio.run(_tenants_list())
    if args.cmd == "serve":
        return asyncio.run(_serve(args.host, args.port))
    return asyncio.run(_purge_logs())


if __name__ == "__main__":
    sys.exit(main())
