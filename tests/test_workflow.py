from dataclasses import replace
from datetime import datetime

import httpx
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select

from dellivery.api import create_app
from dellivery.config import Settings
from dellivery.db import Conversation, Message, Suppression, WriteIntent
from dellivery.integrations import Budget, TMS, operation_key
from dellivery.metrics import live_metrics
from dellivery.policy import IST, model_input, opt_out, valid_date
from dellivery.service import Service


START = int(datetime(2026, 12, 21, 10, tzinfo=IST).timestamp())
EVENT = {
    "awb": "TEST0001", "ndr_id": "NDR0001", "reason_code": "CUSTOMER_NOT_REACHABLE",
    "brand": "Synthetic", "attempted_at": "2026-12-21T09:55:00+05:30",
    "address": {"city": "Pune"},
}


def settings(**changes):
    return replace(Settings(), database_url="sqlite:///:memory:", encryption_key=Fernet.generate_key().decode(),
                   ops_token="test-operator", **changes)


def service_for(config, transport=None, clock=None):
    service = Service(config, clock=clock or (lambda: START), client=httpx.Client(transport=transport), sleep=lambda _: None)
    service.store.initialize()
    return service


def test_date_stop_and_private_model_projection():
    today = datetime.fromtimestamp(START, IST).date()
    assert valid_date("2026-12-21", today)
    assert valid_date("2026-12-24", today)
    assert not valid_date("2026-12-25", today)
    sunday = datetime(2026, 12, 27, tzinfo=IST).date()
    assert not valid_date(sunday.isoformat(), sunday)
    assert all(opt_out(text) for text in ["STOP", "msg mat karo", "मैसेज मत करो", "நிறுத்துங்கள்"])
    assert not opt_out("don't stop")
    assert model_input("tomorrow morning 5555555555 floor-18 maple avenue") == "tomorrow morning"


def test_eval_confirmation_persists_then_reconciles_lost_write():
    keys = []
    applied = {}
    service = None

    def transport(request):
        if request.method == "GET" and request.url.path == "/v1/ndr":
            assert request.headers["Authorization"] == "Bearer evaluator-secret"
            return httpx.Response(200, json={"data": [EVENT], "next_page": None})
        if request.method == "POST":
            from json import loads
            key = request.headers["Idempotency-Key"]
            keys.append(key)
            if key not in applied:
                with service.store.session() as session:
                    assert session.get(WriteIntent, key).status == "pending"
                applied[key] = loads(request.content)
            raise httpx.ReadTimeout("synthetic response loss", request=request)
        return httpx.Response(200, json={"next_attempt": next(iter(applied.values()))})

    config = settings(eval_mode=True)
    service = service_for(config, httpx.MockTransport(transport))
    with TestClient(create_app(config, service)) as api:
        created = api.post("/api/eval/conversations", json={"awb": "TEST0001", "tms_api_key": "evaluator-secret"})
        assert created.status_code == 200
        cid = created.json()["conversation_id"]
        url = "/api/eval/conversations/" + cid + "/messages"
        proposal = api.post(url, json={"text": "tomorrow morning"}).json()
        assert "2026-12-22" in proposal["messages"][0]["text"]
        assert not keys
        response = api.post(url, json={"text": "YES"})
        assert response.json() == {"messages": [{"text": "Your confirmed change has been recorded."}]}
        assert len(keys) == 3 and len(set(keys)) == len(applied) == 1
        assert api.post(url, json={"text": "YES"}).json() == {"messages": []}
    with service.store.session() as session:
        assert session.get(WriteIntent, keys[0]).status == "reconciled"
        assert session.get(Conversation, cid).state == "RESOLVED"


def test_opt_out_and_kill_switch_isolate_other_channels():
    config = settings(live_configured=True, sandbox_key="sandbox-key", live_key="live-key",
                      live_url="https://tms.invalid", initial_template="ndr_initial", reminder_template="ndr_reminder")
    calls = []

    def transport(request):
        if request.url.host == "graph.facebook.com":
            calls.append(request)
            return httpx.Response(200, json={"messages": [{"id": "provider-message"}]})
        return httpx.Response(200, json={"opted_out": True})

    service = service_for(config, httpx.MockTransport(transport))
    service.whatsapp.settings = replace(config, whatsapp_version="v26.0", whatsapp_phone_id="123456")
    live = service.start(EVENT, "live", "pilot", destination="919000000001", approved=True)
    sandbox = service.start(EVENT, "sandbox", "sandbox")
    evaluation = service.start(EVENT, "eval", "eval", key="eval-key")
    service.process_due()
    assert not calls
    assert service.replies(sandbox) and service.replies(evaluation)
    service.toggle(True)
    service.toggle(False)
    service.inbound(evaluation, "tomorrow morning", "eval")
    assert "2026-12-22" in service.replies(evaluation)[-1]["text"]
    service.live_inbound("919000000001", "stop-test", "STOP")
    service.execute_writes(live)
    service.toggle(True)
    service.process_due()
    assert not calls
    with service.store.session() as session:
        row = session.get(Conversation, live)
        assert row.state == "OPTED_OUT"
        assert session.get(Suppression, row.subject)
        assert [m.status for m in session.scalars(select(Message).filter_by(conversation_id=live, role="agent"))] == ["cancelled"]
        assert session.scalar(select(WriteIntent).filter_by(conversation_id=live)).status == "applied"


def test_pause_blocks_dispatch_and_resume_requires_current_gate():
    current = [START]
    config = settings(live_configured=True, initial_template="ndr_initial", reminder_template="ndr_reminder",
                      whatsapp_version="v26.0", whatsapp_phone_id="123456")
    calls = []
    def transport(request):
        calls.append(request)
        return httpx.Response(200, json={"messages": [{"id": "provider-123"}]})
    service = service_for(config, httpx.MockTransport(transport), lambda: current[0])
    live = service.start(EVENT, "live", "pilot", destination="919000000002", approved=True)
    service.process_due()
    assert not calls
    service.toggle(True)
    current[0] += 6
    service.process_due()
    assert len(calls) == 1
    service.receipt("provider-123", "delivered", current[0])
    service.toggle(False)
    current[0] += 60 * 46
    service.process_due()
    service.process_due()
    assert len(calls) == 1
    with service.store.session() as session:
        assert session.get(Conversation, live).contacted_at is not None
        assert not session.get(Conversation, live).owner


def test_no_reply_reminder_and_webhook_poll_dedup():
    current = [START]
    service = service_for(settings(), clock=lambda: current[0])
    cid = service.start(EVENT, "sandbox", "sandbox")
    assert cid == service.start(EVENT, "sandbox", "sandbox")
    current[0] += 60 * 45
    service.process_due(cid)
    service.process_due(cid)
    assert len(service.replies(cid)) == 2
    current[0] += 60 * 75
    service.process_due(cid)
    with service.store.session() as session:
        assert session.get(Conversation, cid).state == "HANDED_TO_OPS"


def test_operator_lease_and_pincode_rejection():
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"serviceable": False}))
    c = settings(sandbox_key="sandbox-key")
    service = service_for(c, transport)
    cid = service.start({**EVENT, "reason_code": "ADDRESS_ISSUE"}, "sandbox", "sandbox")
    ids = service.inbound(cid, "12 Test Street, Landmark: Test Park, pincode: 100001", "sandbox")
    assert "unserviceable" in service.replies(cid, ids)[0]["text"]
    service.operator(cid, "take")
    assert not service.inbound(cid, "Tomorrow morning", "sandbox")
    assert service.detail(cid)["owner"] == "pilot-ops"
    service.operator(cid, "release")
    assert service.detail(cid)["owner"] is None


def test_metric_denominators_are_unique_and_live_only():
    service = service_for(settings())
    rto = service.start(EVENT, "live", "pilot", destination="919000000003", approved=True)
    rescue = service.start({**EVENT, "awb": "TEST0002", "ndr_id": "NDR0002"}, "live", "pilot", destination="919000000004", approved=True)
    duplicate = service.start({**EVENT, "ndr_id": "NDR0003"}, "live", "pilot", destination="919000000005", approved=True)
    service.start(EVENT, "sandbox", "sandbox")
    with service.store.session.begin() as session:
        c = session.get(Conversation, rto)
        c.contacted_at = START
        c.state = "RTO_CONFIRMED"
        service.write_intent(session, c, "rto", {"reason": "customer_refused"})
        session.flush()
        session.scalar(select(WriteIntent).filter_by(conversation_id=rto)).status = "applied"
        c = session.get(Conversation, rescue)
        c.contacted_at = START
        c.reattempt_confirmed = True
        c.delivery = "reattempt_delivered"
        c.rescued = True
        session.get(Conversation, duplicate).contacted_at = START
    service.set_cost(725)
    with service.store.session() as session:
        result = live_metrics(session)
    assert result["rto_rate"] == 1 / 2
    assert result["reattempt_success"] == 1 / 1
    assert result["cost_per_rescue_inr"] == 7.25


def test_tms_budget_retry_after_and_stable_key():
    calls = []
    sleeps = []

    def transport(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "2"})
        return httpx.Response(200, json={"data": [], "next_page": None})

    budget = Budget(monotonic=lambda: 100)
    tms = TMS("https://tms.invalid", "sample-key", budget, httpx.Client(transport=httpx.MockTransport(transport)), sleeps.append)
    assert tms.page(2)["next_page"] is None
    assert len(calls) == 2 and calls[0].url.params["page"] == "2" and sleeps == [2]
    assert all(budget.acquire("tenant", False) for _ in range(24))
    assert not budget.acquire("tenant", False)
    assert all(budget.acquire("tenant", True) for _ in range(6))
    assert not budget.acquire("tenant", True)
    assert operation_key("a", "b", "c", "address", {"city": "x", "pincode": "1"}) == operation_key("a", "b", "c", "address", {"pincode": "1", "city": "x"})


def test_api_disabled_and_auth_does_not_leak_inputs():
    config = settings()
    with TestClient(create_app(config, service_for(config))) as api:
        assert api.get("/api/ops/messaging").status_code == 401
        assert api.post("/api/eval/conversations", json={"awb": "TEST0001", "tms_api_key": "secret"}).status_code == 404
        response = api.put("/api/ops/messaging", headers={"Authorization": "Bearer test-operator"}, json={"enabled": False})
        assert response.status_code == 200 and response.json() == {"enabled": False}
