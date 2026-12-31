from callhandler.db import apply_schema


async def test_apply_schema_is_idempotent(db_pool):
    await apply_schema(db_pool)
    await apply_schema(db_pool)
    async with db_pool.connection() as conn:
        cur = await conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = current_schema()"
        )
        tables = {r[0] for r in await cur.fetchall()}
    assert {"tenants", "calls", "call_events"} <= tables
