from dataclasses import replace
from datetime import datetime
from uuid import uuid4

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select

from dellivery.api import create_app
from dellivery.config import Settings
from dellivery.db import Conversation, Event, Message, Suppression, WriteIntent
from dellivery.integrations import Budget, TMS, operation_key
from dellivery.metrics import live_metrics
from dellivery.policy import IST, model_input, opt_out, valid_date
from dellivery.service import OPT_OUT_RETRY_SECONDS, Service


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


def test_customer_link_is_scoped_and_retries_do_not_repeat_messages_or_writes():
    writes = []
    now = [START]

    def transport(request):
        if request.method == "GET":
            return httpx.Response(200, json={"data": [EVENT], "next_page": None})
        writes.append(request.headers["Idempotency-Key"])
        return httpx.Response(200, json={"ok": True})

    config = settings(sandbox_enabled=True, sandbox_key="test-sandbox")
    service = service_for(config, httpx.MockTransport(transport), lambda: now[0])
    with TestClient(create_app(config, service)) as api:
        ops = {"Authorization": "Bearer test-operator"}
        cid = api.post("/api/ops/sandbox", headers=ops, json={"awb": EVENT["awb"]}).json()["conversation_id"]
        second = service.start({**EVENT, "awb": "TEST0002", "ndr_id": "NDR0002"}, "sandbox", "sandbox")
        route = f"/api/ops/conversations/{cid}"
        assert api.post(f"{route}/chat-link").status_code == 401
        live = service.start(EVENT, "live", "pilot", approved=True, destination="919000000001")
        assert api.post(f"/api/ops/conversations/{live}/chat-link", headers=ops).status_code == 404

        def issue(conversation_id):
            token = api.post(f"/api/ops/conversations/{conversation_id}/chat-link", headers=ops).json()["token"]
            return {"Authorization": f"Bearer {token}"}

        first_link, other_link = issue(cid), issue(second)
        assert api.get("/api/chat", headers=other_link).json()["awb"] == "TEST0002"
        customer = issue(cid)
        assert api.get("/api/chat", headers=first_link).status_code == 404
        opened = api.get("/api/chat", headers=customer).json()
        assert opened["awb"] == EVENT["awb"]
        assert "timeline" not in opened and "owner" not in opened
        assert api.get("/api/ops/conversations", headers=customer).status_code == 401

        def send(text, headers=customer, key=None):
            response = api.post("/api/chat/messages", headers=headers, json={"text": text, "request_id": key or str(uuid4())})
            assert response.status_code == 200, response.text
            return response.json()

        assert api.post(f"{route}/take", headers=ops).status_code == 200
        assert send("Can you help?")["managed_by_operator"] is True
        reply = {"text": "I can help with that.", "request_id": str(uuid4())}
        for _ in range(2):
            assert api.post(f"{route}/message", headers=ops, json=reply).status_code == 200
        thread = api.get("/api/chat", headers=customer).json()["messages"]
        assert [m["text"] for m in thread if m["role"] == "operator"] == [reply["text"]]
        assert api.post(f"{route}/release", headers=ops).status_code == 200
        assert send("tomorrow morning")["state"] == "AWAITING_CONFIRMATION"
        decision = str(uuid4())
        assert send("YES", key=decision)["state"] == "RESOLVED"
        assert send("YES", key=decision)["state"] == "RESOLVED"
        assert len(writes) == 1
        assert api.get("/api/chat", headers=other_link).json()["state"] == "COLLECTING_DETAILS"
        assert api.delete(f"{route}/chat-link", headers=ops).status_code == 200
        assert api.get("/api/chat", headers=customer).status_code == 404
        now[0] += 48 * 3600
        assert api.get("/api/chat", headers=other_link).status_code == 404


def test_customer_chat_offers_only_confirmed_approved_payment_link():
    url = "https://payments.example.test/checkout/demo"

    def transport(request):
        if request.method == "POST":
            return httpx.Response(200, json={"payment_link": url})
        return httpx.Response(200, json={"data": [EVENT], "next_page": None})

    config = settings(sandbox_enabled=True, sandbox_key="test-sandbox",
                      prepaid_brands=frozenset({"synthetic"}), payment_hosts=frozenset({"payments.example.test"}))
    service = service_for(config, httpx.MockTransport(transport))
    cid = service.start({**EVENT, "reason_code": "COD_NOT_READY"}, "sandbox", "sandbox")
    token = service.change_chat_link(cid)["token"]
    assert service.customer_chat(token)["payment_url"] is None
    assert service.customer_chat(token, "switch to prepaid", str(uuid4()))["payment_url"] is None
    confirmed = service.customer_chat(token, "YES", str(uuid4()))
    assert confirmed["payment_url"] == url
    assert service.customer_chat(token, "STOP", str(uuid4()))["payment_url"] is None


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
    config = settings(live_configured=True, live_url="https://tms.invalid", live_key="synthetic-live-tms",
                      initial_template="ndr_initial", reminder_template="ndr_reminder",
                      whatsapp_version="v26.0", whatsapp_phone_id="123456")
    calls = []
    def transport(request):
        if request.method == "GET":
            assert request.url.path == f"/v1/shipments/{EVENT['awb']}"
            return httpx.Response(200, json={"status": "ndr", "opted_out": False})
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
    current[0] += 30
    service.receipt("provider-123", "read", START + 20)
    service.receipt("provider-123", "delivered", START + 10)
    service.receipt("provider-123", "delivered", START + 10)
    service.toggle(False)
    current[0] += 60 * 46
    service.process_due()
    service.process_due()
    assert len(calls) == 1
    with service.store.session() as session:
        assert session.get(Conversation, live).contacted_at == START + 10
        assert session.scalar(select(Message).filter_by(provider_id="provider-123")).status == "read"
        receipts = list(session.scalars(select(Event).filter_by(conversation_id=live, kind="provider_receipt")))
        assert len(receipts) == 2
        assert not session.get(Conversation, live).owner


@pytest.mark.parametrize("snapshot", [{"status": "closed", "opted_out": False}, {"status": "ndr", "opted_out": True}])
def test_resume_skips_shipments_no_longer_eligible(snapshot):
    calls = []
    current = [START]

    def transport(request):
        calls.append(request.method)
        assert request.method == "GET"
        return httpx.Response(200, json={"shipment": snapshot})

    config = settings(live_configured=True, live_url="https://tms.invalid", live_key="synthetic-live-tms")
    service = service_for(config, httpx.MockTransport(transport), lambda: current[0])
    cid = service.start(EVENT, "live", "pilot", destination="919000000002", approved=True)
    service.process_due()
    assert calls == []
    service.toggle(True)
    current[0] += 5
    service.process_due()
    service.process_due()
    detail = service.detail(cid)
    assert calls == ["GET"]
    assert detail["state"] == "HANDED_TO_OPS"
    assert detail["messages"][0]["status"] == "cancelled"
    assert any(event["data"].get("reason") == "shipment_not_eligible" for event in detail["timeline"])


def test_live_outreach_waits_for_shipment_revalidation_after_tms_outage():
    calls = []
    now = START
    available = False

    def transport(request):
        calls.append(request.method)
        if request.method == "GET":
            return httpx.Response(200, json={"status": "ndr", "opted_out": False}) if available else httpx.Response(503)
        return httpx.Response(200, json={"messages": [{"id": "dispatch-after-validation"}]})

    config = settings(live_configured=True, live_url="https://tms.invalid", live_key="synthetic-live-tms", initial_template="ndr_initial",
                      whatsapp_version="v26.0", whatsapp_phone_id="123456")
    service = service_for(config, httpx.MockTransport(transport), lambda: now)
    cid = service.start(EVENT, "live", "pilot", destination="919000000002", approved=True)
    service.toggle(True)
    service.process_due()
    service.process_due()
    assert calls == ["GET", "GET", "GET"]
    assert service.detail(cid)["messages"][0]["status"] == "queued"
    available = True
    now += 60
    service.process_due()
    assert calls[-2:] == ["GET", "POST"]
    assert service.detail(cid)["messages"][0]["status"] == "sent"


@pytest.mark.parametrize("initial_failure", ["forbidden", "applied_unreachable", "unapplied_unreachable"])
def test_stop_sync_recovers_after_worker_restart(tmp_path, initial_failure):
    config = replace(
        settings(live_configured=True, live_key="synthetic-stop-tms", live_url="https://tms.invalid"),
        database_url=f"sqlite:///{(tmp_path / 'stop.db').as_posix()}",
    )
    now = START
    available = False
    applied = False
    calls = []

    def transport(request):
        nonlocal applied
        calls.append((request.method, request.headers.get("Idempotency-Key")))
        if request.method == "GET":
            assert request.url.path == f"/v1/shipments/{EVENT['awb']}"
            return httpx.Response(200, json={"opted_out": applied}) if available else httpx.Response(503)
        assert request.url.path == f"/v1/shipments/{EVENT['awb']}/opt-out"
        if available:
            applied = True
            return httpx.Response(200, json={"opted_out": True})
        if initial_failure == "forbidden":
            return httpx.Response(403)
        applied = initial_failure == "applied_unreachable"
        raise httpx.ReadTimeout("synthetic response loss", request=request)

    service = service_for(config, httpx.MockTransport(transport), lambda: now)
    destination = "919000000011"
    cid = service.start(EVENT, "live", "pilot", destination=destination, approved=True)
    service.live_inbound(destination, "stop-first", "STOP")
    service.execute_writes()
    with service.store.session() as session:
        intent = session.scalar(select(WriteIntent).where(WriteIntent.conversation_id == cid))
        key = intent.key
        assert intent.status == ("failed" if initial_failure == "forbidden" else "uncertain")
        assert intent.due == START + OPT_OUT_RETRY_SECONDS
        assert session.get(Suppression, session.get(Conversation, cid).subject) is not None
        assert session.scalar(select(Event).filter_by(conversation_id=cid, kind="opt_out_retry_scheduled")).data == {
            "retry_at": START + OPT_OUT_RETRY_SECONDS,
        }

    worker = service_for(config, httpx.MockTransport(transport), lambda: now)
    worker.toggle(True)
    worker.live_inbound(destination, "stop-again", "STOP")
    now += OPT_OUT_RETRY_SECONDS - 1
    initial_calls = len(calls)
    worker.execute_writes()
    worker.process_due()
    assert len(calls) == initial_calls

    now += 1
    if initial_failure == "applied_unreachable":
        worker.execute_writes()
        assert calls[initial_calls:] and all(method == "GET" for method, _ in calls[initial_calls:])
        with worker.store.session() as session:
            assert session.get(WriteIntent, key).status == "uncertain"
            assert session.get(WriteIntent, key).due == now + OPT_OUT_RETRY_SECONDS
        now += OPT_OUT_RETRY_SECONDS
        initial_calls = len(calls)
    available = True
    worker.execute_writes()
    recovered_calls = calls[initial_calls:]
    if initial_failure == "applied_unreachable":
        assert recovered_calls == [("GET", None)]
    elif initial_failure == "unapplied_unreachable":
        assert recovered_calls == [("GET", None), ("POST", key)]
    else:
        assert recovered_calls == [("POST", key)]

    worker.execute_writes()
    worker.process_due()
    assert calls[initial_calls:] == recovered_calls
    assert {request_key for method, request_key in calls if method == "POST"} == {key}
    with worker.store.session() as session:
        assert session.get(WriteIntent, key).status == ("reconciled" if initial_failure == "applied_unreachable" else "applied")
        assert session.get(Conversation, cid).state == "OPTED_OUT"
        assert session.get(Suppression, session.get(Conversation, cid).subject) is not None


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


def test_live_cohort_costs_and_completed_returns_stay_separate():
    first = service_for(settings())
    first_id = first.start(EVENT, "live", "pilot", destination="919000000003", approved=True)
    later = Service(replace(first.settings, pilot_cohort="batch-2", pilot_brand="Synthetic"), store=first.store, clock=lambda: START)
    same_ndr = later.start(EVENT, "live", "batch-2", destination="919000000003", approved=True)
    assert same_ndr == first_id
    second_id = later.start({**EVENT, "awb": "TEST0002", "ndr_id": "NDR0002"}, "live", "batch-2",
                            destination="919000000004", approved=True)
    with first.store.session.begin() as session:
        shipment = session.get(Conversation, first_id)
        shipment.contacted_at = START
        session.get(Conversation, second_id).contacted_at = START
        first.write_intent(session, shipment, "rto", {"reason": "customer_refused"})
        session.flush()
        session.scalar(select(WriteIntent).filter_by(conversation_id=first_id)).status = "applied"
    first.shipment_outcome(first_id, "rto_completed", False, "synthetic-carrier-event")
    first.set_cost(1000)
    later.set_cost(2500)
    with first.store.session() as session:
        first_report = live_metrics(session, "pilot")
        second_report = live_metrics(session, "batch-2")
        empty_report = live_metrics(session, "batch-3")
    assert (first_report["contacted"], first_report["rto_completed"], first_report["pilot_cost_paise"]) == (1, 1, 1000)
    assert (second_report["contacted"], second_report["rto_completed"], second_report["pilot_cost_paise"]) == (1, 0, 2500)
    assert empty_report["rto_rate"] is None and empty_report["pilot_cost_paise"] is None


def test_integrations_reports_a_stale_worker_and_due_work():
    now = START
    config = settings()
    service = service_for(config, clock=lambda: now)
    service.start(EVENT, "sandbox", "sandbox")
    headers = {"Authorization": "Bearer test-operator"}
    with TestClient(create_app(config, service)) as api:
        assert not api.get("/api/ops/integrations", headers=headers).json()["worker"]["healthy"]
        service.record_worker_heartbeat()
        assert api.get("/api/ops/integrations", headers=headers).json()["worker"]["healthy"]
        now += config.reminder_minutes * 60
        status = api.get("/api/ops/integrations", headers=headers).json()["worker"]
        assert status == {"healthy": False, "last_success_at": START, "due_jobs": 1}
        service.process_due()
        service.record_worker_heartbeat()
        assert api.get("/api/ops/integrations", headers=headers).json()["worker"] == {
            "healthy": True, "last_success_at": now, "due_jobs": 0,
        }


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
        assert api.post(f"/api/eval/conversations/{uuid4()}/messages", json={"text": "YES"}).status_code == 404
        response = api.put("/api/ops/messaging", headers={"Authorization": "Bearer test-operator"}, json={"enabled": False})
        assert response.status_code == 200 and response.json() == {"enabled": False}


def test_eval_optional_bearer_and_redacted_validation():
    def transport(request):
        assert request.url.path == "/v1/ndr"
        assert request.headers["Authorization"] == "Bearer synthetic-tms"
        return httpx.Response(200, json={"data": [EVENT], "next_page": None})

    config = settings(eval_mode=True, eval_token="test-evaluator")
    service = service_for(config, httpx.MockTransport(transport))
    with TestClient(create_app(config, service)) as api:
        auth = {"Authorization": "Bearer test-evaluator"}
        start = "/api/eval/conversations"
        body = {"awb": EVENT["awb"], "tms_api_key": "synthetic-tms"}
        assert api.post(start, json=body).status_code == 401
        assert api.post(start, json=body, headers={"Authorization": "Bearer test-operator"}).status_code == 401

        invalid = api.post(start, json={**body, "extra": "private-input"}, headers=auth)
        assert invalid.status_code == 422
        assert invalid.json() == {"detail": "invalid_request"}
        created = api.post(start, json=body, headers=auth)
        assert created.status_code == 200
        path = f"{start}/{created.json()['conversation_id']}/messages"
        assert api.post(path, json={"text": "tomorrow morning"}).status_code == 401
        response = api.post(path, json={"text": "tomorrow morning"}, headers=auth)
        assert response.status_code == 200
        assert "2026-12-22" in response.json()["messages"][0]["text"]


def test_hosted_evaluator_only_exposes_health_and_evaluation():
    config = settings(eval_mode=True, sandbox_enabled=True)
    with TestClient(create_app(config, service_for(config), evaluator_only=True)) as api:
        assert api.get("/health").json() == {"status": "ok"}
        assert api.post("/api/eval/conversations", json={}).status_code == 422
        assert api.post(f"/api/eval/conversations/{uuid4()}/messages", json={}).status_code == 422
        assert api.get("/api/ops/messaging").status_code == 404
        assert api.get("/api/chat").status_code == 404
        assert api.get("/api/whatsapp/webhook").status_code == 404


def test_named_operators_have_separate_leases_and_lead_permissions():
    accounts = {
        "dispatch-a": {"token": "synthetic-operator-a-for-tests", "role": "operator"},
        "desk-lead": {"token": "synthetic-operator-b-for-tests", "role": "lead"},
    }
    config = settings(ops_accounts=accounts, sandbox_enabled=True)
    service = service_for(config)
    cid = service.start(EVENT, "sandbox", "sandbox")
    alice = {"Authorization": f"Bearer {accounts['dispatch-a']['token']}"}
    lead = {"Authorization": f"Bearer {accounts['desk-lead']['token']}"}
    path = f"/api/ops/conversations/{cid}"
    with TestClient(create_app(config, service)) as api:
        assert api.get("/api/ops/messaging", headers={"Authorization": "Bearer test-operator"}).status_code == 401
        gate = api.get("/api/ops/messaging", headers=alice).json()
        assert gate["actor"] == "dispatch-a" and not gate["can_manage_live"]
        approval = {"awb": EVENT["awb"], "destination": "919000000003", "opted_in": True, "approval_reference": "  "}
        assert api.post("/api/ops/live", json=approval, headers=lead).status_code == 422
        assert api.put("/api/ops/messaging", json={"enabled": False}, headers=alice).status_code == 200
        assert api.put("/api/ops/messaging", json={"enabled": True}, headers=alice).status_code == 403
        assert api.put("/api/ops/pilot-cost", json={"paise": 500}, headers=alice).status_code == 403
        assert api.put("/api/ops/pilot-cost", json={"paise": 500}, headers=lead).status_code == 200
        assert api.post(f"{path}/take", headers=alice).json()["owner"] == "dispatch-a"
        assert api.post(f"{path}/release", headers=lead).status_code == 409
        assert api.post(f"{path}/message", json={"text": "I can help"}, headers=lead).status_code == 409
        assert api.post(f"{path}/message", json={"text": "I can help"}, headers=alice).status_code == 200
        assert api.post(f"{path}/release", headers=alice).status_code == 200

    with service.store.session() as session:
        actors = {event.kind: event.data["actor"] for event in session.scalars(select(Event)) if "actor" in event.data}
        assert actors["pilot_cost_recorded"] == "desk-lead"
        assert actors["live_messaging_changed"] == actors["operator_message"] == "dispatch-a"
