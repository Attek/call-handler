from callhandler.tenants import Tenant, TenantStore, ToolSpec


def make_tenant(number="+3612345678", tid="pizza") -> Tenant:
    return Tenant(
        id=tid,
        phone_number=number,
        system_prompt="Te egy pizzéria asszisztense vagy.",
        language="hu",
        stt="deepgram",
        tts="elevenlabs",
        tts_voice="v1",
        llm="anthropic",
        tools=[
            ToolSpec(
                name="create_order",
                description="Rendelés",
                parameters={"type": "object", "properties": {}},
                webhook_url="https://example.com/hook",
            )
        ],
        webhook_secret="s3cret",
        transfer_number="+3611111111",
    )


async def test_upsert_and_lookup_by_number(db_pool):
    store = TenantStore(db_pool)
    t = make_tenant()
    await store.upsert(t)
    assert await store.get_by_number("+3612345678") == t
    assert [x.id for x in await store.list()] == ["pizza"]


async def test_upsert_updates_existing(db_pool):
    store = TenantStore(db_pool)
    await store.upsert(make_tenant())
    changed = make_tenant()
    changed.system_prompt = "új"
    await store.upsert(changed)
    assert (await store.get_by_number("+3612345678")).system_prompt == "új"
    assert len(await store.list()) == 1


async def test_lookup_unknown_returns_none(db_pool):
    assert await TenantStore(db_pool).get_by_number("+3699999999") is None


async def test_number_normalization(db_pool):
    store = TenantStore(db_pool)
    await store.upsert(make_tenant(number="0036 1 234 5678"))
    for q in ("+3612345678", "003612345678", "+36 1 234-5678"):
        assert (await store.get_by_number(q)).id == "pizza"
