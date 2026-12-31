from importlib import resources

from psycopg_pool import AsyncConnectionPool


async def create_pool(url: str) -> AsyncConnectionPool:
    pool = AsyncConnectionPool(url, open=False)
    await pool.open(wait=True)
    return pool


async def apply_schema(pool: AsyncConnectionPool) -> None:
    sql = resources.files("callhandler").joinpath("schema.sql").read_text()
    async with pool.connection() as conn:
        await conn.execute(sql)
