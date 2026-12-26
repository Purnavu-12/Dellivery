import hashlib
import hmac
import json
import re
from contextlib import asynccontextmanager, contextmanager
from typing import Annotated, Literal, NamedTuple
from uuid import UUID

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints
from redis.exceptions import RedisError
from sqlalchemy import func, or_, select, text

from .config import Settings
from .db import Control, Conversation, Event, Job, WriteIntent
from .integrations import UpstreamError
from .metrics import live_metrics
from .service import Service, ServiceError, phone, summary


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OpsPrincipal(NamedTuple):
    name: str
    role: str


class StartEval(Input):
    awb: str = Field(min_length=1, max_length=100)
    tms_api_key: SecretStr = Field(min_length=1, max_length=512)


class MessageInput(Input):
    text: str = Field(min_length=1, max_length=2000)


class OperatorMessage(MessageInput):
    request_id: UUID | None = None


class CustomerMessage(MessageInput):
    request_id: UUID


class LiveInput(Input):
    awb: str = Field(min_length=1, max_length=100)
    destination: str = Field(min_length=8, max_length=30)
    opted_in: Literal[True]
    approval_reference: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    language: Literal["en", "hinglish", "hi", "ta"] | None = None


class SandboxInput(Input):
    awb: str = Field(min_length=1, max_length=100)


class GateInput(Input):
    enabled: bool


class OutcomeInput(Input):
    outcome: Literal["delivered", "reattempt_delivered", "delivery_failed", "rto_completed"]
    rescued: bool
    evidence_reference: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


class CostInput(Input):
    paise: int = Field(ge=0, le=100_000_000_000)


class RequestBoundary:
    def __init__(self, app, service):
        self.app = app
        self.service = service

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        async def secure_send(message):
            if message["type"] == "http.response.start":
                message["headers"].extend([
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                ])
            await send(message)
        client = scope.get("client")
        peer = client[0] if client else "unknown"
        path = scope["path"]
        family = path.split("/")[2] if path.startswith("/api/") and len(path.split("/")) > 2 else "other"
        budget = self.service.budget
        token = self.service.settings.ops_token
        emergency_control = path == "/api/ops/messaging" and scope["method"] == "PUT" and bool(token) and any(
            name == b"authorization" and hmac.compare_digest(value, f"Bearer {token}".encode())
            for name, value in scope["headers"]
        )
        if path != "/health" and not emergency_control:
            if budget.redis:
                try:
                    from starlette.concurrency import run_in_threadpool
                    def count():
                        digest = self.service.store.digest(peer)
                        window = self.service.clock() // 60
                        pipeline = budget.redis.pipeline()
                        key = f"dellivery:api:{family}:{digest}:{window}"
                        pipeline.incr(key)
                        pipeline.expire(key, 61)
                        return pipeline.execute()[0]
                    available = await run_in_threadpool(count) <= (600 if family == "whatsapp" else 120)
                except RedisError:
                    available = False
            else:
                available = budget.acquire(f"api:{family}:{peer}", True)
            if not available:
                await JSONResponse({"detail": "request_budget"}, 429)(scope, receive, secure_send)
                return
        if scope["method"] in {"POST", "PUT", "PATCH"}:
            chunks = bytearray()
            maximum = 64_000
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunks.extend(message.get("body", b""))
                if len(chunks) > maximum:
                    await JSONResponse({"detail": "request_too_large"}, 413)(scope, receive, secure_send)
                    return
                if not message.get("more_body"):
                    break
            sent = False
            original_receive = receive
            async def replay():
                nonlocal sent
                if sent:
                    return await original_receive()
                sent = True
                return {"type": "http.request", "body": bytes(chunks), "more_body": False}
            receive = replay
        await self.app(scope, receive, secure_send)


@contextmanager
def serialize_eval(service, cid):
    with service.store.lock:
        if service.store.engine.dialect.name != "postgresql":
            yield
            return
        lock_id = int(service.store.digest(cid)[:16], 16) - 2**63
        with service.store.engine.connect() as connection:
            connection.execute(text("SELECT pg_advisory_lock(:id)"), {"id": lock_id})
            try:
                yield
            finally:
                connection.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": lock_id})


def evaluator_turn(service, cid, message):
    with serialize_eval(service, cid):
        replies = service.inbound(cid, message, "eval")
        replies.extend(service.execute_writes(cid))
        return {"messages": service.replies(cid, replies)}


def create_app(settings=None, service=None, *, evaluator_only=False):
    config = settings or Settings()
    config.validate()
    service = service or Service(config)

    @asynccontextmanager
    async def lifespan(_app):
        service.store.initialize()
        yield

    app = FastAPI(
        title="Dellivery", lifespan=lifespan,
        docs_url=None, redoc_url=None, openapi_url=None,
    )
    app.add_middleware(RequestBoundary, service=service)

    @app.exception_handler(ServiceError)
    def service_error(_request, exc):
        return JSONResponse({"detail": exc.code}, exc.status)

    @app.exception_handler(UpstreamError)
    def upstream_error(_request, exc):
        return JSONResponse({"detail": exc.code}, 404 if exc.code == "ndr_not_found" else 503)

    @app.exception_handler(RequestValidationError)
    def validation_error(_request, _exc):
        return JSONResponse({"detail": "invalid_request"}, 422)

    def check_token(expected, supplied):
        if not expected or not supplied or not hmac.compare_digest(supplied.encode(), f"Bearer {expected}".encode()):
            raise ServiceError(401, "unauthorized")

    def ops(authorization: Annotated[str | None, Header()] = None):
        if config.ops_accounts:
            supplied = (authorization or "").encode()
            for name, account in config.ops_accounts.items():
                if hmac.compare_digest(supplied, f"Bearer {account['token']}".encode()):
                    return OpsPrincipal(name, account["role"])
            raise ServiceError(401, "unauthorized")
        check_token(config.ops_token, authorization)
        return OpsPrincipal(config.ops_actor, "lead")

    def require_lead(principal: Annotated[OpsPrincipal, Depends(ops)]):
        if principal.role != "lead":
            raise ServiceError(403, "lead_required")
        return principal

    def evaluator(authorization: Annotated[str | None, Header()] = None):
        if config.eval_token:
            check_token(config.eval_token, authorization)

    @app.get("/health")
    def health():
        with service.store.session() as session:
            session.execute(text("SELECT 1"))
        return {"status": "ok"}

    if config.eval_mode:
        @app.post("/api/eval/conversations", dependencies=[Depends(evaluator)])
        def eval_start(body: StartEval):
            key = body.tms_api_key.get_secret_value()
            event = service.tms("eval", key).find_ndr(body.awb)
            cid = service.start(event, "eval", service.store.digest(key), key=key)
            return {"conversation_id": cid, "messages": service.replies(cid)}

        @app.post("/api/eval/conversations/{id}/messages", dependencies=[Depends(evaluator)])
        def eval_message(id: str, body: MessageInput):
            return evaluator_turn(service, id, body.text)

    if evaluator_only:
        return app

    @app.get("/api/ops/metrics", dependencies=[Depends(ops)])
    def metrics(cohort: Annotated[str | None, Query(pattern=r"^[a-z0-9][a-z0-9_-]{0,17}$")] = None):
        with service.store.session() as session:
            return live_metrics(session, cohort or config.pilot_cohort)

    @app.get("/api/ops/messaging")
    def messaging(principal: Annotated[OpsPrincipal, Depends(ops)]):
        with service.store.session() as session:
            return {**session.get(Control, "live_messaging").value, "configured": config.live_configured,
                    "sandbox_enabled": config.sandbox_enabled, "actor": principal.name,
                    "can_manage_live": principal.role == "lead"}

    @app.get("/api/ops/integrations", dependencies=[Depends(ops)])
    def integrations():
        with service.store.session() as session:
            now = service.clock()
            heartbeat = session.get(Control, "worker_health").value["last_success_at"]
            due_jobs = session.scalar(select(func.count(Job.id)).join(
                Conversation, Job.conversation_id == Conversation.id,
            ).where(Job.state == "pending", Job.due <= now, Conversation.channel != "eval"))
            last_web = session.scalar(select(func.max(Event.at)).where(Event.kind == "chat_link_created"))
            last_ingest = session.scalar(select(func.max(Event.at)).join(
                Conversation, Event.conversation_id == Conversation.id,
            ).where(Event.kind == "ndr_ingested", Conversation.channel == "sandbox"))
            last_receipt = session.scalar(select(func.max(Event.at)).where(Event.kind == "provider_receipt"))
            return {
                "worker": {"healthy": heartbeat is not None and now - heartbeat <= 60,
                           "last_success_at": heartbeat, "due_jobs": due_jobs},
                "web": {"enabled": config.sandbox_enabled, "last_activity": last_web},
                "tms": {
                    "configured": config.sandbox_enabled and bool(config.sandbox_key),
                    "intake": "Polling" if config.poll_sandbox else "Webhook" if config.tms_webhook_secret else "Manual",
                    "last_activity": last_ingest,
                },
                "whatsapp": {
                    "configured": config.live_configured,
                    "enabled": session.get(Control, "live_messaging").value["enabled"],
                    "last_activity": last_receipt,
                },
            }

    @app.post("/api/ops/integrations/tms/check", dependencies=[Depends(ops)])
    def check_sandbox():
        if not (config.sandbox_enabled and config.sandbox_key):
            raise ServiceError(409, "sandbox_unconfigured")
        service.tms("sandbox").page()
        return {"verified_at": service.clock()}

    @app.put("/api/ops/messaging")
    def change_gate(body: GateInput, principal: Annotated[OpsPrincipal, Depends(ops)]):
        if body.enabled:
            require_lead(principal)
        return service.toggle(body.enabled, actor=principal.name)

    @app.put("/api/ops/pilot-cost")
    def record_cost(body: CostInput, principal: Annotated[OpsPrincipal, Depends(require_lead)]):
        service.set_cost(body.paise, actor=principal.name)
        return {"recorded": True}

    @app.get("/api/ops/conversations", dependencies=[Depends(ops)])
    def queue(
        brand: str | None = None, reason: str | None = None, status: str | None = None,
        language: str | None = None, channel: Literal["live", "sandbox"] | None = None,
        takeover: bool | None = None, write_status: Literal["pending", "failed", "uncertain", "applied", "reconciled"] | None = None,
        minimum_age_minutes: int | None = Query(default=None, ge=0),
        search: str | None = Query(default=None, max_length=100),
        resolved: bool | None = None, limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ):
        query = select(Conversation).where(Conversation.channel != "eval")
        for column, value in (
            (Conversation.brand, brand), (Conversation.reason, reason), (Conversation.state, status),
            (Conversation.language, language), (Conversation.channel, channel), (Conversation.takeover, takeover),
        ):
            if value is not None:
                query = query.where(column == value)
        if write_status is not None:
            query = query.where(Conversation.id.in_(select(WriteIntent.conversation_id).where(WriteIntent.status == write_status)))
        if minimum_age_minutes is not None:
            query = query.where(Conversation.attempted_at <= service.clock() - 60 * minimum_age_minutes)
        if resolved is not None:
            query = query.where(Conversation.resolved_at.is_not(None) if resolved else Conversation.resolved_at.is_(None))
        if search and search.strip():
            query = query.where(or_(
                Conversation.awb.icontains(search.strip(), autoescape=True),
                Conversation.brand.icontains(search.strip(), autoescape=True),
            ))
        with service.store.session() as session:
            return [summary(row) for row in session.scalars(
                query.order_by(Conversation.created_at.desc(), Conversation.id.desc()).offset(offset).limit(limit)
            )]

    @app.get("/api/ops/conversations/{cid}", dependencies=[Depends(ops)])
    def detail(cid: str):
        return service.detail(cid)

    @app.post("/api/ops/conversations/{cid}/take")
    def take(cid: str, principal: Annotated[OpsPrincipal, Depends(ops)]):
        service.operator(cid, "take", actor=principal.name)
        return service.detail(cid)

    @app.post("/api/ops/conversations/{cid}/release")
    def release(cid: str, principal: Annotated[OpsPrincipal, Depends(ops)]):
        service.operator(cid, "release", actor=principal.name)
        return service.detail(cid)

    @app.post("/api/ops/conversations/{cid}/message")
    def operator_message(cid: str, body: OperatorMessage, principal: Annotated[OpsPrincipal, Depends(ops)]):
        service.operator(cid, "message", body.text, str(body.request_id) if body.request_id else None, actor=principal.name)
        return service.detail(cid)

    @app.put("/api/ops/conversations/{cid}/outcome")
    def record_outcome(cid: str, body: OutcomeInput, principal: Annotated[OpsPrincipal, Depends(ops)]):
        service.shipment_outcome(cid, body.outcome, body.rescued, body.evidence_reference, actor=principal.name)
        return {"recorded": True}

    @app.post("/api/ops/live")
    def approve_live(body: LiveInput, principal: Annotated[OpsPrincipal, Depends(require_lead)]):
        if not config.live_configured:
            raise ServiceError(409, "live_unconfigured")
        event = service.tms("live").find_ndr(body.awb)
        if not service.live_shipment_eligible(body.awb):
            raise ServiceError(409, "shipment_not_eligible")
        destination = phone(body.destination)
        customer = event.get("customer")
        if isinstance(customer, dict) and customer.get("phone") and phone(customer["phone"]) != destination:
            raise ServiceError(409, "destination_mismatch")
        cid = service.start(event, "live", config.pilot_cohort, destination=destination, approved=True,
                            language=body.language, approval_reference=body.approval_reference, actor=principal.name)
        return {"conversation_id": cid}

    if config.sandbox_enabled:
        def chat_token(authorization: Annotated[str | None, Header()] = None):
            if not authorization or not re.fullmatch(r"Bearer [A-Za-z0-9_-]{43}", authorization):
                raise ServiceError(404, "chat_link_unavailable")
            return authorization[7:]

        @app.post("/api/ops/conversations/{cid}/chat-link")
        def create_chat_link(cid: str, principal: Annotated[OpsPrincipal, Depends(ops)]):
            return service.change_chat_link(cid, actor=principal.name)

        @app.delete("/api/ops/conversations/{cid}/chat-link")
        def revoke_chat_link(cid: str, principal: Annotated[OpsPrincipal, Depends(ops)]):
            return service.change_chat_link(cid, revoke=True, actor=principal.name)

        @app.get("/api/chat")
        def get_customer_chat(token: Annotated[str, Depends(chat_token)]):
            return service.customer_chat(token)

        @app.post("/api/chat/messages")
        def send_customer_message(body: CustomerMessage, token: Annotated[str, Depends(chat_token)]):
            if not body.text.strip():
                raise ServiceError(400, "empty_message")
            return service.customer_chat(token, body.text.strip(), str(body.request_id))

        @app.post("/api/ops/sandbox")
        def start_sandbox(body: SandboxInput, principal: Annotated[OpsPrincipal, Depends(ops)]):
            cid = service.start(service.tms("sandbox").find_ndr(body.awb), "sandbox", "sandbox", actor=principal.name)
            return {"conversation_id": cid}

        @app.post("/api/ops/sandbox/{cid}/messages", dependencies=[Depends(ops)])
        def sandbox_message(cid: str, body: MessageInput):
            replies = service.inbound(cid, body.text, "sandbox")
            replies.extend(service.execute_writes(cid))
            return {"messages": service.replies(cid, replies)}

        @app.post("/api/tms/webhook")
        async def tms_webhook(request: Request):
            secret = request.headers.get("x-dellivery-webhook-secret", "")
            if not config.tms_webhook_secret or not hmac.compare_digest(secret.encode(), config.tms_webhook_secret.encode()):
                raise ServiceError(401, "unauthorized")
            try:
                data = await request.json()
            except ValueError:
                raise ServiceError(400, "invalid_json") from None
            if not isinstance(data, dict) or data.get("event", data.get("type")) != "ndr.created":
                return {"accepted": False}
            from starlette.concurrency import run_in_threadpool
            cid = await run_in_threadpool(service.start, data.get("data", {}), "sandbox", "sandbox")
            return {"accepted": True, "conversation_id": cid}

    def verify_live_sender():
        if not config.live_configured:
            raise ServiceError(404, "not_found")

    @app.get("/api/whatsapp/webhook")
    def verify_whatsapp(
        mode: str = Query(alias="hub.mode"),
        token: str = Query(alias="hub.verify_token"),
        challenge: str = Query(alias="hub.challenge", max_length=200),
    ):
        verify_live_sender()
        if mode != "subscribe" or not hmac.compare_digest(token.encode(), config.whatsapp_verify_token.encode()):
            raise ServiceError(401, "unauthorized")
        return PlainTextResponse(challenge)

    @app.post("/api/whatsapp/webhook")
    async def whatsapp_webhook(request: Request):
        verify_live_sender()
        raw = await request.body()
        signed = "sha256=" + hmac.new(config.whatsapp_app_secret.encode(), raw, hashlib.sha256).hexdigest()
        supplied = request.headers.get("x-hub-signature-256", "")
        if not hmac.compare_digest(signed.encode(), supplied.encode()):
            raise ServiceError(401, "unauthorized")
        try:
            data = json.loads(raw)
        except ValueError:
            raise ServiceError(400, "invalid_json") from None
        from starlette.concurrency import run_in_threadpool
        await run_in_threadpool(process_whatsapp, service, data)
        return {"accepted": True}

    return app


def process_whatsapp(service, data):
    try:
        for entry in data.get("entry", []):
            for change in entry.get("changes", []):
                value = change["value"]
                if str(value.get("metadata", {}).get("phone_number_id")) != service.settings.whatsapp_phone_id:
                    continue
                for item in value.get("messages", []):
                    if item.get("type") != "text":
                        continue
                    body = item["text"]["body"]
                    if not isinstance(body, str):
                        continue
                    if 0 < len(item["id"]) <= 255:
                        service.live_inbound(item["from"], item["id"], body[:2000])
                for item in value.get("statuses", []):
                    service.receipt(item["id"], item["status"], int(item["timestamp"]))
    except (TypeError, ValueError, KeyError, AttributeError):
        raise ServiceError(400, "invalid_provider_event") from None
