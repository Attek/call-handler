from callhandler.calllog import CallLog


async def test_turns_and_tool_calls_roundtrip(db_pool):
    log = CallLog(db_pool)
    await log.start("c1", "pizza", "+36301234567")
    await log.add_turn("c1", "user", "Egy pizzát kérek")
    await log.add_tool_call("c1", "create_order", {"item": "margherita"}, True, 120)
    await log.add_timing("c1", "stt", 300)
    await log.add_error("c1", "boom")
    await log.end("c1", "hangup")

    call = await log.get("c1")
    assert call["tenant_id"] == "pizza"
    assert call["from_number"] == "+36301234567"
    assert call["end_reason"] == "hangup"
    assert call["ended_at"] is not None
    kinds = [e["kind"] for e in call["events"]]
    assert kinds == ["turn", "tool_call", "timing", "error"]
    assert call["events"][0]["data"] == {"role": "user", "text": "Egy pizzát kérek"}
    assert call["events"][1]["data"] == {
        "name": "create_order",
        "args": {"item": "margherita"},
        "ok": True,
        "duration_ms": 120,
    }


async def test_purge_removes_only_old_calls(db_pool):
    log = CallLog(db_pool)
    await log.start("old", "pizza", None)
    await log.start("recent", "pizza", None)
    await log.add_turn("old", "user", "x")
    async with db_pool.connection() as conn:
        await conn.execute(
            "UPDATE calls SET started_at = now() - interval '31 days' WHERE call_id='old'"
        )
        await conn.execute(
            "UPDATE calls SET started_at = now() - interval '29 days' WHERE call_id='recent'"
        )

    assert await log.purge_older_than(30) == 1
    assert await log.get("recent") is not None
    assert await log.get("old") is None
