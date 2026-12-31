import hashlib
import hmac
import json
import time

import httpx
from pydantic import BaseModel

from callhandler.tenants import Tenant, ToolSpec

MAX_RESPONSE_BYTES = 64 * 1024
ATTEMPTS = 2


class ToolResult(BaseModel):
    ok: bool
    data: dict | None = None
    error: str | None = None


def sign(secret: str, timestamp: str, body: bytes) -> str:
    msg = timestamp.encode() + b"." + body
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()


async def call_tool(
    tenant: Tenant, tool: ToolSpec, call_id: str, arguments: dict, client: httpx.AsyncClient
) -> ToolResult:
    body = json.dumps(
        {"tenant_id": tenant.id, "call_id": call_id, "tool": tool.name, "arguments": arguments}
    ).encode()
    error = "unknown error"
    for _ in range(ATTEMPTS):
        ts = str(int(time.time()))
        headers = {
            "Content-Type": "application/json",
            "X-Timestamp": ts,
            "X-Signature": sign(tenant.webhook_secret, ts, body),
        }
        try:
            resp = await client.post(tool.webhook_url, content=body, headers=headers)
        except httpx.HTTPError as e:
            error = f"request failed: {type(e).__name__}"
            continue
        if resp.status_code >= 500:
            error = f"server error {resp.status_code}"
            continue
        if resp.status_code >= 400:
            return ToolResult(ok=False, error=f"client error {resp.status_code}")
        if len(resp.content) > MAX_RESPONSE_BYTES:
            return ToolResult(ok=False, error="response too large")
        try:
            data = resp.json()
        except ValueError:
            return ToolResult(ok=False, error="invalid JSON response")
        if not isinstance(data, dict):
            return ToolResult(ok=False, error="response is not a JSON object")
        return ToolResult(ok=True, data=data)
    return ToolResult(ok=False, error=error)
