import os
from datetime import datetime, timedelta

import httpx
import pytest

from dellivery.integrations import Budget, TMS, matches, operation_key
from dellivery.policy import IST


@pytest.fixture
def synthetic_tms_shipment():
    base = "https://d2fx6o52qv8n2b.cloudfront.net"
    with httpx.Client(timeout=6) as client:
        for _ in range(3):
            tenant = client.post(base + "/v1/sandbox/tenants", json={"name": "Dellivery synthetic QA"})
            if tenant.is_success:
                break
        assert tenant.is_success, "Unable to provision a sandbox tenant"
        tms = TMS(base, tenant.json()["api_key"], Budget(), client)
        case = tms.request("POST", "/v1/sandbox/ndr", payload={
            "reason_code": "CUSTOMER_NOT_REACHABLE", "language": "en", "customer_name": "Synthetic QA",
        })
        yield tms, case["awb"]


def next_delivery_date():
    date = datetime.now(IST).date()
    return date + timedelta(days=1) if date.weekday() == 6 else date


@pytest.mark.skipif(os.getenv("RUN_TMS_CONTRACT") != "true", reason="Requires access to the external TMS sandbox")
def test_sandbox_applies_same_key_only_once(synthetic_tms_shipment):
    tms, awb = synthetic_tms_shipment
    ndr = tms.find_ndr(awb)
    before = tms.shipment(awb)
    payload = {"date": next_delivery_date().isoformat(), "slot": "afternoon", "note": "Synthetic contract check"}
    key = operation_key("sandbox-contract", ndr["ndr_id"], awb, "reattempt", payload)
    assert tms.write(awb, "reattempt", payload, key)[0] in {"applied", "reconciled"}
    assert tms.write(awb, "reattempt", payload, key)[0] in {"applied", "reconciled"}
    after = tms.shipment(awb)
    assert matches(after, "reattempt", payload, key)
    assert len(after["timeline"]) == len(before["timeline"]) + 1


@pytest.mark.skipif(not os.getenv("DELLIVERY_HOSTED_EVALUATOR_URL"), reason="Requires a hosted evaluator URL")
def test_hosted_evaluator_confirms_one_real_sandbox_write(synthetic_tms_shipment):
    tms, awb = synthetic_tms_shipment
    origin = os.environ["DELLIVERY_HOSTED_EVALUATOR_URL"]
    assert origin.startswith("https://"), "Send sandbox credentials only to an HTTPS evaluator"
    token = os.getenv("DELLIVERY_HOSTED_EVALUATOR_TOKEN")
    auth = {"Authorization": f"Bearer {token}"} if token else {}
    before = tms.shipment(awb)
    selected_date = next_delivery_date().isoformat()
    with httpx.Client(base_url=origin, timeout=20, headers=auth) as evaluator:
        assert evaluator.get("/health").raise_for_status().json() == {"status": "ok"}
        assert evaluator.get("/api/ops/messaging").status_code == 404
        opened = evaluator.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": tms.key})
        cid = opened.raise_for_status().json()["conversation_id"]
        path = f"/api/eval/conversations/{cid}/messages"
        proposal = evaluator.post(path, json={"text": f"{selected_date} afternoon"}).raise_for_status().json()
        assert selected_date in proposal["messages"][0]["text"]
        assert tms.shipment(awb)["timeline"] == before["timeline"]
        response = evaluator.post(path, json={"text": "YES"}).raise_for_status().json()
        assert response == {"messages": [{"text": "Your confirmed change has been recorded."}]}
        duplicate = evaluator.post(path, json={"text": "YES"}).raise_for_status().json()
        assert duplicate == {"messages": []}

    after = tms.shipment(awb)
    assert matches(after, "reattempt", {"date": selected_date, "slot": "afternoon"}, "synthetic-check")
    assert len(after["timeline"]) == len(before["timeline"]) + 1
