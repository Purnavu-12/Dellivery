"""Loopback evaluator with synthetic shipments and in-memory storage."""

from uuid import uuid4

import httpx
import uvicorn
from cryptography.fernet import Fernet

from .api import Input, MessageInput, create_app, evaluator_turn
from .config import Settings
from .db import timestamp
from .service import Service


class SyntheticTMS:
    def __init__(self):
        self.writes = {}

    def write(self, awb, action, payload, key):
        self.writes.setdefault(key, (awb, action, dict(payload)))
        return "applied", {}


class DemoService(Service):
    def __init__(self, config, client, clock):
        super().__init__(config, clock=clock, client=client)
        self.synthetic_tms = SyntheticTMS()

    def tms_for(self, conversation):
        return self.synthetic_tms


class StartDemo(Input):
    pass


def reject_network(_request):
    raise RuntimeError("The evaluator demo has no outbound network access")


def create_demo_app(clock=timestamp):
    config = Settings(
        database_url="sqlite:///:memory:", encryption_key=Fernet.generate_key().decode(),
        redis_url="", ops_token="", ops_accounts={}, eval_mode=False, eval_token="",
        sandbox_enabled=False, live_configured=False, poll_sandbox=False,
        sandbox_url="", sandbox_key="", live_url="", live_key="",
        model_url="", model_key="", model_name="",
    )
    client = httpx.Client(transport=httpx.MockTransport(reject_network), trust_env=False)
    service = DemoService(config, client, clock)
    app = create_app(config, service, evaluator_only=True)

    @app.post("/api/demo-eval/conversations")
    def start_demo(_body: StartDemo):
        shipment = f"DEMO-{uuid4().hex}"
        cid = service.start({
            "awb": shipment, "ndr_id": shipment, "reason_code": "CUSTOMER_NOT_REACHABLE",
            "brand": "Dellivery Demo", "language": "en",
        }, "eval", "demo")
        return {"conversation_id": cid, "messages": service.replies(cid)}

    @app.post("/api/demo-eval/conversations/{id}/messages")
    def demo_message(id: str, body: MessageInput):
        return evaluator_turn(service, id, body.text)

    return app


if __name__ == "__main__":
    uvicorn.run(create_demo_app(), host="127.0.0.1", port=8001, access_log=False)
