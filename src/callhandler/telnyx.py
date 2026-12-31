import httpx

TELNYX_API = "https://api.telnyx.com/v2"


async def transfer(
    client: httpx.AsyncClient, api_key: str, call_control_id: str, to: str
) -> bool:
    resp = await client.post(
        f"{TELNYX_API}/calls/{call_control_id}/actions/transfer",
        headers={"Authorization": f"Bearer {api_key}"},
        json={"to": to},
    )
    return resp.is_success
