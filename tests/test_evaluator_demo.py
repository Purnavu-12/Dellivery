from datetime import datetime

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from dellivery import demo
from dellivery.api import create_app
from dellivery.config import Settings
from dellivery.policy import IST


def test_keyless_demo_runs_the_evaluator_workflow(monkeypatch):
    tms = demo.SyntheticTMS()
    monkeypatch.setattr(demo, "SyntheticTMS", lambda: tms)
    monday = int(datetime(2026, 12, 21, 10, tzinfo=IST).timestamp())
    with TestClient(demo.create_demo_app(clock=lambda: monday)) as client:
        start = "/api/demo-eval/conversations"
        assert client.post(start, json={"awb": "EXTERNAL-SHIPMENT"}).status_code == 422
        assert client.post("/api/eval/conversations", json={}).status_code == 404
        assert client.get("/api/ops/messaging").status_code == 404

        first = client.post(start, json={}).raise_for_status().json()
        second = client.post(start, json={}).raise_for_status().json()
        assert first["conversation_id"] != second["conversation_id"]
        assert "couldn’t deliver" in first["messages"][0]["text"]
        path = f"{start}/{first['conversation_id']}/messages"
        proposed = client.post(path, json={"text": "tomorrow morning"}).raise_for_status().json()
        assert "2026-12-22 · morning" in proposed["messages"][0]["text"]
        assert not tms.writes

        confirmed = client.post(path, json={"text": "YES"}).raise_for_status().json()
        assert confirmed == {"messages": [{"text": "Your confirmed change has been recorded."}]}
        assert client.post(path, json={"text": "YES"}).raise_for_status().json() == {"messages": []}
        [(awb, action, payload)] = tms.writes.values()
        assert awb.startswith("DEMO-") and action == "reattempt"
        assert (payload["date"], payload["slot"]) == ("2026-12-22", "morning")


def test_demo_uses_current_ist_date_when_proposing_and_confirming(monkeypatch):
    tms = demo.SyntheticTMS()
    monkeypatch.setattr(demo, "SyntheticTMS", lambda: tms)
    now = datetime(2026, 12, 26, 17, tzinfo=IST)
    with TestClient(demo.create_demo_app(clock=lambda: int(now.timestamp()))) as client:
        start = "/api/demo-eval/conversations"
        cid = client.post(start, json={}).raise_for_status().json()["conversation_id"]
        path = f"{start}/{cid}/messages"

        def send(text):
            return client.post(path, json={"text": text}).raise_for_status().json()["messages"][0]["text"]

        assert "excluding Sunday" in send("tomorrow morning")
        assert "2026-12-28 · morning" in send("Monday morning")
        assert not tms.writes

        now = datetime(2026, 12, 29, 0, 5, tzinfo=IST)
        assert "excluding Sunday" in send("YES")
        assert not tms.writes
        assert "2026-12-30 · morning" in send("tomorrow morning")
        assert send("YES") == "Your confirmed change has been recorded."
        [(_, _, payload)] = tms.writes.values()
        assert payload["date"] == "2026-12-30"


def test_regular_evaluator_still_requires_a_sandbox_key():
    config = Settings(
        database_url="sqlite:///:memory:", encryption_key=Fernet.generate_key().decode(),
        redis_url="", ops_token="", ops_accounts={}, eval_mode=True, eval_token="",
        sandbox_enabled=False, live_configured=False,
    )
    with TestClient(create_app(config, evaluator_only=True)) as client:
        response = client.post("/api/eval/conversations", json={"awb": "SYNTHETIC"})
        assert response.status_code == 422
        assert response.json() == {"detail": "invalid_request"}
        assert client.post("/api/demo-eval/conversations", json={}).status_code == 404
