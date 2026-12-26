import os
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from threading import Event

import httpx
import pytest
from sqlalchemy import select

from dellivery.db import Job
from dellivery.service import Service
from tests.test_workflow import EVENT, START, settings


@pytest.mark.skipif(not os.getenv("DELLIVERY_TEST_POSTGRES_URL"), reason="Requires an isolated PostgreSQL test database")
def test_cross_process_dispatch_pause_and_intake_serialization():
    from dataclasses import replace

    config = replace(
        settings(live_configured=True, live_url="https://tms.invalid", live_key="synthetic-live-tms",
                 whatsapp_phone_id="123456", whatsapp_version="v26.0",
                 initial_template="ndr_initial", reminder_template="ndr_reminder"),
        database_url=os.environ["DELLIVERY_TEST_POSTGRES_URL"],
    )
    entered = Event()
    return_response = Event()
    verifying = Event()
    finish_verification = Event()
    sends = []
    now = START

    def transport(request):
        if request.method == "GET":
            if request.url.path.endswith("/PG0002"):
                verifying.set()
                assert finish_verification.wait(5)
            return httpx.Response(200, json={"status": "ndr", "opted_out": False})
        sends.append("submitted")
        entered.set()
        assert return_response.wait(5)
        return httpx.Response(200, json={"messages": [{"id": "postgres-controlled-recipient"}]})

    service = Service(config, clock=lambda: now, client=httpx.Client(transport=httpx.MockTransport(transport)))
    operator = Service(config, clock=lambda: START)
    service.store.initialize()
    live = service.start(EVENT, "live", "pilot", destination="919000000010", approved=True)
    later = service.start({**EVENT, "awb": "PG0002", "ndr_id": "PG0002"}, "live", "pilot",
                          destination="919000000011", approved=True)
    service.toggle(True)
    with service.store.session() as session:
        first = session.scalar(select(Job).filter_by(conversation_id=live, kind="dispatch")).id
        second = session.scalar(select(Job).filter_by(conversation_id=later, kind="dispatch")).id
    with ThreadPoolExecutor(max_workers=3) as pool:
        dispatch = pool.submit(service.dispatch, first, live)
        try:
            assert entered.wait(4)
            pause = pool.submit(operator.toggle, False)
            with pytest.raises(TimeoutError):
                pause.result(timeout=0.1)
        finally:
            return_response.set()
        assert pause.result(timeout=5) == {"enabled": False}
        dispatch.result(timeout=5)
        service.dispatch(second, later)
        service.toggle(True)
        now += 5
        revalidating = pool.submit(service.dispatch, second, later)
        try:
            assert verifying.wait(4)
            assert pool.submit(operator.toggle, False).result(timeout=2) == {"enabled": False}
        finally:
            finish_verification.set()
        revalidating.result(timeout=5)
        intake_one = pool.submit(service.start, EVENT, "sandbox", "sandbox")
        intake_two = pool.submit(operator.start, EVENT, "sandbox", "sandbox")
        assert intake_one.result(timeout=5) == intake_two.result(timeout=5)
    assert sends == ["submitted"]
