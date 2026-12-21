import os
from datetime import datetime, timedelta

import httpx
import pytest

from dellivery.integrations import Budget, TMS, matches, operation_key
from dellivery.policy import IST


@pytest.mark.skipif(os.getenv("RUN_TMS_CONTRACT") != "true", reason="Requires access to the external TMS sandbox")
def test_sandbox_applies_same_key_only_once():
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
        awb = case["awb"]
        ndr = tms.find_ndr(awb)
        before = tms.shipment(awb)
        date = datetime.now(IST).date()
        if date.weekday() == 6:
            date += timedelta(days=1)
        payload = {"date": date.isoformat(), "slot": "afternoon", "note": "Synthetic contract check"}
        key = operation_key("sandbox-contract", ndr["ndr_id"], awb, "reattempt", payload)
        assert tms.write(awb, "reattempt", payload, key)[0] in {"applied", "reconciled"}
        assert tms.write(awb, "reattempt", payload, key)[0] in {"applied", "reconciled"}
        after = tms.shipment(awb)
        assert matches(after, "reattempt", payload, key)
        assert len(after["timeline"]) == len(before["timeline"]) + 1
