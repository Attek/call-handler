from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool


class CallLog:
    """Transcripts, tool calls and timings only; audio is never stored."""

    def __init__(self, pool: AsyncConnectionPool):
        self._pool = pool

    async def start(self, call_id: str, tenant_id: str, from_number: str | None) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                "INSERT INTO calls (call_id, tenant_id, from_number) VALUES (%s, %s, %s)"
                " ON CONFLICT (call_id) DO NOTHING",
                (call_id, tenant_id, from_number),
            )

    async def _event(self, call_id: str, kind: str, data: dict[str, Any]) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                "INSERT INTO call_events (call_id, kind, data) VALUES (%s, %s, %s)",
                (call_id, kind, Jsonb(data)),
            )

    async def add_turn(self, call_id: str, role: str, text: str) -> None:
        await self._event(call_id, "turn", {"role": role, "text": text})

    async def add_tool_call(
        self, call_id: str, name: str, args: dict, ok: bool, duration_ms: int
    ) -> None:
        await self._event(
            call_id,
            "tool_call",
            {"name": name, "args": args, "ok": ok, "duration_ms": duration_ms},
        )

    async def add_timing(self, call_id: str, stage: str, ms: int) -> None:
        await self._event(call_id, "timing", {"stage": stage, "ms": ms})

    async def add_error(self, call_id: str, message: str) -> None:
        await self._event(call_id, "error", {"message": message})

    async def end(self, call_id: str, reason: str) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                "UPDATE calls SET ended_at = now(), end_reason = %s WHERE call_id = %s",
                (reason, call_id),
            )

    async def get(self, call_id: str) -> dict | None:
        async with self._pool.connection() as conn:
            conn.row_factory = dict_row
            cur = await conn.execute("SELECT * FROM calls WHERE call_id = %s", (call_id,))
            call = await cur.fetchone()
            if call is None:
                return None
            cur = await conn.execute(
                "SELECT kind, data, at FROM call_events WHERE call_id = %s ORDER BY id",
                (call_id,),
            )
            call["events"] = await cur.fetchall()
            return call

    async def purge_older_than(self, days: int) -> int:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "DELETE FROM calls WHERE started_at < now() - make_interval(days => %s)",
                (days,),
            )
            return cur.rowcount
