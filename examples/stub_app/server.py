import hmac
import json
import time

from fastapi import FastAPI, HTTPException, Request

from callhandler.webhook import sign

MENU = {"margherita": 2490, "szalámis": 2790, "sonkás": 2690}
MAX_SKEW_S = 300


def create_app(secret: str) -> FastAPI:
    app = FastAPI()
    app.state.orders = []

    async def verified_body(request: Request) -> dict:
        raw = await request.body()
        ts = request.headers.get("X-Timestamp", "")
        given = request.headers.get("X-Signature", "")
        try:
            fresh = abs(time.time() - int(ts)) <= MAX_SKEW_S
        except ValueError:
            fresh = False
        if not fresh or not hmac.compare_digest(given, sign(secret, ts, raw)):
            raise HTTPException(status_code=401, detail="bad signature")
        return json.loads(raw)

    @app.post("/lookup_menu")
    async def lookup_menu(request: Request):
        await verified_body(request)
        return {"menu": MENU}

    @app.post("/place_order")
    async def place_order(request: Request):
        body = await verified_body(request)
        app.state.orders.append(body["arguments"])
        return {"order_id": len(app.state.orders), "status": "accepted"}

    return app


if __name__ == "__main__":
    import os

    import uvicorn

    uvicorn.run(create_app(os.environ["WEBHOOK_SECRET"]), port=9000)
