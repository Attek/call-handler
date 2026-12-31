import re

from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel


class ToolSpec(BaseModel):
    name: str
    description: str
    parameters: dict
    webhook_url: str


class Tenant(BaseModel):
    id: str
    phone_number: str
    system_prompt: str
    language: str
    stt: str
    tts: str
    tts_voice: str
    llm: str
    tools: list[ToolSpec]
    webhook_secret: str
    transfer_number: str


def normalize_number(number: str) -> str:
    n = re.sub(r"[^\d+]", "", number)
    if n.startswith("00"):
        n = "+" + n[2:]
    return n


class TenantStore:
    def __init__(self, pool: AsyncConnectionPool):
        self._pool = pool

    async def upsert(self, t: Tenant) -> None:
        number = normalize_number(t.phone_number)
        config = t.model_copy(update={"phone_number": number}).model_dump(
            exclude={"id", "phone_number"}
        )
        async with self._pool.connection() as conn:
            await conn.execute(
                "INSERT INTO tenants (id, phone_number, config) VALUES (%s, %s, %s) "
                "ON CONFLICT (id) DO UPDATE SET "
                "phone_number = EXCLUDED.phone_number, config = EXCLUDED.config",
                (t.id, number, Jsonb(config)),
            )

    async def get_by_number(self, number: str) -> Tenant | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT id, phone_number, config FROM tenants WHERE phone_number = %s",
                (normalize_number(number),),
            )
            row = await cur.fetchone()
        return self._row(row) if row else None

    async def list(self) -> list[Tenant]:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT id, phone_number, config FROM tenants ORDER BY id"
            )
            rows = await cur.fetchall()
        return [self._row(r) for r in rows]

    @staticmethod
    def _row(row) -> Tenant:
        return Tenant(id=row[0], phone_number=row[1], **row[2])
