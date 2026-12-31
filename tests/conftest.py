import os
import uuid

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg_pool import AsyncConnectionPool

from callhandler.db import apply_schema

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql://callhandler:callhandler@localhost:55432/callhandler_test",
)


@pytest.fixture
async def db_pool():
    schema = f"t_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as admin:
        admin.execute(f'CREATE SCHEMA "{schema}"')
    url = make_conninfo(
        TEST_DATABASE_URL, options=f"-c search_path={schema}"
    )
    assert conninfo_to_dict(url)["options"]
    pool = AsyncConnectionPool(url, open=False)
    await pool.open(wait=True)
    await apply_schema(pool)
    try:
        yield pool
    finally:
        await pool.close()
        with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as admin:
            admin.execute(f'DROP SCHEMA "{schema}" CASCADE')
