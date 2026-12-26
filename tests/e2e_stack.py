"""Run Dellivery with an isolated database and a synthetic TMS over HTTP."""

from collections import defaultdict
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from cryptography.fernet import Fernet
from fastapi import Header, HTTPException

from dellivery.api import create_app
from dellivery.config import Settings
from dellivery.policy import IST
from dellivery.service import Service


HOST = "127.0.0.1"
PORT = 3101
START = datetime(2026, 12, 21, 10, tzinfo=IST)


def build_app(database_path):
    settings = replace(
        Settings(), database_url=f"sqlite:///{database_path.as_posix()}", redis_url="",
        encryption_key=Fernet.generate_key().decode(), ops_token="synthetic-operator",
        sandbox_url=f"http://{HOST}:{PORT}", sandbox_key="synthetic-chat-tms",
        sandbox_enabled=True, eval_mode=True, eval_token="", live_configured=False,
        poll_sandbox=False, model_url="", tms_webhook_secret="",
    )
    app = create_app(settings, Service(settings, clock=lambda: int(START.timestamp())))
    timeline = defaultdict(dict)
    attempts = defaultdict(int)

    def authorize(awb, authorization):
        channel = awb.split("-", 1)[0]
        token = {"CHAT": "synthetic-chat-tms", "EVAL": "synthetic-eval-tms"}.get(channel)
        if token is None or authorization != f"Bearer {token}":
            raise HTTPException(401)

    @app.get("/v1/ndr")
    async def ndr(awb: str, authorization: str = Header()):
        authorize(awb, authorization)
        return {"data": [{
            "awb": awb, "ndr_id": f"NDR-{awb}", "reason_code": "CUSTOMER_NOT_REACHABLE",
            "brand": "Synthetic", "language": "en", "attempted_at": START.isoformat(),
        }], "next_page": None}

    @app.post("/v1/shipments/{awb}/reattempt")
    async def reattempt(awb: str, payload: dict, authorization: str = Header(), idempotency_key: str = Header()):
        authorize(awb, authorization)
        attempts[awb] += 1
        timeline[awb].setdefault(idempotency_key, {
            "type": "reattempt_scheduled", "idempotency_key": idempotency_key, "payload": payload,
        })
        # The shipment changed, but the gateway cannot confirm the write in its response.
        raise HTTPException(502)

    @app.get("/v1/shipments/{awb}")
    async def shipment(awb: str, authorization: str = Header()):
        authorize(awb, authorization)
        return {"timeline": list(timeline[awb].values()), "write_attempts": attempts[awb]}

    return app


if __name__ == "__main__":
    with TemporaryDirectory(prefix="dellivery-e2e-") as directory:
        app = build_app(Path(directory) / "stack.db")
        uvicorn.run(app, host=HOST, port=PORT, access_log=False)
